"""增量读取当前 Codex 或 Claude Code 会话的本轮事件。浏览器仅接收操作摘要、允许展示的名称及数值。"""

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


def target_type(paths):
    """仅返回预定义的文件类别，避免把路径、搜索词或参数带入运行图。"""
    types = set()
    for path in paths:
        suffix = Path(path).suffix.lower()
        if suffix in {".csv", ".tsv", ".jsonl", ".parquet"}:
            types.add("数据文件")
        elif suffix in {".md", ".rst"}:
            types.add("文档")
        elif suffix in {".py", ".js", ".ts", ".jsx", ".tsx", ".go", ".rs", ".java", ".sh"}:
            types.add("源码")
        elif suffix in {".html", ".css", ".vue"}:
            types.add("页面文件")
        elif suffix in {".toml", ".yaml", ".yml", ".ini"}:
            types.add("配置文件")
    if "数据文件" in types:
        return "数据文件"
    return types.pop() if len(types) == 1 else "文件"


READ_ACTIONS = {
    "cat": "读取", "head": "查看开头", "tail": "查看末尾", "less": "浏览",
    "wc": "统计", "jq": "提取字段", "cut": "提取列", "awk": "处理文本", "sed": "按行处理",
    "rg": "搜索内容", "grep": "搜索内容", "Read": "读取", "Grep": "搜索内容", "Glob": "查找文件",
}


COMMON = {"README.md", "AGENTS.md", "SKILL.md", "Makefile", "pyproject.toml", "package.json", "requirements.txt"}


def display_name(value):
    if (not re.fullmatch(r"[\w][\w.-]{0,76}\.(?:py|js|ts|jsx|tsx|go|rs|java|sh|html|css|vue|md)", value)
            or re.search("secret|private|token|credential|password|holdout|验收", value, re.I)):
        raise ValueError("只能指定非敏感的源码或文档文件名")
    return value


def names(args, allowed):
    # 只返回预先允许的名称，不拼接搜索词、文件路径或命令输出。
    known = COMMON.union(allowed)
    found = list(dict.fromkeys(Path(arg).name for arg in args if Path(arg).name in known))
    return "、".join(found[:3])


def read_action(tool, args, allowed=()):
    target = target_type(args)
    action = READ_ACTIONS[tool]
    if tool == "wc" and "-l" in args:
        action = "统计行数"
    if tool == "rg" and "--files" in args:
        action = "列出文件"
    if tool == "sed" and "-n" in args:
        action = "按行查看"
    paths = [a for a in args if not a.startswith("-")]
    if tool in {"rg", "grep", "sed", "awk", "jq"} and "--files" not in args:
        paths = paths[1:]
    visible = names(paths, allowed)
    if visible:
        target = visible + (" 等" if len(paths) > 1 else "")
    return ("wb" if target_type(args) == "数据文件" else "architect",
            f"{action} · {tool}" if target == "文件" else f"{action} · {target} · {tool}")


def classify(command, allowed=()):
    """只对可识别的命令归类。脚本退出不能代表实验达标。"""
    if isinstance(command, list):
        if not command or not all(isinstance(x, str) for x in command):
            return None
        command = command[-1] if "-c" in command or "-lc" in command else shlex.join(command)
    if not isinstance(command, str) or re.search(
        r"(?:\bpython[0-9.]*\s+(?:-\w+\s+)*\S*\bboard\.py\b|\bmake\s+(?:stop-)?board\b)", command
    ):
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
        actions = [classify(part, allowed) for part in segments[index:index+5] if part.strip()]
        parts = [item[1] for item in actions if item and item[1] != "执行命令"]
        return "", "组合命令 · " + " / ".join(parts[:3]) if parts else "执行多条命令"
    program = Path(tokens[0]).name
    if program in {"cat", "sed"} and (">" in segment or "-i" in tokens):
        return "", "执行文件操作"
    if program in READ_ACTIONS:
        return read_action(program, tokens[1:], allowed)
    if program == "git":
        actions = {"status": "检查工作区", "diff": "核对改动", "log": "查看提交历史",
                   "show": "查看版本内容", "ls-files": "列出跟踪文件", "branch": "检查分支"}
        sub = tokens[1] if len(tokens) > 1 else ""
        if sub in actions:
            return "architect", f"{actions[sub]} · git {sub}"
        return "", "执行版本操作 · git"
    if program in {"ls", "find", "pwd", "tree"}:
        return "architect", "检查项目目录 · " + program
    if program in {"pytest", "py.test"}:
        return "lab", "执行测试 · " + program
    if program in {"python", "python3", "bash", "sh", "make"}:
        if program in {"python", "python3"} and ("<<" in segment or "-c" in tokens):
            if re.search(r"\b(?:read_csv|read_parquet|read_json|DictReader|csv\.reader)\s*\(", script):
                if re.search(r"\b(?:sum|mean|groupby|value_counts)\s*\(", script):
                    return "find", "执行数据统计"
                return "wb", "执行数据读取脚本"
            return "", "执行 Python 脚本"
        args = [a for a in tokens[1:] if not a.startswith("-")]
        name = Path(args[0]).stem if args else ""
        visible = names(args[:1], allowed)
        if visible and program != "make":
            return ("lab" if name in {"test", "eval", "evaluate", "benchmark"} else "",
                    f"运行脚本 · {program} {visible}")
        if name in {"test", "check", "pytest", "unittest", "eval", "evaluate", "benchmark", "compare"}:
            if program == "make" and args[0] == name:
                return "lab", "执行检查 · make " + name
            return "lab", "运行测试或评估 · " + name
        if name in {"train", "finetune"}:
            return "optimize", "调用训练脚本"
        if name in {"analyze", "analyse", "analyze_errors"}:
            return "find", "执行分析脚本"
    return "", "执行命令"


def active_node(data, fallback):
    """主会话命令跟随已登记的工作，避免把探索时的基线检查当成后续实验。"""
    route = data.get("flow", {}).get("route")
    if route and route[-1] >= data.get("resume_at", 0):
        current = data["events"][route[-1]]
        if current["status"] == "running":
            return current["node"]
    flow = data.get("flow", {})
    if flow.get("revision") and flow.get("next"):
        return flow["next"]
    return fallback


def record(data, cursor, identity, stamp, node, status, note, origin="codex", **fields):
    # 宿主调用 ID 只保存在私有游标中。序号取自追加位置，接续后也不会复用。
    opened = cursor.setdefault("opened", {})
    op = len(data["events"]) + 1
    if status == "active":
        opened[identity] = op
    else:
        op = opened.pop(identity, op)
    if data.get("flow", {}).get("revision"):
        fields["revision"] = data["flow"]["revision"]
    data["events"].append(dict(time=stamp, node=node, status=status,
                               note=note, origin=origin, op=op, **fields))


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
        stamp = datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00")).astimezone().isoformat(timespec="milliseconds")
    except (AttributeError, KeyError, ValueError, OverflowError):
        return
    pending = cursor["pending"]
    for part in parts:
        if kind == "assistant" and part.get("type") == "tool_use":
            call, tool, args = part.get("id"), part.get("name"), part.get("input")
            if not isinstance(call, str) or call in pending or not isinstance(args, dict):
                continue
            if tool == "Bash":
                action = classify(args.get("command"), cursor.get("show_files", ()))
                if not action:
                    continue
                node, note = action
            elif tool in ("Read", "Glob", "Grep"):
                node, note = read_action(tool, [str(args.get("file_path", ""))], cursor.get("show_files", ()))
            elif tool in ("Edit", "Write", "NotebookEdit"):
                target = target_type([str(args.get("file_path", ""))])
                node, note = "optimize", f"修改{target} · {tool}"
            elif tool in ("Agent", "Task"):
                name = str(args.get("name", ""))
                key = name.removeprefix("rsi_").split("_")[0]
                node, note = key if key in keys else "", "调用子 Agent · " + tool
            else:
                node, note = "", "调用工具"
            if tool not in ("Agent", "Task"):
                node = active_node(data, node)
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
        record(data, cursor, call, stamp, node, status, note, origin="claude",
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
        stamp = datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00")).astimezone().isoformat(timespec="milliseconds")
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
            if identity in cursor["pending"]:
                return
            cursor["agents"].setdefault(identity, len(cursor["agents"]) + 1)
            node, note = key if key in keys else "", "子 Agent"
        elif identity not in cursor["pending"]:
            return
        fields["actor"] = "子 Agent " + str(cursor["agents"].get(identity, ""))
        starting = phase == "started"
        failed = phase in {"failed", "interrupted", "cancelled"}
        if not starting:
            fields["result"] = phase
    elif typ in {"CommandExecution", "FileChange"}:
        starting = kind == "item_started"
        recent = cursor.setdefault("recent", [])
        provisional = cursor.setdefault("provisional", {})
        if typ == "CommandExecution":
            duration = item.get("duration")
            if isinstance(duration, dict) and all(type(duration.get(k)) is int and duration[k] >= 0
                                                  for k in ("secs", "nanos")):
                fields["ms"] = duration["secs"] * 1000 + duration["nanos"] // 1000000
            elif type(item.get("duration_ms")) is int and item["duration_ms"] >= 0:
                fields["ms"] = item["duration_ms"]
            if type(item.get("exit_code")) is int:
                fields["exit"] = item["exit_code"]
        if item.get("status") in {"failed", "declined", "cancelled", "interrupted"}:
            fields["result"] = item["status"]
        failed = "result" in fields or fields.get("exit", 0) != 0
        if identity in recent:
            # 工具返回可能早于结构化退出事件。只补齐同一操作，不解析返回正文。
            if identity in provisional and not starting and fields:
                previous = data["events"][provisional[identity]]
                previous.update(fields)
                if failed:
                    previous["status"] = "error"
                if "exit" in fields:
                    provisional.pop(identity)
                data["corrections"] = data.get("corrections", 0) + 1
            return
        if typ == "CommandExecution":
            action = classify(item.get("command"), cursor.get("show_files", ()))
            if not action and identity not in cursor["pending"]:
                return
            if action:
                node, note = action
        else:
            node, note = "optimize", "应用文件变更"
            changes = item.get("changes")
            if isinstance(changes, (dict, list)) and changes:
                fields["files"] = len(changes)
        if identity not in cursor["pending"]:
            node = active_node(data, node)
        if not starting:
            if typ == "CommandExecution" and "exit" not in fields:
                provisional[identity] = len(data["events"])
            recent.append(identity)
            if len(recent) > 128:
                provisional.pop(recent[0], None)
            del recent[:-128]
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
    record(data, cursor, identity, stamp, node, status, note, **fields)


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
