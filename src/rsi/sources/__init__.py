"""数据源发现仅检查约定文件名。用户显式指定的路径优先。"""

import json
from pathlib import Path

from ..spec import LOW, ROOT, SCORES, Case, Snapshot, Stop, digest, read_json, required
from .query import locate, read_query


def inputs_from_file(path, sealed=False):
    """每条是一次独立任务，相关追问放入同一 input，禁止按行随机拆分。"""
    with path.open(encoding="utf-8") as stream:
        for line_no, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
                if not isinstance(row, dict) or not isinstance(row.get("input"), dict) or not row["input"]:
                    raise ValueError("需要非空 input 对象")
                task = required(row.get("task_id"), "task_id")
                category = required(row.get("category"), "category", 120)
                score = row.get("score", 5 if sealed else None)
                if type(score) is not int or score not in SCORES:
                    raise ValueError("score 只能为 0、1、4、5")
                batch = row.get("batch", 1 if sealed else 0)
                if type(batch) is not int or (batch < 1 if sealed else batch != 0):
                    raise ValueError("只有独立验收集能指定 batch，且须为正整数")
                if type(row.get("critical", False)) is not bool:
                    raise ValueError("critical 应为布尔值")
                for field in ("answer", "reason", "reference", "version"):
                    if not isinstance(row.get(field, ""), str):
                        raise ValueError(f"{field} 应为文本")
                if not sealed:
                    required(row.get("answer"), "answer", 100000)
                yield Case(
                    digest(task)[:20],
                    digest(task),
                    category,
                    row["input"],
                    row.get("answer", ""),
                    score,
                    row.get("reason", ""),
                    row.get("reference", ""),
                    row.get("critical", False),
                    batch,
                    row.get("version", ""),
                    coverage=required(row["coverage"], "coverage", 80) if "coverage" in row else "",
                )
            except ValueError as e:
                raise ValueError(f"{path.name} 第 {line_no} 行格式错误，{e}") from e


def check_isolation(data):
    groups = set()
    inputs = {}
    for c in data.cases + data.holdout:
        # 即使换了 task_id，同样的输入也不能跨集合。一组的多轮查询单独归并。
        if "messages" in c.inputs:
            messages = c.inputs["messages"]
            if not isinstance(messages, list) or any(
                not isinstance(m, dict) or not isinstance(m.get("role"), str) for m in messages
            ):
                raise ValueError("input.messages 必须是含有 role 的对话数组")
            systems = [m.get("content") for m in messages if m["role"] == "system"]
            if data.source == "jsonl" and systems and systems != [data.prompt]:
                raise Stop("baseline_changed", "输入中的系统提示词与基线不一致，请核对 PROMPT")
        _, identity = c.identifiers()
        if c.group in groups and (c.batch or data.source != "query"):
            raise Stop("blocked_leakage", "任务重复或跨集合，请将同一任务的追问与改写归在一起")
        if identity in inputs and (inputs[identity] != c.batch or data.source != "query"):
            raise Stop("blocked_leakage", "发现重复输入，停止本次实验，请重新划分数据")
        groups.add(c.group)
        inputs[identity] = c.batch


def load(request):
    if request.source == "demo":
        from ..demo import dataset

        snapshot = dataset()
    else:
        base = Path(request.project) if request.project else ROOT.parent / "search_agent"
        data = Path(request.data) if request.data else None
        if request.project and not base.is_dir():
            raise Stop("needs_input", "指定项目目录不存在", "用 PROJECT=项目目录 补充后恢复")
        source = request.source
        if source == "auto":
            if data and (data.is_file() or data.suffix == ".jsonl"):
                source = "jsonl"
            elif data and (data / "latency.sqlite3").is_file():
                source = "query"
            elif not data and request.project and (base / "cases.jsonl").is_file():
                source = "jsonl"
            elif (
                request.project
                and ((base / "query_agent_workbench").is_dir() or base.name == "query_agent_workbench")
            ) or (
                not request.project
                and any(
                    word in request.task.lower().replace(" ", "")
                    for word in ("查询agent", "queryagent", "search_agent", "查询助手")
                )
            ):
                source = "query"
            else:
                raise Stop(
                    "needs_input",
                    "尚未识别要接入的项目",
                    "指定 PROJECT=项目目录 或 DATA=任务.jsonl，查询工作台可指定 SOURCE=query",
                )
        if source == "query":
            snapshot = Snapshot("query", locate(base, data))
            read_query(snapshot, request.day)
        else:
            if not data and request.project:
                data = base / "cases.jsonl"
            if not data or not data.is_file():
                raise Stop("needs_input", "未找到研究样本", "指定 DATA=任务.jsonl")
            base = base if request.project else data.parent
            snapshot = Snapshot("jsonl", {"data": str(data), "project": str(base)})
            snapshot.cases = list(inputs_from_file(data))
            if len({c.version for c in snapshot.cases}) > 1:
                raise Stop("needs_scope", "请先按业务版本分批，不能混合多个基线")
        for key, default in (("prompt", "prompt.txt"), ("tools", "tools.json")):
            hint = getattr(request, key)
            path = Path(hint) if hint else base / default
            if hint or (source == "jsonl" and path.is_file()):
                if not path.is_file():
                    raise Stop("needs_input", f"未找到指定的 {key} 文件")
                snapshot.paths[key] = str(path)
                setattr(
                    snapshot, key, path.read_text(encoding="utf-8") if key == "prompt" else read_json(path)
                )
        if (
            not isinstance(snapshot.prompt, str)
            or not isinstance(snapshot.tools, list)
            or not all(
                isinstance(t, dict) and isinstance(t.get("function", {}), dict) for t in snapshot.tools
            )
        ):
            raise ValueError("提示词应为文本，工具描述应为 JSON 数组")
        if request.holdout:
            path = Path(request.holdout)
            if not path.is_file():
                raise Stop("needs_input", "未找到指定的独立验收集")
            snapshot.holdout = list(inputs_from_file(path, sealed=True))
            versions = {c.version for c in snapshot.cases + snapshot.holdout if c.version}
            if len(versions) > 1:
                raise Stop("baseline_changed", "开发与验收使用的业务版本不同，须按版本分批")
    check_isolation(snapshot)
    if not snapshot.stats:
        n = len(snapshot.cases)
        snapshot.stats = dict(
            total=n,
            eligible=n,
            scored=n,
            low=sum(c.score in LOW for c in snapshot.cases),
            skipped=0,
            pending=0,
        )
    return snapshot
