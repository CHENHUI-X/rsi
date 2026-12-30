"""单用户本机工作台。只接受任务参数，不接受命令、服务器文件名或任意文件下载。"""

import hmac
import json
import os
import sqlite3
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from queue import Queue
from urllib.parse import parse_qs, urlsplit

from ..demo import GOAL
from ..engine import execute
from ..lifecycle import decide, resume
from ..records import Run
from ..spec import RUNS, Request, Stop, digest
from . import PORT, page, snapshot, summary


class Workbench:
    def __init__(self, root=RUNS, paths=None, token=""):
        self.root = root
        self.paths = {
            key: os.path.realpath(os.path.expanduser(value)) for key, value in (paths or {}).items() if value
        }
        self.token = token
        self.settings = {
            "configured": bool(self.paths.get("config")),
            "project": bool(self.paths.get("project") or self.paths.get("data")),
            "holdout": bool(self.paths.get("holdout")),
            "protected": bool(token),
        }
        self.pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="rsi")
        self.slots = threading.BoundedSemaphore(3)

    def index(self):
        rows, errors = [], 0
        for topic in ("query", "demo", "research", "jsonl"):
            for path in (self.root / topic).glob("*/state.json"):
                try:
                    run = self.load(f"{topic}/{path.parent.name}")
                    rows.append(summary(run))
                except (OSError, ValueError, KeyError, TypeError):
                    errors += 1
        rows.sort(key=lambda r: (r["created"], r["id"]), reverse=True)
        return {"runs": rows, "errors": errors}

    def load(self, key):
        run = Run.load(key, self.root)
        return run

    def action(self, name, body, on_start):
        allowed = {
            "start": {"task", "source", "day"},
            "resume": {"id", "revision", "day", "source", "supplement"},
            "review": {"id", "revision", "action", "route", "comment", "advice", "coverage", "supplement"},
        }
        if (
            name not in allowed
            or not isinstance(body, dict)
            or set(body) - allowed[name]
            or not all(isinstance(v, str) for v in body.values())
        ):
            raise ValueError("操作或参数不合法")
        if name == "start":
            source = body.get("source", "auto")
            if source == "demo":
                req = Request.new(GOAL, source="demo")
            else:
                req = Request.new(body.get("task"), source=source, day=body.get("day", ""), **self.paths)
            return execute(req, self.root, on_start=on_start)

        run = self.load(body.get("id", ""))
        if digest(run.info) != body.get("revision") or run.info.get("next"):
            raise ValueError("运行已经更新，请查看最新一轮后再操作")
        # 从已有记录恢复也不能绕过服务启动时对适配程序的授权。
        if run.request.config and run.request.config != self.paths.get("config"):
            raise ValueError("需要用此任务原有的 CONFIG 启动工作台，或使用命令行操作")
        extra = {}
        if body.get("supplement") == "yes" and run.request.source != "demo":
            if name == "review" or any(r.info.get("locked") for r in run.ancestors()):
                if "holdout" in self.paths:
                    extra["holdout"] = self.paths["holdout"]
            else:
                extra = {k: v for k, v in self.paths.items() if not getattr(run.request, k)}
        if name == "resume":
            return resume(
                run, day=body.get("day", ""), source=body.get("source", ""), on_start=on_start, **extra
            )
        return decide(
            run,
            body.get("action"),
            body.get("comment"),
            body.get("route", ""),
            extra.get("holdout", ""),
            on_start,
            advice=body.get("advice", ""),
            coverage=body.get("coverage", ""),
        )

    def submit(self, name, body):
        # 只等到运行目录和排他锁建立。关闭网页不会取消后续执行。
        if not self.slots.acquire(blocking=False):
            raise ValueError("已有三个任务在运行，请稍后再提交")
        accepted = Queue()

        def work():
            try:
                return self.action(name, body, lambda run: accepted.put(run.info["id"]))
            finally:
                self.slots.release()

        future = self.pool.submit(work)
        future.add_done_callback(lambda f: accepted.put(None))
        run_id = accepted.get()
        if not run_id:
            run_id = future.result().info["id"]
        return {"id": run_id}


class Handler(BaseHTTPRequestHandler):
    server_version = "RSI"

    def log_message(self, format, *args):
        # 不将任务标识、请求参数或人工意见写入访问日志。
        pass

    def send_data(self, code, data, media="application/json"):
        if media == "application/json":
            data = json.dumps(data, ensure_ascii=False, allow_nan=False)
        buf = data.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", media + "; charset=utf-8")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Length", str(len(buf)))
        self.end_headers()
        self.wfile.write(buf)

    def handle_ui(self):
        api = self.server.app
        host = self.headers.get("Host", "")
        port = self.server.server_port
        if host not in (f"127.0.0.1:{port}", f"localhost:{port}"):
            return self.send_data(403, {"error": "仅允许本机访问"})
        parts = urlsplit(self.path)
        if self.command == "GET" and parts.path == "/":
            return self.send_data(200, page(settings=api.settings), "text/html")
        if (
            self.headers.get("X-RSI") != "1"
            or self.headers.get("Origin", "http://" + host) != "http://" + host
        ):
            return self.send_data(403, {"error": "请在当前工作台操作"})
        if api.token and not hmac.compare_digest(
            self.headers.get("Authorization", "").encode(), ("Bearer " + api.token).encode()
        ):
            return self.send_data(401, {"error": "工作台口令不正确"})
        if self.command == "GET":
            if parts.path == "/api/runs":
                return self.send_data(200, api.index())
            if parts.path == "/api/run":
                key = parse_qs(parts.query).get("id", [""])[0]
                view = snapshot(api.load(key))
                return self.send_data(200, view)
        if self.command == "POST" and parts.path in ("/api/start", "/api/resume", "/api/review"):
            if (
                self.headers.get("Origin") != "http://" + host
                or self.headers.get_content_type() != "application/json"
            ):
                return self.send_data(403, {"error": "操作来源不匹配"})
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 32768:
                return self.send_data(413, {"error": "请检查请求长度"})
            return self.send_data(202, api.submit(parts.path[5:], json.loads(self.rfile.read(size))))
        return self.send_data(404, {"error": "工作台没有这个入口"})

    def do_GET(self):
        try:
            self.handle_ui()
        except (ConnectionResetError, BrokenPipeError):
            return
        except FileNotFoundError:
            self.send_data(404, {"error": "找不到运行记录或所需文件"})
        except (ValueError, Stop, sqlite3.Error) as exc:
            self.send_data(400, {"error": str(exc)})
        except (OSError, KeyError, TypeError):
            self.send_data(500, {"error": "无法读取记录或执行操作，请核对运行目录和配置"})

    do_POST = do_GET


def serve(port=PORT, paths=None):
    if not 1024 <= port <= 65535 or port in (8046, 8047, 8099):
        raise ValueError("请指定未被占用的本地端口")
    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        server.app = Workbench(paths=paths, token=os.environ.get("RSI_WEB_TOKEN", ""))
        print(f"RSI 运行工作台  http://127.0.0.1:{port}/  ·  Ctrl+C 停止", flush=True)
        if not server.app.token:
            print("仅供可信单用户环境。共享机器请在环境变量 RSI_WEB_TOKEN 中设置访问口令。", file=sys.stderr)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("停止接收请求，等待已启动的任务结束。")
        finally:
            server.app.pool.shutdown(wait=True)
    return 0
