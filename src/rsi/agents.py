"""按角色派发无会话的独立任务。模型只返回结构化建议，不能执行工作流动作。"""

import json
import os
import subprocess
import time
from collections import Counter
from dataclasses import asdict, fields
from pathlib import Path

from .spec import Rules, Stop, digest, read_json, required

# 键与架构图一致。固定角色和权限由引擎控制，适配器负责具体的研究与推理。
JOBS = {
    "architect": (
        "根据目标、材料和可改范围提出具体的研究方向和检验方法。不要假设未提供的权限。",
        {
            "direction": "要研究的失败表现",
            "measure": "如何复现和核对改进",
            "categories": ["从可研究场景中按目标筛选，逐项原样返回场景名，无匹配则为空"],
        },
    ),
    "scope": (
        "按目标、影响规模和成功对照选择一个待核实的场景，名称必须在计划内。"
        "优先级接近时，优先选择已留出独立验收题的场景。",
        {"category": "场景名称", "reason": "立项优先级依据"},
    ),
    "decide": (
        "只在已达标版本中选定一项送验。优先考虑净改善、风险和可回退性。若仍有重大疑点则返回 pause。",
        {"branch": "原样返回一个分支名或 pause", "reason": "择优依据或暂停理由"},
    ),
    "find": (
        "根据失败与成功样本提炼反复出现的问题，引用至少两个真实失败编号。无法确认共性则返回空列表。",
        {"issue": "可观察的失败表现", "ids": ["失败编号"]},
    ),
    "research": (
        "从指定角度独立分析证据和反例。仅引用给定的失败编号，不能把评分当作根因。"
        "无可检验的改法时 ids 返回空数组。",
        {
            "hypothesis": "原因假设",
            "prediction": "可检验的预测",
            "falsifier": "反证条件",
            "change": "建议的一项提示词改动",
            "ids": ["支持假设的失败编号"],
        },
    ),
    "design": (
        "结合原提案和反例设计单项改动。只允许追加通用回复规则。保留验证和推翻假设的方法。"
        "若提案明确要求组合，只合并列出的已测试改动。",
        {"design": "改动与对照方法", "risk": "最可能受损的原有能力"},
    ),
    "consult": (
        "作为原提案人，核对优化研究员的设计能否验证假设，结合互评意见列明要验证的条件。",
        {"check": "对照条件和必须覆盖的反例"},
    ),
    "reroute": (
        "根据验收失败摘要选择后续处理。原因不成立选 cause，改动有缺陷选 change，"
        "覆盖不足选 coverage，无法判断选 pause。不能批准送审。",
        {"route": "cause | change | coverage | pause", "reason": "依据"},
    ),
    "optimize": (
        "按审过的设计编写可直接追加到系统提示词的规则。只返回规则正文。"
        "严禁写入样本编号、个人信息、单题答案或额外权限。",
        {"append": "追加的提示词"},
    ),
    "vote": (
        "独立核对证据，指出具体支持理由或异议。证据不足选 evidence。发现数据泄漏等硬性风险时需指出依据。",
        {"vote": "pass | return | evidence", "reason": "理由"},
    ),
    "audit": (
        "分别判断观测能否支持预测、效果是否达到任务书要求，逐项独立表决。",
        {
            "attribution": "pass | return | evidence",
            "quality": "pass | return | evidence",
            "reason": "归因及达标依据",
        },
    ),
    "respond": ("在固定上下文上只生成最终回复。不得执行工具或对外操作。", {"answer": "最终回复"}),
    "grade": (
        "按给定的同一套评分标准独立判断回答是否解决任务。",
        {"score": "整数 0、1、4 或 5", "reason": "评分理由"},
    ),
    "extract": (
        "结合各提案的支持样本数、实测效果和人工反馈，判断是否值得在新课题验证指定的排序方法。"
        "只可提议优先试支持样本多的提案（support）或暂不提议（skip）。",
        {"order": "support | skip", "proposal": "依据与适用条件", "test": "同预算验证及放弃条件"},
    ),
}

REVIEW = {
    "plancheck": "目标、观测数据和评测依据是否匹配，是否严格满足授权和预算",
    "check": "同类问题是否在多个独立任务上出现，有无成功对照或评分误判",
    "peer": "证据是否支撑这条可证伪的假设，有无反例或其他解释",
    "review": "实验能否检验假设，只改变许可范围内的变量，有无退化检查",
    "audit": "预测是否成立，实测净改善、退化及成本是否满足预定条件",
    "verify": "只根据隔离验收结果核对净改善、严重退化、覆盖和预算是否达标",
    "validate": "多批新任务、同预算比较是否支持限定场景内复用策略",
}
LENSES = ("证据和样本代表性", "反例和其他解释", "实验边界与风险")


def configuration(path):
    if not path:
        return {}, Rules()
    file = Path(path)
    obj = read_json(file)
    if not isinstance(obj, dict) or set(obj) - {"command", "models", "rules", "grading", "rubric"}:
        raise ValueError("CONFIG 仅接受 command、models、rules、grading、rubric")
    command = obj.get("command")
    if not isinstance(command, list) or not command or not all(isinstance(s, str) and s for s in command):
        raise ValueError("command 必须是可信离线程序的非空参数数组")
    models = obj.get("models", {})
    if not isinstance(models, dict) or not all(isinstance(v, str) and v.strip() for v in models.values()):
        raise ValueError("models 应为角色到模型名的映射")
    options = obj.get("rules", {})
    if not isinstance(options, dict) or set(options) - {f.name for f in fields(Rules)}:
        raise ValueError("rules 包含未知参数")
    if obj.get("grading", "exact") not in ("exact", "judge"):
        raise ValueError("grading 应为 exact 或 judge")
    if "rubric" in obj:
        rubric = file.parent / required(obj["rubric"], "rubric")
        obj["rubric"] = required(rubric.read_text(encoding="utf-8"), "评分标准", 300000)
    # 将显式提供的本地适配程序指纹纳入锁定范围，不运行从业务项目中发现的脚本。
    obj["files"] = {
        arg: digest((file.parent / arg).read_bytes())
        for arg in command
        if not arg.startswith("-") and (file.parent / arg).is_file()
    }
    return obj, Rules(**options)


class Team:
    def __init__(self, config_file, demo=False):
        self.config, self.rules = configuration(config_file)
        self.cwd = Path(config_file).parent if config_file else None
        self.demo = demo
        self.rubric = self.config.get("rubric", "")
        self.calls = 0
        self.ledger = []
        self.votes = []
        self.on_call = None

    @property
    def kind(self):
        if self.demo:
            return "合成演示 · 规则角色"
        return "已指定离线程序" if self.config else "本地只读预检"

    def model(self, node, member):
        models = self.config.get("models", {})
        return models.get(member, models.get(node, models.get("default", "")))

    def identity(self):
        return {
            "mode": self.kind,
            "digest": digest(self.config),
            "models": self.config.get("models", {}),
            "rules": asdict(self.rules),
            "grading": self.config.get("grading", "exact"),
        }

    def _call(self, job):
        if self.demo:
            from .demo import act

            return act(job)
        if not self.config:
            raise Stop("needs_config", "尚未指定离线 Agent 与回放程序", "用 CONFIG=配置文件 恢复")
        try:
            # 每次启动新进程，显式限定环境变量。适配程序本身需由使用者信任。
            result = subprocess.run(
                self.config["command"],
                cwd=self.cwd,
                shell=False,
                env={
                    "PATH": os.pathsep.join(os.get_exec_path()),
                    "LANG": "C.UTF-8",
                    "PYTHONDONTWRITEBYTECODE": "1",
                    "NO_PROXY": "*",
                    "no_proxy": "*",
                },
                input=json.dumps(job, ensure_ascii=False, allow_nan=False).encode(),
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=self.rules.timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise Stop("worker_timeout", f"{job['member']} 执行超时") from exc
        except OSError as exc:
            raise Stop("worker_error", "无法启动已配置的本地程序，请核对 command") from exc
        if result.returncode:
            raise Stop("worker_error", f"{job['member']} 执行失败，退出码 {result.returncode}")
        try:
            return json.loads(result.stdout)
        except (ValueError, UnicodeError) as exc:
            raise Stop("invalid_reply", f"{job['member']} 未返回单个 JSON 对象") from exc

    def call(self, node, member, context, operation=None):
        if self.calls >= self.rules.max_calls:
            raise Stop("budget_exhausted", "已到本次离线调用上限，停止派发")
        op = operation or node
        instruction, schema = JOBS[op]
        job = {
            "node": node,
            "member": member,
            "operation": op,
            "model": self.model(node, member),
            "instruction": instruction,
            "fields": schema,
            "context": context,
        }
        self.calls += 1
        entry = {k: job[k] for k in ("node", "member", "model", "operation")}
        self.ledger.append(entry)
        if self.on_call:
            self.on_call(entry)
        started = time.monotonic()
        try:
            value = self._call(job)
            if not isinstance(value, dict) or set(value) != set(schema):
                raise ValueError("返回字段与约定不符")
            for k in schema:
                if k in ("ids", "categories"):
                    if not isinstance(value[k], list) or not all(isinstance(x, str) for x in value[k]):
                        raise ValueError(f"{k} 应为文本列表")
                    value[k] = list(dict.fromkeys(value[k]))
                elif k == "answer" and isinstance(value[k], str) and not value[k].strip():
                    value[k] = ""
                elif k == "score":
                    if type(value[k]) is not int or value[k] not in (0, 1, 4, 5):
                        raise ValueError("评分须为 0、1、4、5 之一")
                elif k == "order" and value[k] not in ("support", "skip"):
                    raise ValueError("排序建议只能为 support 或 skip")
                else:
                    value[k] = required(value[k], k, 32000 if k == "answer" else 4000)
            entry["status"] = "ok"
            return value
        except Stop as e:
            entry["status"] = e.state
            raise
        except ValueError as e:
            entry["status"] = "invalid_reply"
            raise Stop("invalid_reply", f"{member} 返回无效，{e}") from e
        finally:
            entry["ms"] = round((time.monotonic() - started) * 1000)

    def panel(self, node, context, item="", conflicts=()):
        """固定三席且各自看不到他人选票。票数只能用于审议，硬性门槛另验。"""
        members = tuple(f"{node}.{i}" for i in range(1, 4))
        if set(members).intersection(conflicts):
            raise Stop("conflict", "评委与作者或合作者冲突，请补齐独立席位")
        record = {"node": node, "item": item, "members": list(members), "ballots": []}
        self.votes.append(record)
        for member, lens in zip(members, LENSES):
            vote = self.call(
                node,
                member,
                {"question": REVIEW[node], "focus": lens, "material": context},
                "audit" if node == "audit" else "vote",
            )
            record["ballots"].append({"member": member, **vote})
        keys = ("attribution", "quality") if node == "audit" else ("vote",)
        result = {k: tally(members, record["ballots"], k) for k in keys}
        record["result"] = result
        return result if node == "audit" else result["vote"]


def tally(members, ballots, key="vote"):
    if len(set(members)) != len(members) or len(members) < 3:
        raise Stop("incomplete_review", "独立评委名单无效")
    valid = {}
    for ballot in ballots:
        who = ballot.get("member")
        if (
            who not in members
            or ballot.get(key) not in ("pass", "return", "evidence")
            or not isinstance(ballot.get("reason"), str)
            or not ballot["reason"].strip()
        ):
            raise Stop("incomplete_review", "评审身份、选项或理由缺失")
        if who in valid and valid[who] != ballot:
            raise Stop("incomplete_review", "同一席位提交了不同选票")
        valid[who] = ballot
    if set(valid) != set(members):
        raise Stop("incomplete_review", "须补齐全部有效选票")
    totals = Counter(b[key] for b in valid.values())
    for decision in ("pass", "return"):
        if totals[decision] > len(members) / 2:
            return decision
    return "evidence"
