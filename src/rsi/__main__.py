"""make 命令入口。任务和原话从环境读取，不将它们拼到 shell 命令里。"""

import os
import sqlite3
import sys
import time

from .demo import GOAL
from .engine import execute
from .lifecycle import decide, resume, validate_strategy
from .records import Run
from .report import continuation
from .sources import load
from .spec import SKILL_DIR, Request, Stop
from .workbench import PORT, snapshot


def param(key):
    return os.environ.get(key.upper(), "").strip()


def paths():
    return {k: param(k) for k in ("project", "data", "prompt", "tools", "holdout", "config")}


def attach_board(run):
    key = param("rsi_board")
    if not key:
        return
    sys.path.insert(0, str(SKILL_DIR / "scripts"))
    import board
    from .report import NODES

    board.record_engine(key, run.info["id"], run.info["parent"])

    def observe(event):
        node, status = event["node"], event["status"]
        note = f"{NODES[node]} · 已测 {event['trials']} 个候选"
        if node == "lab" and status == "done" and run.info["trials"]:
            stats = run.info["trials"][-1]["stats"]
            note += f" · 修复 {stats['fixed']}，新增错误 {stats['regressed']}"
        if node == "verify" and run.info.get("acceptance"):
            acceptance = run.info["acceptance"]
            if not acceptance.get("meets") or acceptance.get("vote") != "pass":
                status = "returned"
        if event.get("terminal"):
            note += " · " + event["terminal"]
        elif node in ("human", "release") and status != "running":
            note = event["detail"]
        if node == "human" and status == "done":
            action = run.info.get("feedback", {}).get("action")
            status = {"pause": "waiting", "return": "returned"}.get(action, status)
        details = {}
        branch = event.get("branch", run.branch)
        if branch:
            details["branch"] = branch
        if status != "running":
            reviews = [r for r in run.info.get("reviews", []) if r["node"] == node and r.get("result")]
            if reviews:
                if node != "peer":
                    reviews = reviews[-1:]
                details["ballots"] = [
                    {k:v for k,v in ballot.items() if k != "reason"} |
                    ({"branch":r["item"]} if node == "peer" else {})
                    for r in reviews for ballot in r["ballots"]
                ]
                results = reviews[-1]["result"].values()
                if node != "peer" and status == "done" and set(results) != {"pass"}:
                    status = "returned" if "return" in results else "waiting"
            if node == "pool" and run.info["trials"]:
                note += " · " + ("可送验" if run.info["trials"][-1]["qualified"] else "未达到送验条件")
        try:
            board.record_engine(key, run.info["id"], run.info["parent"], node, status, note, **details)
        except (OSError, ValueError) as error:
            print(f"运行图同步已停止，原始记录仍保存在引擎中。{error}", file=sys.stderr)
            run.observer = None

    run.observer = observe


def announce(run):
    attach_board(run)
    run.overview(live=True)
    print(f"已受理。运行全图  {run.folder / 'overview.html'}", flush=True)
    port = param("web_port") or PORT
    print(f"如已启动 make web  http://127.0.0.1:{port}/#{run.info['id']}", flush=True)
    print(f"查看进度  make status RUN={run.info['id']}", flush=True)


def show(run):
    state = run.info
    if state["state"] == "running":
        state = {**state, **snapshot(run)}
        if not state["busy"]:
            state.pop("active", None)
    print(f"RUN={state['id']}  {state['state']}")
    if active := state.get("active"):
        print(active["detail"], active.get("member", ""))
        if "total" in active:
            print(f"已处理 {active['current']} / {active['total']}")
    elif state["state"] == "running":
        print(state["events"][-1]["detail"] if state["events"] else "正在核对输入")
    else:
        print(state["message"])
    if state.get("stats"):
        s = state["stats"]
        low = str(s["low"]) if s["scored"] else "未知"
        print(f"请求 {s['total']}，可评 {s['eligible']}，已评 {s['scored']}，低分 {low}")
    if state.get("locked"):
        print(f"送验版本 {state['locked']['branch']}，负责人 {state['locked']['owner']}")
    if state.get("acceptance"):
        a = state["acceptance"]
        print(f"独立验收 {a['n']} 个任务，改对 {a['fixed']} 个，改错 {a['regressed']} 个")
    if state.get("hint"):
        print(state["hint"])
    if state.get("next"):
        print("后续运行", state["next"])
    elif command := continuation(state):
        print("继续运行  " + command)
    if state.get("strategy"):
        print(state["strategy"]["status"])
    report = run.folder / "report.html"
    if report.exists():
        print(report)
    if (run.folder / "overview.html").exists():
        print(run.folder / "overview.html")


def wait_for_data(run, seconds, interval=60, on_start=None):
    """仅在当前前台进程等上游。不安装定时器，不触发业务采集或评分。"""
    cutoff = time.monotonic() + seconds
    if run.info["state"] != "waiting_data" or not seconds:
        return run
    ready = False
    with run.guard():
        try:
            run.working("wb", "等待上游数据和评分，定期核对进度")
            run.overview(live=True)
            while time.monotonic() < cutoff:
                time.sleep(min(interval, max(0, cutoff - time.monotonic())))
                data = load(run.request)
                if not data.gaps:
                    ready = True
                    break
                run.info.update(stats=data.stats, message="；".join(data.gaps))
                run.working("wb", "等待上游更新 · " + run.info["message"])
        finally:
            run.finish("waiting_data", run.info["message"], run.info["hint"])
    return resume(run, on_start=on_start) if ready else run


def main(action):
    os.umask(0o077)
    if action == "web":
        from .workbench.server import serve

        return serve(int(param("web_port") or PORT), paths())
    if action == "overview":
        from .workbench import export_overview

        print(export_overview())
        return 0
    wait = int(param("wait_seconds") or "0")
    if wait < 0:
        raise ValueError("WAIT_SECONDS 不能为负")
    if action == "demo":
        run = execute(Request.new(GOAL, source="demo"), on_start=announce)
    elif action == "run":
        req = Request.new(
            param("task"),
            source=param("source") or "auto",
            day=param("day"),
            policy=param("policy"),
            **paths(),
        )
        run = execute(req, on_start=announce)
    else:
        run = Run.load(param("run"))
        if action == "resume":
            run = resume(run, day=param("day"), source=param("source"), on_start=announce, **paths())
        elif action == "review":
            attach_board(run)
            run = decide(
                run,
                param("action"),
                os.environ.get("COMMENT", ""),
                param("route"),
                param("holdout"),
                announce,
                advice=param("advice"),
                coverage=param("coverage"),
            )
        elif action == "strategy":
            run = validate_strategy(run, param("studies").split())
        elif action != "status":
            raise ValueError("请运行 make help")
    if wait and action in ("run", "resume") and run.info["state"] == "waiting_data":
        show(run)
        print(f"前台等待，最长 {wait} 秒。中断后仍可通过 RUN 恢复。", flush=True)
        run = wait_for_data(run, wait, on_start=announce)
    show(run)
    return (
        1
        if run.info["state"].startswith("invalid_")
        or run.info["state"]
        in (
            "worker_error",
            "worker_timeout",
            "blocked_leakage",
            "interrupted",
            "baseline_changed",
            "incomplete_review",
            "conflict",
        )
        else 0
    )


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1] if len(sys.argv) == 2 else ""))
    except (OSError, ValueError, Stop, sqlite3.Error) as exc:
        print(f"RSI 未执行完成。{exc}", file=sys.stderr)
        sys.exit(2)
