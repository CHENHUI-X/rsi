"""增量读取当前 Codex 或 Claude Code 会话的本轮事件。浏览器仅接收固定类别及数值。"""

from datetime import datetime
import json
import os
from pathlib import Path
import re
import shlex


LIMIT = 4 * 1024 * 1024
END = {"task_complete": "ended", "turn_aborted": "aborted", "task_started": "ended"}


def attach():
    thread = os.environ.get("CODEX_THREAD_ID", "")
    claude = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    if claude and thread:
        return None  # 嵌套宿主无法确认当前会话，避免误读另一条会话。
    thread = claude or thread
    if not re.fullmatch(r"[a-fA-F0-9-]{36}", thread):
        return None
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    try:
        if claude:
            home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
            sessions = (home / "projects").resolve()
            paths = list(sessions.glob("*/" + thread + ".jsonl"))
        else:
            sessions = (home / "sessions").resolve()
            paths = list(sessions.glob("*/*/*/rollout-*-" + thread + ".jsonl"))
        if len(paths) != 1 or sessions not in paths[0].resolve().parents:
            return None
        with paths[0].open("rb") as f:
            stat = os.fstat(f.fileno())
            if claude:
                # Claude 日志可从文件快照开始。仅接收后续带相同 sessionId 的事件。
                return dict(thread="claude-" + thread, path=str(paths[0]), inode=stat.st_ino,
                            device=stat.st_dev, offset=stat.st_size, claude=thread, pending={})
            meta = json.loads(f.readline(LIMIT))
            if meta.get("type") != "session_meta" or meta["payload"]["id"] != thread:
                return None
            return dict(thread=thread, path=str(paths[0]), inode=stat.st_ino, device=stat.st_dev,
                        offset=stat.st_size, skip=os.environ.get("CODEX_TOOL_CALL_ID"), pending={}, agents={})
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def classify(command):
    """只对可识别的命令归类。脚本退出不能代表实验达标。"""
    if isinstance(command, list):
        if not command or not all(isinstance(x, str) for x in command):
            return None
        command = command[-1] if "-c" in command or "-lc" in command else shlex.join(command)
    if not isinstance(command, str) or re.search(r"\bboard\.py\b|make (?:stop-)?board ", command):
        return None
    # 工具常在真正的指令前加 export、cd 或环境变量，不能把这些前缀当作运行内容。
    script = command[:16384]
    segments = re.split(r";|&&|\|\||\n", script)
    for index, segment in enumerate(segments):
        try:
            tokens = shlex.split(segment)
        except ValueError:
            return "", "执行命令"
        while tokens and (tokens[0] == "env" or re.match(r"^[A-Za-z_]\w*=", tokens[0])):
            tokens.pop(0)
        if tokens and tokens[0] not in {"cd", "export", "set", "unset"}:
            break
    else:
        return "", "执行命令"
    # 一串命令通常只有最后一个退出码，不能把整段的结果算在第一条上。
    if "<<" not in segment and any(rest.strip() for rest in segments[index + 1:]):
        return "", "执行多条命令"
    program = Path(tokens[0]).name
    if program in {"cat", "sed"} and (">" in segment or "-i" in tokens):
        return "", "执行文件操作"
    if program in {"cat", "head", "tail", "less", "wc", "jq", "cut", "awk", "sed", "rg"}:
        if any(t.endswith((".csv", ".tsv", ".jsonl", ".parquet")) for t in tokens):
            return "wb", "读取数据文件"
        return "architect", "查看项目文件"
    if program in {"git", "ls", "find", "pwd", "tree"}:
        return "architect", "检查项目目录或版本"
    if program in {"pytest", "py.test"}:
        return "lab", "执行测试"
    if program in {"python", "python3", "bash", "sh", "make"}:
        if program in {"python", "python3"} and ("<<" in segment or "-c" in tokens):
            if re.search(r"\b(?:read_csv|read_parquet|read_json|DictReader|csv\.reader)\s*\(", script):
                if re.search(r"\b(?:sum|mean|groupby|value_counts)\s*\(", script):
                    return "find", "执行数据统计"
                return "wb", "执行数据读取脚本"
            return "", "执行 Python 脚本"
        args = [a for a in tokens[1:] if not a.startswith("-")]
        name = Path(args[0]).stem if args else ""
        if name in {"test", "check", "pytest", "unittest", "eval", "evaluate", "benchmark", "compare"}:
            return "lab", "运行测试或评估"
        if name in {"train", "finetune"}:
            return "optimize", "调用训练脚本"
        if name in {"analyze", "analyse", "analyze_errors"}:
            return "find", "执行分析脚本"
    return "", "执行命令"


def record(data, stamp, node, status, note, origin="codex", **fields):
    data["events"].append(dict(time=stamp, node=node, status=status,
                               note=note, origin=origin, **fields))


def consume_claude(row, cursor, data, keys):
    """只用主会话工具类型和结果标志配对。遇到新用户消息即停止跟踪。"""
    if row.get("sessionId") != cursor["claude"] or row.get("isSidechain"):
        return
    kind = row.get("type")
    message = row.get("message")
    if kind not in {"assistant", "user"} or not isinstance(message, dict):
        return
    content = message.get("content")
    parts = [v for v in content if isinstance(v, dict)] if isinstance(content, list) else []
    if kind == "user" and not any(v.get("type") == "tool_result" for v in parts):
        data["capture"] = "ended"
        return
    try:
        stamp = datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00")).astimezone().isoformat(timespec="seconds")
    except (AttributeError, KeyError, ValueError, OverflowError):
        return
    pending = cursor["pending"]
    for part in parts:
        if kind == "assistant" and part.get("type") == "tool_use":
            call, tool, args = part.get("id"), part.get("name"), part.get("input")
            if not isinstance(call, str) or call in pending or not isinstance(args, dict):
                continue
            if tool == "Bash":
                action = classify(args.get("command"))
                if not action:
                    continue
                node, note = action
            elif tool in ("Read", "Glob", "Grep"):
                node, note = "architect", "查看项目文件"
            elif tool in ("Edit", "Write", "NotebookEdit"):
                node, note = "optimize", "修改文件"
            elif tool in ("Agent", "Task"):
                name = str(args.get("name", ""))
                key = name.removeprefix("rsi_").split("_")[0]
                node, note = key if key in keys else "", "调用子 Agent"
            else:
                node, note = "", "调用工具"
            pending[call] = [node, note]
            status = "active"
        elif kind == "user" and part.get("type") == "tool_result":
            call = part.get("tool_use_id")
            if not isinstance(call, str) or call not in pending:
                continue
            node, note = pending.pop(call)
            status = "error" if part.get("is_error") else "observed"
        else:
            continue
        record(data, stamp, node, status, note, origin="claude",
               parallel=sum(n == node for n, _ in pending.values()))
    if message.get("stop_reason") == "end_turn":
        data["capture"] = "ended"


def consume(row, cursor, data, keys):
    payload = row.get("payload")
    if not isinstance(payload, dict):
        return
    kind = payload.get("type")
    # 部分宿主在命令退出后才发 CommandExecution。此时仅展示工具忙闲，不猜节点。
    if row.get("type") == "response_item":
        call = payload.get("call_id")
        if not isinstance(call, str):
            return
        tools = cursor.setdefault("tools", [])
        if kind in {"custom_tool_call", "function_call"} and call not in tools:
            tools.append(call)
        elif kind in {"custom_tool_call_output", "function_call_output"} and call in tools:
            tools.remove(call)
        data["tool"] = bool(tools)
        # 直接调用 shell 的宿主会在命令开始时提供结构化参数。
        # 工具的返回正文不解析，耗时和退出码只认结构化的执行事件。
        if kind == "function_call" and payload.get("name") in {"exec_command", "shell", "shell_command"}:
            try:
                args = json.loads(payload.get("arguments", "{}"))
            except (TypeError, ValueError):
                return
            if not isinstance(args, dict):
                return
            item = dict(type="CommandExecution", id=call, command=args.get("cmd", args.get("command")))
            kind = "item_started"
        elif kind == "function_call_output" and call in cursor["pending"]:
            item = dict(type="CommandExecution", id=call)
            kind = "item_completed"
        else:
            return
    elif row.get("type") == "event_msg":
        item = payload.get("item") or {}
    else:
        return
    if kind in END:
        data["capture"] = END[kind]
        return
    if kind in {"exec_command_begin", "exec_command_end"}:
        item = dict(payload, type="CommandExecution", id=payload.get("call_id"))
        kind = "item_started" if kind == "exec_command_begin" else "item_completed"
    if kind not in {"item_started", "item_completed"} or not isinstance(item, dict):
        return
    try:
        stamp = datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00")).astimezone().isoformat(timespec="seconds")
    except (AttributeError, KeyError, ValueError, OverflowError):
        return
    typ = item.get("type")
    identity = item.get("id")
    if not isinstance(identity, str):
        return
    fields = {}
    if identity == cursor.get("skip"):
        return
    if typ == "SubAgentActivity":
        identity = item.get("agent_thread_id") or identity
        if not isinstance(identity, str):
            return
        phase = item.get("kind")
        if phase not in {"started", "completed", "failed", "interrupted", "cancelled"}:
            return
        if phase == "started":
            name = str(item.get("agent_path", "")).split("/")[-1]
            key = name.removeprefix("rsi_").split("_")[0]
            cursor["agents"][identity] = len(cursor["agents"]) + 1
            node, note = key if key in keys else "", "子 Agent"
        elif identity not in cursor["pending"]:
            return
        fields["actor"] = "子 Agent " + str(cursor["agents"].get(identity, ""))
        starting = phase == "started"
        failed = phase in {"failed", "interrupted", "cancelled"}
    elif typ in {"CommandExecution", "FileChange"}:
        starting = kind == "item_started"
        recent = cursor.setdefault("recent", [])
        provisional = cursor.setdefault("provisional", {})
        if identity in recent:
            # 工具返回和 shell 的退出事件可能乱序。正文不作为退出证据。
            if identity in provisional and not starting and (
                isinstance(item.get("exit_code"), int) or item.get("status") in {"failed", "cancelled"}
            ):
                previous = data["events"][provisional.pop(identity)]
                if isinstance(item.get("exit_code"), int):
                    previous["exit"] = item["exit_code"]
                if item.get("exit_code") or item.get("status") in {"failed", "cancelled"}:
                    previous["status"] = "error"
                data["corrections"] = data.get("corrections", 0) + 1
            return
        if typ == "CommandExecution":
            action = classify(item.get("command"))
            if not action and identity not in cursor["pending"]:
                return
            if action:
                node, note = action
            duration = item.get("duration")
            if isinstance(duration, dict) and all(isinstance(duration.get(k), int) for k in ("secs", "nanos")):
                fields["ms"] = duration["secs"] * 1000 + duration["nanos"] // 1000000
            if isinstance(item.get("exit_code"), int):
                fields["exit"] = item["exit_code"]
        else:
            node, note = "optimize", "应用文件变更"
        if not starting:
            if typ == "CommandExecution" and "exit" not in fields:
                provisional[identity] = len(data["events"])
            recent.append(identity)
            if len(recent) > 128:
                provisional.pop(recent[0], None)
            del recent[:-128]
        failed = item.get("status") in {"failed", "declined", "cancelled"} or fields.get("exit", 0) != 0
    else:
        return
    if starting:
        if identity in cursor["pending"]:
            return
        cursor["pending"][identity] = [node, note]
        status = "active"
    else:
        if identity in cursor["pending"]:
            node, note = cursor["pending"].pop(identity)
        status = "error" if failed else "observed"
    fields["parallel"] = sum(n == node for n, _ in cursor["pending"].values())
    record(data, stamp, node, status, note, **fields)


def poll(cursor, data, keys):
    """只推进完整行。截断、换文件、结束或取消后停止，避免跨会话读入。"""
    if not cursor or data.get("capture") != "live":
        return False
    before = cursor["offset"]
    try:
        with open(cursor["path"], "rb") as stream:
            stat = os.fstat(stream.fileno())
            if (stat.st_dev, stat.st_ino) != (cursor["device"], cursor["inode"]) or stat.st_size < before:
                data["capture"] = "lost"
                return True
            stream.seek(before)
            while stream.tell() < stat.st_size and data["capture"] == "live":
                line = stream.readline(LIMIT)
                large = len(line) == LIMIT
                while len(line) == LIMIT and not line.endswith(b"\n"):
                    line = stream.readline(LIMIT)
                if not line.endswith(b"\n"):
                    break
                cursor["offset"] = stream.tell()
                if large or ("claude" not in cursor and b'"event_msg"' not in line and b'"call_id"' not in line):
                    continue
                try:
                    row = json.loads(line)
                    if isinstance(row, dict):
                        handler = consume_claude if "claude" in cursor else consume
                        handler(row, cursor, data, keys)
                except (ValueError, TypeError, RecursionError):
                    data["capture"] = "lost"
    except OSError:
        data["capture"] = "lost"
    return cursor["offset"] != before or data["capture"] != "live"
