"""跨适配器的任务、样本和实验约束。"""

import hashlib
import json
import math
import os
import re
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

BEIJING = timezone(timedelta(hours=8))
ROOT = Path(__file__).resolve().parents[2]
# 安装包与源码共用引擎。安装目录会在升级时替换，不能在其中写入任务记录。
SKILL_DIR = ROOT if (ROOT / "SKILL.md").is_file() else ROOT / "skills/rsi"
DATA_ROOT = ROOT / "local_data"
if SKILL_DIR == ROOT:
    state = Path(os.environ.get("XDG_STATE_HOME", ""))
    DATA_ROOT = (state if state.is_absolute() else Path.home() / ".local/state") / "rsi/engine"
RUNS = DATA_ROOT / "runs"
SCORES = (0, 1, 4, 5)
LOW = (0, 1)


class Stop(Exception):
    """可解释的等待、拒绝或停止，保留已完成阶段的证据。"""

    def __init__(self, state, message, hint=""):
        super().__init__(message)
        self.state = state
        self.hint = hint


def digest(obj):
    if not isinstance(obj, bytes):
        obj = json.dumps(obj, ensure_ascii=False, sort_keys=True, allow_nan=False).encode()
    return hashlib.sha256(obj).hexdigest()


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def required(value, label, max_len=4000):
    if not isinstance(value, str) or not value.strip() or len(value) > max_len:
        raise ValueError(f"{label} 应为非空文本，最多 {max_len} 字")
    return value.strip()


def business_day(task, supplied="", today=None):
    """相对日期在首次受理时求值。重试直接读取存档中的绝对日期。"""
    today = today or datetime.now(BEIJING).date()
    if supplied:
        return date.fromisoformat(supplied).isoformat()
    days = set(re.findall(r"(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)", task))
    for name, delta in (("今天", 0), ("今日", 0), ("昨天", 1), ("昨日", 1), ("前天", 2)):
        if name in task:
            days.add((today - timedelta(days=delta)).isoformat())
    if len(days) > 1 or re.search(r"近.{0,3}[天日周月]|[本上下这]周|[本上]月|明天|\d+月\d+日|\d{8}", task):
        raise ValueError("本次按单个业务日研究，请用 DAY=YYYY-MM-DD 指定日期")
    if not days:
        return ""
    return date.fromisoformat(days.pop()).isoformat()


@dataclass
class Request:
    task: str
    day: str = ""
    source: str = "auto"
    project: str = ""
    data: str = ""
    prompt: str = ""
    tools: str = ""
    holdout: str = ""
    config: str = ""
    policy: str = ""

    @classmethod
    def new(cls, task, **options):
        task = required(task, "TASK")
        day = business_day(task, options.pop("day", ""))
        source = options.pop("source", "auto")
        if source not in ("auto", "query", "jsonl", "demo"):
            raise ValueError("SOURCE 只能为 auto、query、jsonl 或 demo")
        policy = options.pop("policy", "")
        paths = {k: str(Path(v).expanduser().resolve()) for k, v in options.items() if v}
        if source == "demo" and paths:
            raise ValueError("演示只使用内置合成数据，不能混入项目或模型配置")
        return cls(task=task, day=day, source=source, policy=policy, **paths)

    def snapshot(self):
        return asdict(self)


@dataclass(frozen=True)
class Rules:
    """保守的初始运行限制。每批的口径随任务书冻结。"""

    min_low: int = 2
    min_control: int = 1
    min_holdout: int = 4
    min_gain_pp: float = 1.0
    max_regressions: int = 0
    max_trials: int = 3
    max_calls: int = 600
    timeout: int = 60
    max_examples: int = 12
    max_per_group: int = 16

    def __post_init__(self):
        for name, value in asdict(self).items():
            if name == "min_gain_pp":
                if type(value) not in (int, float) or not math.isfinite(value) or not 0 < value <= 100:
                    raise ValueError("min_gain_pp 必须大于 0 且不超过 100")
                continue
            low = {"min_low": 2, "min_holdout": 2, "max_regressions": 0, "max_examples": 3}.get(name, 1)
            if type(value) is not int or value < low:
                raise ValueError(f"{name} 必须为不小于 {low} 的整数")
        if self.max_per_group < max(self.min_low, self.min_control) or self.max_examples <= self.min_low:
            raise ValueError("研究样本上限不能低于立项所需样本量")


@dataclass(frozen=True)
class Case:
    key: str
    group: str
    category: str
    inputs: dict
    answer: str
    score: int
    reason: str = ""
    reference: str = ""
    critical: bool = False
    batch: int = 0  # 0 为研究组可见数据，正整数为分批封存的独立验收集
    version: str = ""
    judge_note: str = ""
    coverage: str = ""

    @property
    def low(self):
        return self.score in LOW

    def evidence(self):
        if self.batch:
            raise ValueError("独立验收任务不能作为研究材料")
        return {
            "id": self.key,
            "category": self.category,
            "input": self.dialogue(),
            "answer": self.answer,
            "score": self.score,
            "reason": self.reason,
            "reference": self.reference,
            "version": self.version,
            "model_comment_only": self.judge_note,
        }

    def dialogue(self):
        # 每批系统提示词已单独传入一次。避免在每个例子里再重复上万字。
        if not self.inputs.get("messages"):
            return self.inputs
        return {**self.inputs, "messages": [m for m in self.inputs["messages"] if m["role"] != "system"]}

    def identifiers(self):
        # 只要重放对话一致，附加字段或任务编号变化也不能把原题变成新题。
        return self.group, digest(self.dialogue().get("messages") or self.inputs)


@dataclass
class Snapshot:
    source: str
    paths: dict
    prompt: str = ""
    tools: list = field(default_factory=list)
    cases: list = field(default_factory=list)
    holdout: list = field(default_factory=list)
    stats: dict = field(default_factory=dict)
    gaps: list = field(default_factory=list)

    def fingerprint(self):
        # 只保存摘要，不把线上回复、工具返回、答案或验收题复制到实验目录。
        return digest(
            {
                "source": self.source,
                "prompt": self.prompt,
                "tools": self.tools,
                "cases": [digest({k: v for k, v in asdict(c).items() if k != "coverage" or v})
                          for c in self.cases],
            }
        )
