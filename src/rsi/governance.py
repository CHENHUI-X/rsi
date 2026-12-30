"""研究任务的有效路径与证据。只在持有本地任务锁时更新，不接收任意下游状态。"""

from collections import Counter
import hashlib
import os
from pathlib import Path
import re
from uuid import UUID

from .spec import Stop, required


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


# 研究架构师指定任务类型和约束，引擎生成合法路径。单项测量无法直接升级为研究结论。
KINDS = {"analysis": "查明原因", "optimize": "离线优化", "delivery": "审批后交付"}
GROUPS = {"plancheck", "check", "research", "peer", "review", "audit", "verify"}
FIELDS = {
    "wb": ("population", "quality"),
    "find": ("issue", "control"),
    "scope": ("question", "impact"),
    "design": ("proposal", "owner", "change", "control", "risk"),
    "decide": ("candidate", "risk", "rollback"),
    "report": ("conclusion", "limitations"),
}
TITLES = dict(
    criteria="验收标准",
    population="数据范围",
    quality="质量检查",
    issue="问题",
    control="对照",
    question="研究问题",
    impact="影响",
    proposal="提案人",
    owner="优化负责人",
    change="改动",
    risk="风险",
    rollback="回退",
    candidate="候选",
    conclusion="结论",
    limitations="局限",
    hypothesis="假设",
    prediction="预测",
    falsifier="反证条件",
    basis="依据",
    reason="理由",
    score="候选得分",
    file="证据文件",
    group="独立分组",
    metric="指标",
    baseline="基线",
    stop="停止条件",
    topic="指定课题",
    budget="候选预算",
    target="目标值",
)
RETURN_TO = dict(check="wb", peer="research", review="design", audit="optimize", verify="research")


def check(ok, message):
    if not ok:
        raise ValueError(message)


def session():
    ids = [os.getenv(k) for k in ("CODEX_THREAD_ID", "CLAUDE_CODE_SESSION_ID") if os.getenv(k)]
    if len(ids) != 1:
        return None
    try:
        return UUID(ids[0]).hex
    except ValueError:
        return None


def texts(body, keys):
    return {key: required(body.get(key), key, 500) for key in keys}


def proof(root, value):
    """仅在私有状态保存相对引用。网页只显示数量，验收不回传原题。"""
    path = Path(required(value, "file", 512))
    resolved = (root / path).resolve()
    check(
        not path.is_absolute()
        and resolved.is_relative_to(root)
        and ".git" not in resolved.relative_to(root).parts
        and resolved.is_file()
        and resolved.stat().st_size > 0,
        "证据须为项目内非空文件",
    )
    h = hashlib.sha256()
    with resolved.open("rb") as handle:
        for block in iter(lambda: handle.read(1048576), b""):
            h.update(block)
    return {"file": str(path), "hash": h.hexdigest()}


def route(main, kind, topic):
    omitted = {}
    if topic:
        omitted["find"] = "已指定课题"
    if kind == "analysis":
        omitted.update(
            dict.fromkeys(
                ("design", "review", "optimize", "lab", "audit", "pool", "decide"), "只核实原因，不修改项目"
            )
        )
    if kind != "delivery":
        omitted.update(dict.fromkeys(("human", "release"), "无需交付改动"))
    return [k for k in main if k not in omitted], omitted


def current(s):
    return s["steps"][len(s["done"])] if len(s["done"]) < len(s["steps"]) else None


def emit(state, now, node, status, note, **fields):
    s, events = state["study"], state["run"]["events"]
    check(node == current(s), f"当前待处理 {current(s)}，不能登记 {node}")
    source = s.get("back") or s["steps"][len(s["done"]) - 1]
    events.append(
        dict(node=node, status=status, note=note, source=source, time=now, revision=s["revision"], **fields)
    )
    s["active"] = len(events) - 1
    if status == "done":
        s["done"].append(s.pop("active"))
        s.pop("back", None)


def plan(state, body, main, now):
    check(not state.get("engine") and ("experiment" not in state or state.get("study")), "已交由其他引擎运行")
    kind = body.get("kind")
    check(isinstance(kind, str) and kind in KINDS, "kind 应为 analysis、optimize 或 delivery")
    info = texts(body, ["baseline", "metric", "stop", "reason"])
    if "criteria" in body:
        info.update(texts(body, ["criteria"]))
    if "topic" in body:
        info.update(texts(body, ["topic"]))
    allowed = set(info) | {"kind", "file"}
    if kind != "analysis":
        allowed.add("experiment")
        exp = body.get("experiment")
        check(isinstance(exp, dict) and exp.get("metric") == info["metric"], "评测计划和指标不符")
        info.update(budget=exp["budget"], target=exp["target"])
    check(not set(body) - allowed, "计划含未授权字段，不能自定义绕过节点")
    old = state.get("study")
    if old:
        check(not (old["plan"]["kind"] == "delivery" and kind != "delivery"), "不能取消交付审批")
        check(current(old) and current(old) != "human", "已完成或待人工审批的计划不能直接替换")
        check(body["reason"] != old["plan"]["reason"], "调整计划请说明新的原因")
        if kind != "analysis":
            check(info["budget"] > old["spent"], "新预算须覆盖已消耗次数，并留有实验额度")
        state.setdefault("previous", []).append(old)
        archive_trials(state)
    steps, omitted = route(main, kind, info.get("topic"))
    root = Path(state["project"])
    artifact = proof(root, body.get("file"))
    check(artifact["hash"] not in state.get("sealed", []), "不能复用验收材料")
    s = state["study"] = dict(
        plan=body,
        steps=steps,
        omitted=omitted,
        info=info,
        revision=len(state.get("previous", [])) + 1,
        done=[0],
        owners=[],
        groups={},
        evidence={"architect": artifact},
        spent=old["spent"] if old else 0,
        history=[],
        design=None,
    )
    if old:
        s["history"].append({"reason": info["reason"], "to": "architect", "from": current(old)})
    emit(state, now, "architect", "done", KINDS[kind] + " · " + info["reason"], output=info)


def archive_trials(state):
    if "experiment" in state:
        state.setdefault("experiments", []).append(state.pop("experiment"))
        state["run"].pop("experiment", None)


def snapshot(state):
    s = state["study"]
    node = current(s)
    path = list(s["done"])
    if "active" in s:
        path.append(s["active"])
    view = dict(
        mode="skill",
        route=path,
        next=node,
        steps=s["steps"],
        omitted=s["omitted"],
        revision=s["revision"],
        kind=KINDS[s["plan"]["kind"]],
        plan=s["info"],
        history=s["history"],
        spent=s["spent"],
        gaps={},
    )
    if node:
        view["required"] = list(FIELDS.get(node, ()))
        if node in ("wb", "find"):
            view["required"].append("file")
        if node in GROUPS:
            view["required"] = ["group"]
    if "peer" in s["groups"] and s["groups"]["peer"].get("eligible"):
        view["eligible"] = s["groups"]["peer"]["eligible"]
    if s.get("design"):
        view["design"] = s["design"]
    if "experiment" in state and state["experiment"]["best"]:
        view["measurement"] = measurement(state)
    if s.get("locked"):
        view["locked"] = s["locked"]
    if node in s["groups"]:
        group = s["groups"][node]
        view["required"] = [
            "round",
            *(
                {
                    "research": ["hypothesis", "basis", "prediction", "falsifier"],
                    "audit": ["attribution", "quality", "reason"],
                    "peer": ["votes", "reason"],
                    "verify": ["vote", "reason", "file"],
                }.get(node, ["vote", "reason"])
            ),
        ]
        view["group"] = {
            "node": node,
            "members": list(group["members"]),
            "received": list(group["papers"]),
            "round": group["round"],
            "result": group.get("result"),
            "reconsidered": bool(group.get("supplement")),
        }
        if group.get("result") == "evidence":
            view["required"] = ["pause"] if group.get("supplement") else ["group", "supplement"]
        elif group.get("result") == "return":
            view["required"] = ["architect"]
    return view


def rework(state, target, reason, now):
    s, events = state["study"], state["run"]["events"]
    node = current(s)
    steps = s["steps"]
    check(target != node or node not in GROUPS, "不能重置当前分组，补证后申请复议或调整计划")
    check(target in steps[2:] and node and steps.index(target) <= steps.index(node), "退回目标无效")
    check(node != "human" or target in {"verify", "research", "optimize"}, "审批退回去向无效")
    check(target not in {"human", "release", "engine", "pool", "lab", "decide"}, "不能指定该退回节点")
    pos = steps.index(target)
    s["history"].append({"reason": reason, "to": target, "from": node})
    for key in steps[pos:]:
        group = s["groups"].pop(key, None)
        if group:
            s.setdefault("superseded", []).append(dict(node=key, group=group))
        s["evidence"].pop(key, None)
    if "decide" in steps[pos:]:
        s.pop("locked", None)
    if "peer" in steps[pos:]:
        s.pop("optimizer", None)
    elif s.get("optimizer") and target in ("design", "optimize"):
        s["optimizer"]["revisions"].append(dict(design=s.get("design"), reason=reason))
    if "design" in steps[pos:]:
        s["design"] = None
    if "optimize" in steps[pos:]:
        archive_trials(state)
    del s["done"][pos:]
    s["back"] = node if node != target else events[s["done"][-1]]["node"]
    emit(state, now, target, "waiting", "待重做 · " + reason, reset=True)


def reserved(state):
    taken = set(state.get("hosts", []))
    for book in [*state.get("previous", []), state["study"]]:
        taken.update(book["owners"])
    return taken


def roster(state, node, body, now):
    s = state["study"]
    check(node in GROUPS and node == current(s), "当前节点不接受分组")
    old = s["groups"].get(node)
    check(not old or old.get("result") == "evidence", "已有固定名单，不能替换")
    members = body.get("members")
    check(isinstance(members, dict) and len(members) >= 3, "至少需要三位独立成员")
    taken = reserved(state)
    names = {}
    for name, uid in members.items():
        check(re.fullmatch(r"[\w.-]{1,40}", name) and isinstance(uid, str), "成员代号或会话标识无效")
        identity = UUID(uid).hex
        check(identity not in taken, "成员重复或应回避，请使用独立会话")
        names[name] = identity
        taken.add(identity)
    if old:
        check(not old.get("supplement"), "复议仍无多数，本轮暂缓")
        required(body.get("supplement"), "补证说明")
        s.setdefault("reconsidered", []).append(old)
    s["owners"].extend(names.values())
    s["groups"][node] = dict(
        members=names,
        papers={},
        round=len(state["run"]["events"]),
        supplement=body["supplement"] if old else None,
    )
    if node == "verify" and "source" in body:
        s["groups"][node]["source"] = required(body["source"], "独立验收入口", 500)
    emit(state, now, node, "running", f"等待 {len(names)} 位成员独立提交", round=s["groups"][node]["round"])


def paper(state, node, body, now):
    s = state["study"]
    group = s["groups"].get(node)
    check(group and body.get("round") == group["round"] and not group.get("result"), "须先定席并指定有效轮次")
    actor = session()
    members = group["members"]
    check(actor and actor in members.values() and actor not in state["hosts"], "仅本轮独立成员可提交")
    name = next(k for k, v in members.items() if actor == v)
    papers = group["papers"]
    check(name not in papers, "同一成员不能重复投票")
    if node == "research":
        entry = texts(body, ("hypothesis", "basis", "prediction", "falsifier"))
        check(entry not in papers.values(), "提案完全重复")
    elif node == "peer":
        options = body.get("votes")
        check(
            isinstance(options, dict) and set(options) == set(s["groups"]["research"]["papers"]),
            "须逐项评审全部提案",
        )
        check(all(v in ("pass", "return", "evidence") for v in options.values()), "表决选项无效")
        entry = dict(votes=options, reason=required(body.get("reason"), "互评理由", 500))
    else:
        keys = ("attribution", "quality") if node == "audit" else ("vote",)
        entry = texts(body, (*keys, "reason"))
        check(all(entry[k] in ("pass", "return", "evidence") for k in keys), "表决选项无效")
        if node == "verify":
            artifact = proof(Path(state["project"]), body.get("file"))
            used = state.setdefault("sealed", [])
            check(
                artifact["hash"] not in used
                and artifact["hash"] not in {v["hash"] for v in s["evidence"].values()},
                "验收证据重复使用",
            )
            used.append(artifact["hash"])
            entry["proof"] = artifact["hash"]
    papers[name] = entry
    if len(papers) < len(members):
        emit(state, now, node, "running", f"{name} 已提交 · {len(papers)}/{len(members)}，收齐后公布",
             actor=name, round=group["round"])
        return
    if node == "research":
        emit(state, now, node, "done", f"已收到 {len(papers)} 份独立提案", proposals=papers, round=group["round"])
        return
    ballots = [dict(member=k, **v) for k, v in papers.items()]
    if node == "peer":
        proposals = s["groups"]["research"]["papers"]
        decisions = {p: tally(members, [dict(b, vote=b["votes"][p]) for b in ballots]) for p in proposals}
        group["eligible"] = [p for p, val in decisions.items() if val == "pass"]
        result = "pass" if group["eligible"] else "evidence" if "evidence" in decisions.values() else "return"
    else:
        results = [tally(members, ballots, key) for key in keys]
        result = "return" if "return" in results else "pass" if set(results) == {"pass"} else "evidence"
    group["result"] = result
    status = {"pass": "done", "return": "returned", "evidence": "waiting"}[result]
    # 未完成前只公布收件进度，验收组的原始依据始终留在私有记录中。
    summary = [
        {k: v for k, v in b.items() if k != "proof" and not (node == "verify" and k == "reason")}
        for b in ballots
    ]
    note = {"pass": "通过", "return": "退回", "evidence": "需补证"}[result]
    if node == "peer" and group["eligible"]:
        note += " · 保留提案 " + "、".join(group["eligible"])
    emit(state, now, node, status, f"{len(members)} 人表决 · {note}", ballots=summary, round=group["round"])
    if result == "return":
        target = RETURN_TO.get(node)
        if node == "audit" and results[0] == "return":
            target = "research"
        if target:
            reason = {
                "research": "重新核实原因",
                "design": "重新设计实验",
                "optimize": "修订改法",
                "wb": "补充数据",
            }[target]
            rework(state, target, "评审未通过，" + reason, now)
            if target in ("design", "optimize") and s.get("optimizer"):
                key = "quality" if node == "audit" else "vote"
                s["optimizer"]["revisions"][-1]["feedback"] = [
                    b["reason"] for b in ballots if b[key] == "return"
                ]
    elif result == "pass" and node == "plancheck":
        emit(state, now, "engine", "done", "按审核后的指标、范围和预算执行")
    elif result == "pass" and node == "audit":
        emit(state, now, "pool", "done", "登记已复核的实验结果", output=measurement(state))


def measurement(state):
    exp = state["experiment"]
    best = exp["trials"][exp["best"]]
    return dict(
        metric=exp["plan"]["metric"],
        baseline=exp["trials"][0]["score"],
        score=best["score"],
        candidate=best["digest"],
    )


def observe_experiment(state, events):
    """每轮测量保留明细，只有达标且通过回归的改动才交给实验审查组。"""
    exp, s = state["experiment"], state["study"]
    now = events[-1]["time"]
    trials = exp["trials"]
    # 启动候选即占用一次额度，防止实验中断后重排计划丢失计数。基线不计入预算。
    attempts = len(trials) + int(exp["pending"] is not None)
    s["spent"] = exp["offset"] + max(0, attempts - 1)
    node = current(s)
    check(node in ("optimize", "lab"), "未获准执行实验")
    for event in events:
        if event["node"] in ("optimize", "lab"):
            if node == "optimize" and event["node"] == "optimize" and event["status"] == "done":
                emit(state, now, node, "done", event["note"], actor="实验引擎")
                node = current(s)
            else:
                state["run"]["events"].append(dict(event, trial=True, revision=s["revision"]))
    if exp["pending"]:
        note = events[-1]["note"] if exp["pending"]["id"] else "测量原版基线"
        if current(s) == node and events[-1]["node"] == "optimize" and events[-1]["status"] == "done":
            note = "候选已生成，准备测量"
        emit(state, now, node, "running", note, actor="实验引擎")
    elif exp["status"] == "target_reached" and exp["best"]:
        emit(state, now, "lab", "done", "候选达到开发目标，待审查", output=measurement(state))
    else:
        failed = exp["status"] != "active"
        note = "原版已达目标，未产生新候选" if exp["status"] == "target_reached" else exp["next"]
        emit(state, now, node, "failed" if failed else "waiting", note, actor="实验引擎")


def validate_evidence(state):
    root = Path(state["project"])
    for row in state["study"]["evidence"].values():
        check(proof(root, row["file"]) == row, "证据已变化，请退回对应节点重新提交")


def submit(state, node, body, now):
    s = state["study"]
    check(node == current(s), f"请先处理 {current(s)}")
    validate_evidence(state)
    if node in GROUPS:
        return paper(state, node, body, now)
    check(node in FIELDS, "此节点只能由引擎或人工审批推进")
    out = texts(body, FIELDS[node])
    if node in ("wb", "find"):
        artifact = proof(Path(state["project"]), body.get("file"))
        check(artifact["hash"] not in state.get("sealed", []), "验收材料不能用于开发")
        s["evidence"][node] = artifact
    if node == "design":
        owner = s.get("optimizer")
        check(owner and session() == owner["session"], "请先指派优化研究员，由本人提交设计")
        check(all(out[k] == owner[k] for k in ("owner", "proposal")), "提案或负责人和指派记录不一致")
        s["design"] = out
    if node == "decide":
        check(out["candidate"] == measurement(state)["candidate"], "只能锁定已测量且复核通过的候选")
        s["locked"] = out["candidate"]
    emit(state, now, node, "done", next(iter(out.values())), output=out)


def decision(state, action, target, reason, now, advice=None):
    s = state["study"]
    check(current(s) == "human" and s["locked"] == measurement(state)["candidate"], "当前没有待审批候选")
    required(reason, "人工意见")
    if action == "return":
        required(advice, "可共享的修改建议", 500)
    state.setdefault("feedback", []).append(
        dict(
            action=action,
            reason=reason,
            time=now,
            target=target,
            advice=advice,
            candidate=s["locked"],
            revision=s["revision"],
        )
    )
    if action == "return":
        emit(state, now, "human", "returned", "人工退回")
        rework(state, target, advice, now)
    elif action == "pause":
        emit(state, now, "human", "waiting", "人工暂缓交付")
    else:
        check(action == "approve", "审批选项无效")
        emit(state, now, "human", "done", "人工批准交付本地补丁")
        emit(
            state,
            now,
            "release",
            "done",
            "交付已核验的补丁，未写入目标项目",
            output={"candidate": s["locked"]},
        )
