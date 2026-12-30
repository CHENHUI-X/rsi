"""运行图和工作台共用同一份视图。只读运行记录，不重新取数或调用模型。"""

import fcntl
import json
from functools import lru_cache
from pathlib import Path

from ..report import NODES, continuation
from ..spec import ROOT, digest


PORT = 8765
ASSETS = Path(__file__).parent
# 数据路径、执行命令、凭据、验收题和去重指纹不属于浏览器接口。
PUBLIC = (
    "id created updated parent next state message hint source events trials proposals prior_proposals "
    "scope finding groups stats unique runtime prompt_length tool_count reserved priority selection "
    "locked acceptance calls reviews previous_feedback feedback history strategy active stopped_at "
    "samples comparisons designs continuation prior_acceptance"
).split()

POSITIONS = {
    "waiting_data": "wb",
    "needs_config": "architect",
    "needs_rubric": "wb",
    "no_data": "wb",
    "no_issue": "find",
    "insufficient_evidence": "find",
    "needs_holdout": "verify",
    "verification_failed": "verify",
    "awaiting_human": "human",
    "paused": "human",
    "approved_offline": "release",
    "no_candidate": "decide",
    "unchanged": "optimize",
    "not_reproduced": "lab",
}


def is_busy(run):
    """执行进程持有排他锁。进程意外退出时，不能把上次写入的 running 当成仍在运行。"""
    try:
        with (run.folder / ".lock").open("rb") as lock:
            fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    except FileNotFoundError:
        return False
    return False


def summary(run, busy=None):
    s = run.info
    busy = (is_busy(run) if busy is None else busy) and not s.get("next")
    state = s["state"]
    active = s.get("active", {})
    if state == "running" and not busy:
        state = "interrupted"
    last = next((e["node"] for e in reversed(s["events"]) if e["node"] != "mem"), "goal")
    focus = POSITIONS.get(state, active.get("node") or s.get("stopped_at") or last)
    if busy and active:
        focus = active["node"]
    return {
        "id": s["id"],
        "state": state,
        "focus": focus,
        "busy": busy,
        "task": s["request"]["task"],
        "day": s["request"]["day"],
        "created": s["created"],
        "source": s.get("source", s["request"]["source"]),
        "parent": s["parent"],
        "next": s.get("next", ""),
    }


def snapshot(run, busy=None):
    info = run.info
    view = {key: info[key] for key in PUBLIC if key in info}
    # 旧运行将审批原话存在 comment 中，加载时同样不向浏览器返回。
    for key in ("feedback", "previous_feedback"):
        if view.get(key):
            view[key] = {k: v for k, v in view[key].items() if k != "comment"}
    if "history" in view:
        view["history"] = [{k: v for k, v in row.items() if k != "comment"} for row in view["history"]]
    view.update(summary(run, busy))
    if view["state"] == "interrupted" and info["state"] == "running":
        view.update(message="执行进程已退出，未收到结束记录。", hint="核对后从本轮恢复。")
    if not view["busy"]:
        view.pop("active", None)
    plan = info.get("plan", {})
    view["plan"] = {
        key: plan[key]
        for key in ("direction", "measure", "allowed", "rules", "branches", "policy")
        if key in plan
    }
    view["command"] = continuation({**info, "state": view["state"]})
    view["revision"] = digest(info)
    return view


@lru_cache(maxsize=1)
def assets():
    def read(name):
        return (ASSETS / name).read_text(encoding="utf-8")

    script = "\n".join(read(n) for n in ("workbench.js", "graph.js", "detail.js"))
    return read("index.html"), read("workbench.css"), script


def page(initial=None, settings=None):
    """单文件支持 file:// 查看。内容在最后一步插入，用户文本不解释为 HTML 或脚本。"""
    template, css, script = assets()
    data = json.dumps(
        dict(initial=initial, settings=settings, names=NODES), ensure_ascii=False, allow_nan=False
    )
    return (
        template.replace("/* CSS */", css)
        .replace("/* JS */", script)
        .replace("/* DATA */", data.replace("<", "\\u003c"))
    )


def export_overview(directory=ROOT / "local_data" / "exports"):
    """独立总图不绑定任何任务。同一份内容可以重复导出，不覆盖修改过的文件。"""
    directory.mkdir(parents=True, exist_ok=True)
    data = page().encode("utf-8")
    path = directory / f"overview_{digest(data)[:10]}.html"
    if path.is_symlink() or (path.exists() and (not path.is_file() or path.read_bytes() != data)):
        raise FileExistsError(f"保留已有文件，请先核对 {path}")
    if not path.exists():
        with path.open("xb") as handle:
            handle.write(data)
    return path
