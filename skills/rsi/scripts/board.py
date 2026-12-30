"""RSI Skill 的本地只读运行图。自动采集本轮活动，研究决定由宿主单独记录。"""

import argparse
from datetime import datetime
import fcntl
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import time


# -I 不将脚本目录加入导入路径。只加载与 Skill 一起分发的采集器。
sys.path.insert(0, str(Path(__file__).resolve().parent))
import capture

TEMPLATE = Path(__file__).resolve().parents[1] / "assets" / "board.html"
# 与工作台共用节点标识。Skill 单独分发，不导入业务仓库中的 Python 模块。
PHASES = [
    ("接入与规划", [
        ("goal", "接收任务", "发起人", "明确目标和交付物"),
        ("architect", "探索项目", "研究架构师", "定位数据和评估入口"),
        ("plancheck", "计划审查", "计划审查组", "核对指标、权限和资源"),
        ("engine", "启用计划", "研究引擎", "固定基线和停止条件"),
    ]),
    ("发现与立项", [
        ("wb", "读取数据", "数据源", "检查数据范围和缺项"),
        ("find", "发现问题", "发现 Agent", "对比失败与成功样本"),
        ("check", "问题审查", "问题审查组", "排除误判，核实影响"),
        ("scope", "确定课题", "主管 Agent", "选定研究范围和预算"),
    ]),
    ("研究与提案", [
        ("research", "独立提案", "独立研究员", "分别提出假设和预测"),
        ("peer", "交叉互评", "互评组", "用反例检验假设"),
        ("design", "设计实验", "提案人和优化研究员", "约定改动和对照条件"),
        ("review", "方案审查", "方案审查组", "检查能否区分不同原因"),
    ]),
    ("实验与择优", [
        ("optimize", "实施改动", "优化研究员", "实现或修订方案"),
        ("lab", "对照实验", "实验平台", "对比新旧结果"),
        ("audit", "实验审查", "实验审查组", "核查归因和收益"),
        ("pool", "登记候选", "候选方案库", "记录收益和风险"),
        ("decide", "选择方案", "主管 Agent", "锁定或退回方案"),
    ]),
    ("验收与交付", [
        ("verify", "独立验收", "独立验收组", "用未见数据复验"),
        ("report", "汇总证据", "研究引擎", "交付结论和依据"),
        ("human", "人工审批", "业务负责人", "决定是否允许发布"),
        ("release", "交付改动", "交付负责人", "按批准范围交付"),
    ]),
    ("研究方法改进", [
        ("memory", "人工意见", "反馈记录", "跟踪建议和效果"),
        ("mem", "研究记录", "研究记录库", "汇总历次研究证据"),
        ("extract", "提出策略", "策略研究员", "改进研究方法"),
        ("validate", "对比策略", "策略评估组", "用新课题验证"),
        ("policy", "采纳策略", "主管 Agent", "确认适用范围"),
    ]),
]
KEYS = [n[0] for _, phase in PHASES for n in phase]
STATES = ("running", "done", "waiting", "returned", "failed", "skipped")


def dump(data):
    return json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")


def write(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(value, encoding="utf8")
    tmp.replace(path)


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def save(folder, data):
    html = TEMPLATE.read_text(encoding="utf8").replace(
        "/*PAYLOAD*/", dump({"phases": PHASES, "run": data})
    )
    write(folder / "index.html", html)
    write(folder / "events.json", dump(data))


def load_state(folder):
    private = folder / "state.json"
    if private.exists():
        return read(private)
    # 更新 Skill 之前的运行记录仍然可以查看。
    return {"run": read(folder / "events.json")}


def persist(folder, state):
    if state["run"].get("capture") != "live":
        state["run"]["tool"] = False
    write(folder / "state.json", dump(state))
    save(folder, state["run"])


def capture_changes(folder, state):
    cursor, run = state.get("cursor"), state["run"]
    if not cursor or run.get("capture") != "live":
        return False
    owner = folder.parent / ("watch-" + cursor["thread"])
    if not owner.exists() or owner.read_text() != folder.name:
        run["capture"] = "stopped"
        return True
    changed = capture.poll(cursor, run, KEYS)
    if run["capture"] != "live":
        run["tool"] = False
    return changed


def collect(folder):
    with (folder / "lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        state = load_state(folder)
        run = state["run"]
        if run.get("capture") != "live":
            return False
        size, tool, corrections = len(run["events"]), run.get("tool"), run.get("corrections")
        if capture_changes(folder, state):
            write(folder / "state.json", dump(state))
            if (size != len(run["events"]) or tool != run.get("tool")
                    or corrections != run.get("corrections") or run["capture"] != "live"):
                save(folder, run)
        return run.get("capture") == "live"


def serve(folder):
    # 只提供当前任务的两个固定资源，地址不可枚举，不提供写操作或文件浏览。
    prefix = "/" + secrets.token_urlsafe(24) + "/"
    last = time.monotonic()

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(5)

        def do_GET(self):
            nonlocal last
            name = {prefix: "index.html", prefix + "events.json": "events.json"}.get(self.path)
            if not name or self.headers.get("Host") != host:
                self.send_error(404)
                return
            body = (folder / name).read_bytes()
            self.send_response(200)
            mime = "application/json" if name.endswith("json") else "text/html"
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command == "GET":
                self.wfile.write(body)
                last = time.monotonic()

        do_HEAD = do_GET

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        host = "127.0.0.1:%d" % server.server_port
        # 关停时等待已接收的请求发送完，避免浏览器只收到半页。
        server.daemon_threads = False
        server.timeout = 0.5
        write(folder / "server.json", dump([server.server_port, prefix]))
        tick, live = 0, False
        while live or time.monotonic() - last < 3600:
            if time.monotonic() >= tick:
                live = collect(folder) and time.time() - (folder / "state.json").stat().st_mtime < 3600
                tick = time.monotonic() + (0.6 if live else 3)
            server.handle_request()
            if not (folder / "server.json").exists() or read(folder / "server.json")[1] != prefix:
                break


def address(folder):
    path = folder / "server.json"
    if not path.exists():
        return None
    port, prefix = read(path)
    if not port:
        return None
    conn = HTTPConnection("127.0.0.1", port, timeout=1)
    try:
        conn.request("HEAD", prefix)
        if conn.getresponse().status == 200:
            return f"http://127.0.0.1:{port}{prefix}"
    except OSError:
        pass
    finally:
        conn.close()


def launch(folder):
    url = address(folder)
    if url:
        return url
    proc = subprocess.Popen(
        [sys.executable, "-I", "-B", str(Path(__file__).resolve()), "_serve", folder.name],
        cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, start_new_session=True,
    )
    for _ in range(80):
        if proc.poll() is not None:
            break
        time.sleep(0.05)
        url = address(folder)
        if url:
            return url
    raise OSError("本机服务未启动，可打开离线图")


def state_root():
    base = Path(os.environ.get("XDG_STATE_HOME", ""))
    return (base if base.is_absolute() else Path.home() / ".local/state") / "rsi"


def record_engine(key, run_id, parent, node, status, note):
    folder = state_root() / key
    if not re.fullmatch("[0-9a-f]{16}", key) or not folder.is_dir():
        raise ValueError("未找到指定运行图")
    with (folder / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = load_state(folder)
        data = state["run"]
        if data.get("finished") or "experiment" in state or state.get("engine") not in (None, parent, run_id):
            raise ValueError("该图已经结束或关联了另一个任务")
        state["engine"] = run_id
        event = dict(node=node, status=status, note=note, actor="回复优化引擎",
                     time=datetime.now().astimezone().isoformat(timespec="seconds"))
        # 进行中的节点单独显示，切换阶段时不把临时进度当作节点结论。
        if status == "running":
            data["working"] = event
        else:
            data.pop("working", None)
            data["events"].append(event)
        persist(folder, state)


def main(argv=None):
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="action", required=True)
    start = sub.add_parser("start")
    start.add_argument("title")
    start.add_argument("--no-capture", action="store_true")
    for name in ("show", "resume", "stop", "_serve", "event", "finish"):
        p = sub.add_parser(name)
        p.add_argument("run")
        if name == "event":
            p.add_argument("node", choices=KEYS)
            p.add_argument("status", choices=STATES)
            p.add_argument("note")
            p.add_argument("--input", default="")
            p.add_argument("--actor", default="")
            p.add_argument("--from", dest="source", choices=KEYS)
        if name == "finish":
            p.add_argument("note")
    args = parser.parse_args(argv)
    os.umask(0o077)
    root = state_root()
    new = args.action == "start"
    key = secrets.token_hex(8) if new else args.run
    folder = root / key
    if not re.fullmatch("[a-f0-9]{16}", key) or (not new and not folder.is_dir()):
        parser.error("任务不存在")
    if new:
        folder.mkdir(parents=True)
    if args.action == "_serve":
        return serve(folder)
    with (folder / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = {"run": {"title": args.title, "events": []}} if new else load_state(folder)
        data = state["run"]
        if args.action == "resume" and data.get("finished"):
            parser.error("已结束的任务不能接续")
        if args.action == "resume":
            capture_changes(folder, state)
        if new or args.action == "resume":
            disabled = new and args.no_capture
            state["cursor"] = None if disabled else capture.attach()
            data["tool"] = False
            if not new:
                data["resume_at"] = len(data["events"])
            if state["cursor"]:
                owner = root / ("watch-" + state["cursor"]["thread"])
                with (root / "watch.lock").open("a") as guard:
                    fcntl.flock(guard, fcntl.LOCK_EX)
                    write(owner, key)
            data["capture"] = "disabled" if disabled else "live" if state["cursor"] else "unavailable"
        else:
            capture_changes(folder, state)
        events = data["events"]
        now = datetime.now().astimezone().isoformat(timespec="seconds")
        if args.action == "stop":
            if data.get("capture") == "live":
                data["capture"] = "stopped"
            persist(folder, state)
            write(folder / "server.json", dump([0, ""]))
            print("已请求停止本机运行图，保留本地记录")
            return
        if new:
            events.append(dict(node="goal", status="done", note=args.title, time=now))
        elif args.action == "event":
            if data.get("finished"):
                parser.error("已结束的任务不能追加事件")
            if args.source and not any(e["node"] == args.source for e in events):
                parser.error("上游节点尚无记录")
            previous = next((e for e in reversed(events) if e["node"] == args.node), {})
            source = args.source
            if not source and previous.get("status") == "running":
                source = previous.get("source")
            events.append(dict(node=args.node, status=args.status, note=args.note, time=now,
                               input=args.input, actor=args.actor, source=source))
        elif args.action == "finish":
            if data.get("finished"):
                parser.error("任务已结束")
            if state.get("experiment", {}).get("pending") or data.get("working"):
                parser.error("实验尚未结束，请先核对实验结果")
            if "running" in {e["node"]: e["status"] for e in events if not e.get("origin")}.values():
                parser.error("仍有执行中的节点，请先记录其真实结果")
            data.update(finished=now, conclusion=args.note)
            if data.get("capture") == "live":
                data["capture"] = "ended"
        persist(folder, state)
        print("任务", key, "·", len(events), "条节点记录", "· 自动采集", data.get("capture", "disabled"))
        print("快照", folder / "index.html")
        server = folder / "server.json"
        if args.action not in ("show", "resume") and server.exists() and not read(server)[0]:
            return
        try:
            print("运行图", launch(folder))
        except OSError as error:
            print(error, file=sys.stderr)
        return key


if __name__ == "__main__":
    main()
