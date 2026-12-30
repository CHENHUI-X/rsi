"""每次运行独立留档。审批只认指定运行的锁定版本。"""

import fcntl
import json
import os
import re
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from .spec import BEIJING, RUNS, Request, Stop, digest, read_json


def now():
    return datetime.now(BEIJING).isoformat(timespec="seconds")


def serialize(content):
    return json.dumps(content, ensure_ascii=False, indent=2, allow_nan=False) + "\n"


def save(path, content, exclusive=False):
    """同目录原子替换，独占写入用于防止审批重复消费。"""
    data = content if isinstance(content, str) else serialize(content)
    tmp = path.with_name(f".{path.name}.{uuid4().hex}")
    with tmp.open("x", encoding="utf-8") as handle:
        os.fchmod(handle.fileno(), 0o600)
        handle.write(data)
    try:
        if exclusive:
            os.link(tmp, path)
        else:
            os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


class Run:
    def __init__(self, root, info):
        self.root = Path(root)
        self.info = info
        self.folder = self.root / info["id"]
        self.branch = ""
        self._checkpoint = self._rendered = 0
        self._offline = False
        self.observer = None

    @classmethod
    def create(cls, request, root=RUNS, parent=None):
        topic = request.source
        if topic == "auto":
            topic = "research"
        run_id = f"{topic}/{datetime.now(BEIJING):%Y%m%d_%H%M%S}_{uuid4().hex[:10]}"
        info = {
            "id": run_id,
            "created": now(),
            "request": request.snapshot(),
            "parent": parent.info["id"] if parent else "",
            "state": "running",
            "message": "",
            "hint": "",
            "events": [],
            "trials": [],
            "proposals": [],
        }
        run = cls(root, info)
        run.folder.mkdir(parents=True, exist_ok=False, mode=0o700)
        run.persist()
        return run

    @classmethod
    def load(cls, run_id, root=RUNS):
        if not re.fullmatch(r"(?:query|demo|research|jsonl)/\d{8}_\d{6}_[0-9a-f]{10}", run_id):
            raise ValueError("RUN 应为命令返回的运行标识，如 research/日期_时间_编号")
        folder = Path(root) / run_id
        if folder.resolve() != Path(root).resolve() / run_id:
            raise ValueError("运行目录不能指向其他位置")
        path = folder / "state.json"
        if path.is_symlink():
            raise ValueError("运行记录不能指向其他位置")
        info = read_json(path)
        if not isinstance(info, dict) or info.get("id") != run_id:
            raise ValueError("运行标识与记录不一致")
        return cls(root, info)

    @property
    def request(self):
        return Request(**self.info["request"])

    def persist(self, refresh_overview=False):
        save(self.folder / "state.json", self.info)
        self._checkpoint = time.monotonic()
        if self._offline and (refresh_overview or self._checkpoint - self._rendered >= 1):
            self.overview(live=True)

    def overview(self, live=False):
        from .workbench import page, snapshot

        self._offline = live
        save(self.folder / "overview.html", page(snapshot(self, busy=live)))
        self._rendered = time.monotonic()

    def working(self, node, detail, **progress):
        """换节点或开始长调用时立即更新运行图。逐题进度限频写入。"""
        previous = self.info.get("active", {})
        self.info["active"] = dict(node=node, branch=self.branch, detail=detail, time=now(), **progress)
        new_step = previous.get("node") != node or previous.get("branch") != self.branch
        new_member = "member" in progress and progress["member"] != previous.get("member")
        refresh = new_step or (new_member and not previous.get("current"))
        if refresh or time.monotonic() - self._checkpoint >= 0.2:
            self.persist(refresh_overview=refresh)
        if new_step and self.observer:
            self.observer(dict(node=node, status="running", trials=len(self.info["trials"])))

    def calling(self, entry):
        from .report import NODES

        raw = entry["node"]
        last = self.info.get("active", {})
        if raw in ("respond", "grade") or entry["operation"] == "grade":
            node = last.get("node", "lab")
            progress = {k: last[k] for k in ("current", "total") if k in last}
            detail = last.get("detail", "对照回放")
        elif raw == "scope":
            # 主管先选取待核实的场景，问题审查通过后才正式立项。
            node, detail, progress = "find", "主管选择待核实的场景", {}
        else:
            node = "decide" if raw == "reroute" else raw
            detail = NODES[node]
            progress = {}
        entry.update(at=now(), stage=node, branch=self.branch, status="running")
        self.working(node, detail, member=entry["member"], model=entry["model"], **progress)

    def mark(self, node, message, status="done"):
        event = dict(
            time=now(),
            node=node,
            detail=message,
            status=status,
            branch=self.branch,
            calls=len(self.info.get("calls", [])),
            reviews=len(self.info.get("reviews", [])),
            trials=len(self.info["trials"]),
        )
        if node != "mem":
            self.info.pop("active", None)
        self.info["events"].append(event)
        with (self.folder / "events.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(event, ensure_ascii=False) + "\n")
        self.persist()
        if self.observer:
            self.observer(event)

    def finish(self, state, message, hint=""):
        from .report import render

        active = self.info.pop("active", None)
        if active:
            self.info["stopped_at"] = active["node"]
        self.info.update(state=state, message=message, hint=hint, updated=now())
        self._offline = False
        self.persist()
        save(self.folder / "report.html", render(self.info))
        self.overview()
        if self.observer and not self.info.get("next") and not self.info.get("feedback") and state != "awaiting_human":
            from .workbench import summary

            node = summary(self, busy=False)["focus"]
            if state == "no_issue":
                status = "done"
            elif state.startswith("needs_") or state in ("waiting_data", "insufficient_evidence"):
                status = "waiting"
            else:
                status = "returned" if state in ("verification_failed", "returned", "no_candidate") else "failed"
            self.observer(dict(node=node, status=status, terminal=state, trials=len(self.info["trials"])))

    def store_lock(self, version):
        save(self.folder / "candidate.json", version, exclusive=True)
        self.info["locked"] = version
        self.info["lock_sha"] = digest(version)

    def check_lock(self):
        from .trials import lock

        if not self.info.get("locked") or self.info["lock_sha"] != digest(self.info["locked"]):
            raise Stop("invalid_lock", "送验版本记录不完整或已被修改")
        version = read_json(self.folder / "candidate.json")
        if (
            digest(version) != self.info["lock_sha"]
            or read_json(self.folder / "plan.json") != self.info["plan"]
            or lock(self.info["plan"], version) != version["id"]
        ):
            raise Stop("invalid_lock", "送验文件与锁定记录不符，停止流转")
        return version

    @contextmanager
    def guard(self):
        with (self.folder / ".lock").open("a") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise ValueError("该任务正在执行，请稍后查看状态") from exc
            if read_json(self.folder / "state.json") != self.info:
                raise ValueError("运行状态已变化，请读取最新记录后操作")
            yield

    def ancestors(self):
        cursor = self
        visited = set()
        while cursor:
            if cursor.info["id"] in visited:
                raise ValueError("运行记录存在循环引用")
            visited.add(cursor.info["id"])
            yield cursor
            parent = cursor.info["parent"]
            cursor = self.load(parent, self.root) if parent else None

    def used_tasks(self):
        """恢复前可能已给研究组看过题目，即使当时还未锁版。"""
        development, sealed = set(), set()
        for run in self.ancestors():
            cohort = run.folder / ".cohort.json"
            if cohort.exists() or run.info.get("samples"):
                development.update(read_json(cohort))
            record = run.folder / ".sealed.json"
            if record.exists() or run.info.get("acceptance"):
                sealed.update(read_json(record)["reserved"])
        return development, sealed

    def record_development(self, cases):
        path = self.folder / ".cohort.json"
        keys = {key for case in cases for key in case.identifiers()}
        if keys & self.used_tasks()[1]:
            raise Stop("invalid_input", "开发数据与历史验收任务重叠")
        if path.exists():
            keys.update(read_json(path))
        save(path, sorted(keys))

    def reserve_holdout(self, cases, category, rules, check, coverage=""):
        previously = set.union(*self.used_tasks())
        batches = sorted({c.batch for c in cases})
        for batch in batches:
            fresh = [c for c in cases if c.batch == batch and c.category == category]
            if len(fresh) < rules.min_holdout or (coverage and not any(c.coverage == coverage for c in fresh)):
                continue
            keys = {key for c in fresh for key in c.identifiers()}
            if keys.intersection(previously):
                continue
            check(fresh)
            save(
                self.folder / ".sealed.json",
                {"day": self.request.day, "reserved": sorted(keys)},
                exclusive=True,
            )
            return fresh
        raise Stop(
            "needs_holdout",
            f"「{category}」需要至少 {rules.min_holdout} 个同批未用的验收任务"
            + (f"，其中须包含 coverage 为「{coverage}」的任务" if coverage else ""),
            "提供新的 HOLDOUT=独立验收.jsonl 后恢复。保持原候选和评分标准不变",
        )
