"""只读接入查询工作台。按北京时间查询已有结果，不向工作台提交任务。"""

import json
import sqlite3
import zlib
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

from ..spec import BEIJING, LOW, SCORES, Case, Stop, digest, read_json


def locate(project, data):
    workbench = project if project.name == "query_agent_workbench" else project / "query_agent_workbench"
    defaults = workbench / "config" / "offline_defaults.json"
    directory = data or Path.home() / ".local/share/query_agent_latency"
    project = workbench.parent
    paths = {"project": str(project), "data": str(directory)}
    for name in ("latency", "replies", "needs"):
        db = directory / f"{name}.sqlite3"
        if db.is_file():
            paths[name] = str(db)
    for name, path in (
        ("defaults", defaults),
        ("rubric", project / "docs/query_agent_eval/reply_judge_qa_20261103/reply_judge.md"),
        ("evaluation", workbench / "backend/evaluation/reply_eval.py"),
        ("replay_reference", workbench / "backend/replay/offline.py"),
    ):
        if path.is_file():
            paths[name] = str(path)
    return paths


def _messages(raw):
    """只重放最后一次生成时已有的对话与工具结果，不重发工具调用。"""
    if not raw:
        return []
    try:
        envelope = json.loads(zlib.decompress(raw) if isinstance(raw, bytes) else raw)
        trace = envelope.get("node_output") or (envelope.get("param") or {}).get("node_output") or envelope
        if isinstance(trace, str):
            trace = json.loads(trace)
        while not trace.get("agents") and isinstance(trace.get("output"), dict):
            trace = trace["output"]
        agents = [a for a in trace.get("agents", []) if a.get("agent_id") == "search_agent"]
        if len(agents) != 1 or agents[0]["steps"][-1]["step_type"] != "llm":
            return []
        prompt = agents[0]["steps"][-1]["input"]["prompt"]
        if isinstance(prompt, list) and all(isinstance(m, dict) and m.get("role") for m in prompt):
            # 执行跟踪包含模型内部元信息。回放仅保留生成答案时可见的协议字段。
            messages = []
            for item in prompt:
                message = {k: item[k] for k in ("role", "content", "tool_call_id", "name") if k in item}
                if item.get("tool_calls"):
                    message["tool_calls"] = [
                        {k: call[k] for k in ("id", "type", "function")} for call in item["tool_calls"]
                    ]
                messages.append(message)
            return messages
    except (KeyError, IndexError, TypeError, AttributeError, ValueError, zlib.error):
        # 原始记录缺损仍计入分母，实验前会显式阻断缺少上下文的批次。
        return []
    return []


def _label(record, label):
    if label:
        body = json.loads(label)
        if not isinstance(body, dict):
            raise ValueError("工作台诉求标签应为对象")
        category = body.get("type")
        if isinstance(category, str) and category.strip():
            return category.strip()
    for step in record.get("steps") or []:
        if isinstance(step, dict) and isinstance(step.get("names"), list) and step["names"]:
            return "工具 " + step["names"][0]
    return "未分类"


def _ro(path):
    return Path(path).resolve().as_uri() + "?mode=ro"


def read_query(snapshot, day):
    paths = snapshot.paths
    if "defaults" in paths:
        cfg = read_json(Path(paths["defaults"]))
        if not isinstance(cfg, dict):
            raise ValueError("工作台 offline_defaults.json 应为对象")
        snapshot.prompt = cfg.get("system_prompt", "")
        snapshot.tools = cfg.get("tools", [])
    if not day:
        snapshot.gaps.append("缺少业务日期，请指定 DAY=YYYY-MM-DD")
    if not {"latency", "replies"}.issubset(paths):
        snapshot.gaps.append("未找到 latency.sqlite3 和 replies.sqlite3，请指定 DATA=数据库目录")
    if snapshot.gaps:
        return
    start = datetime.fromisoformat(day).replace(tzinfo=BEIJING)
    end = start + timedelta(days=1)
    bounds = (start.timestamp() * 1000, end.timestamp() * 1000)
    # 所有连接均使用只读 URI。主库与评分类库在同一事务内读取。
    with closing(sqlite3.connect(_ro(paths["latency"]), uri=True, timeout=5)) as db:
        for name in ("replies", "needs"):
            if name in paths:
                db.execute(f"ATTACH DATABASE ? AS {name}", (_ro(paths[name]),))
        db.execute("PRAGMA query_only = ON")
        db.execute("BEGIN")
        cursor = db.execute("SELECT value FROM state WHERE key='watermark'").fetchone()
        watermark = cursor[0] if cursor else ""
        if watermark:
            cutoff = datetime.fromisoformat(watermark.replace("Z", "+00:00"))
            if cutoff.tzinfo is None:
                raise ValueError("采集进度缺少时区")
        if not watermark or cutoff < end:
            snapshot.gaps.append(f"采集尚未覆盖 {day} 全天")
        with_labels = "needs" in paths
        label = "n.label" if with_labels else "NULL"
        join = "LEFT JOIN needs.labels n ON n.trace_id=q.id AND n.state='ok'" if with_labels else ""
        records = db.execute(
            f"""
            SELECT q.id, q.record, j.score, j.reason, j.prompt_sha,
                   h.score, h.note, d.score, {label}
            FROM requests q
            LEFT JOIN replies.judgments j ON q.id=j.trace_id AND j.status='ok'
            LEFT JOIN replies.corrections h ON q.id=h.trace_id
            LEFT JOIN replies.ds_judgments d ON q.id=d.trace_id AND d.status='ok'
            {join}
            WHERE q.at>=? AND q.at<? ORDER BY q.at,q.id
        """,
            bounds,
        )
        stats = snapshot.stats
        stats.update(
            watermark=watermark,
            total=0,
            skipped=0,
            scored=0,
            low=0,
            human=0,
            changed=0,
            pending=0,
            disagreements=0,
            missing_context=0,
        )
        rubrics = set()
        versions = set()
        seen = set()
        for trace, raw_record, luna, reason, rubric, human, note, ds, label in records:
            record = json.loads(raw_record)
            if not isinstance(record, dict) or not isinstance(record.get("response") or "", str):
                raise Stop("invalid_source", "请求记录或回复字段格式异常")
            if trace in seen or (record.get("trace_id") and record["trace_id"] != trace):
                raise Stop("invalid_source", "请求标识不一致或重复，不能关联评分")
            seen.add(trace)
            stats["total"] += 1
            answer = record.get("response") or ""
            if record.get("status") == "failed" or not answer.strip():
                stats["skipped"] += 1
                continue
            score = human if human is not None else luna
            if score is None:
                stats["pending"] += 1
                continue
            if score not in SCORES:
                raise Stop("invalid_source", "工作台评分不属于 0、1、4、5，请核对评分口径")
            stats["human"] += human is not None
            stats["changed"] += human is not None and luna is not None and human != luna
            stats["disagreements"] += human is None and ds is not None and (luna in LOW) != (ds in LOW)
            stats["scored"] += 1
            stats["low"] += score in LOW
            if human is None and rubric:
                rubrics.add(rubric)
            version = record.get("version") or ""
            versions.add(version)
            messages = []
            if not snapshot.gaps:
                row = db.execute("SELECT raw FROM requests WHERE id=?", (trace,)).fetchone()
                messages = _messages(row[0])
                stats["missing_context"] += not messages
            snapshot.cases.append(
                Case(
                    digest(trace)[:20],
                    digest(record.get("session_id") or trace),
                    _label(record, label),
                    {"query": record.get("query", ""), "messages": messages},
                    answer,
                    score,
                    ("人工评分。" + (note or "未附理由")) if human is not None else "按 Luna 评分",
                    version=version,
                    judge_note=(f"Luna {luna} 分。{reason or ''}" if luna is not None else ""),
                )
            )
        stats["eligible"] = stats["total"] - stats["skipped"]
        stats["versions"] = len(versions)
        stats["score_rules"] = len(rubrics)
        if stats["pending"]:
            snapshot.gaps.append(f"还有 {stats['pending']} 条可评回复没有人工分或 Luna 分")
        if len(rubrics) > 1 or len(versions) > 1:
            raise Stop(
                "needs_scope",
                "同日存在多个业务版本或评分标准，须按版本分批",
                "请用 DATA 提供同一版本的 JSONL，并指定 SOURCE=jsonl",
            )
