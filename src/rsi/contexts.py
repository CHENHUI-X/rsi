"""宿主负责开会话。主管只转发领取指令，成员按自己的会话领取当前节点所需的材料。"""

from uuid import UUID

from . import governance as gov

WORK = {"design", "optimize", "lab"}
TASKS = {
    "plancheck": "核对目标、基线、评测条件、权限和预算。",
    "check": "核对样本范围、成功对照与失败表现，排除误判。",
    "research": "独立提出根因假设、证据、预测和反证条件。",
    "peer": "对每份提案查找反例并逐项投票。",
    "review": "核对实验能否区分不同解释，检查改动范围、风险与对照条件。",
    "audit": "根据实验记录分别判断归因和效果。",
    "verify": "用独立材料复验。仅提交脱敏回执，不引用验收原题，缺少独立数据时停止。",
    "design": "与原提案人设计对照实验。提交指定提案和负责人，不直接修改项目。",
    "optimize": "在批准范围内提出改动，在副本中测量，不直接修改项目。",
    "lab": "核对已有测量、剩余预算和失败原因，按原方案继续实验。",
}


def participant(state):
    uid = gov.session()
    return bool(
        uid
        and any(
            uid in book.get("owners", ()) for book in [*state.get("previous", []), state.get("study", {})]
        )
    )


def optimizer(s):
    binding = s.get("optimizer")
    return bool(binding and gov.session() == binding["session"])


def dispatch(s):
    """主会话的调度指令。只续接同一提案的负责人，复议必须另开会话。"""
    node = gov.current(s)
    if node in WORK:
        owner = s.get("optimizer")
        if owner:
            job = dict(
                action="resume",
                session=str(UUID(owner["session"])),
                owner=owner["owner"],
                proposal=owner["proposal"],
            )
            if node == "design":
                author = s["groups"]["research"]["members"][owner["proposal"]]
                job["consult"] = str(UUID(author))
            return job
        return dict(action="spawn", fork_turns="none", minimum=1, register="assign")
    if node not in gov.GROUPS:
        return None
    group = s["groups"].get(node)
    if not group or (group.get("result") == "evidence" and not group.get("supplement")):
        return dict(action="spawn", fork_turns="none", minimum=3, register="group")
    if group.get("result"):
        return None
    return dict(
        action="collect",
        pending={
            name: str(UUID(uid)) for name, uid in group["members"].items() if name not in group["papers"]
        },
    )


def assign(state, body, now):
    s = state["study"]
    node = gov.current(s)
    gov.check(node in WORK, "只能在设计或实施阶段指派优化研究员")
    owner, proposal = (gov.required(body.get(k), k, 40) for k in ("owner", "proposal"))
    gov.check(proposal in s["groups"]["peer"]["eligible"], "必须选择互评通过的提案")
    uid = UUID(gov.required(body.get("session"), "会话 UUID", 40)).hex
    gov.check(uid not in gov.reserved(state), "优化研究员须独立于主管和其他席位")
    old = s.get("optimizer")
    fixed = old or s.get("design")
    if fixed:
        gov.check(owner == fixed["owner"] and proposal == fixed["proposal"], "换人不能更换提案或负责人代号")
    if old:
        reason = gov.required(body.get("replacement"), "原会话无法接续的原因", 500)
        s.setdefault("replacements", []).append(dict(session=old["session"], reason=reason, time=now))
        old["session"] = uid
    else:
        s["optimizer"] = dict(
            session=uid, owner=owner, proposal=proposal, first=len(state.get("experiments", [])), revisions=[]
        )
    s["owners"].append(uid)
    gov.emit(
        state, now, node, "running", ("原会话不可用，交接给 " if old else "已指派 ") + owner, actor=owner
    )


def select(source, *keys):
    return {k: source[k] for k in keys if k in source}


def trials(exp):
    return [
        select(row, "id", "parent", "hypothesis", "score", "result", "reason", "feedback", "digest")
        for row in exp["trials"]
    ]


def work_record(exp):
    # 重建同一分支的改动，供原会话中断后的接手人复现。评审员不接收这份历史。
    return dict(trials=trials(exp), **select(exp, "best", "next", "status", "edits"))


def brief(state):
    s = state.get("study")
    gov.check(s and not state["run"].get("finished"), "没有进行中的研究计划")
    node = gov.current(s)
    group = s["groups"].get(node)
    work = node in WORK and optimizer(s)
    uid = gov.session()
    gov.check(
        work or (group and not group.get("result") and uid in group["members"].values()),
        "本会话没有当前节点的分工",
    )
    gov.validate_evidence(state)
    exp = s["plan"].get("experiment", {})
    plan = select(s["info"], "baseline", "metric", "topic", "target", "criteria")
    plan.update(select(exp, "direction"))
    outputs = {
        s["steps"][i]: state["run"]["events"][index].get("output") for i, index in enumerate(s["done"])
    }
    data = dict(title=state["run"]["title"], node=node, instruction=TASKS[node], plan=plan)
    if group:
        name = next(k for k, v in group["members"].items() if v == uid)
        gov.check(name not in group["papers"], "本轮已提交，等待汇总")
        data.update(member=name, round=group["round"], required=gov.snapshot(state)["required"])
        if group.get("supplement"):
            data["supplement"] = group["supplement"]
        if node == "peer":
            data["format"] = "votes 为提案人代号到选项的映射，覆盖全部提案。"
        if node == "verify":
            data["format"] = "file 填项目内本人新建的非空脱敏回执的相对路径。不得包含原题、答案或凭据。"
        if node != "research":
            data["options"] = ["pass", "return", "evidence"]
    proposals = s["groups"].get("research", {}).get("papers", {})
    if "scope" in outputs:
        data["question"] = outputs["scope"]["question"]
    # 验收提前返回，不携带开发记录、提案依据、评委意见或实验分数。
    if node == "verify":
        if s["plan"]["kind"] == "analysis":
            data["claims"] = [proposals[p]["hypothesis"] for p in s["groups"]["peer"]["eligible"]]
        else:
            data["candidate"] = s["locked"]
        if group.get("source"):
            data["source"] = group["source"]
        if s["history"] and s["history"][-1]["to"] == node:
            data["coverage"] = s["history"][-1]["reason"]
        return data
    if node == "plancheck" or work:
        plan.update(select(s["info"], "stop", "budget"))
    if node in {"plancheck", "review", "audit"} or work:
        plan.update(select(exp, "context", "scope", "verify", "guard", "timeout", "combine"))
    if node == "plancheck":
        data["evidence"] = select(s["evidence"], "architect")
    else:
        data["observations"] = select(outputs, "wb", "find")
        data["evidence"] = select(s["evidence"], "wb", "find")
    if node == "peer":
        data["proposals"] = proposals
    if node in {"review", "audit"} or work:
        selected = s["optimizer"] if work else s["design"]
        data["proposal"] = proposals[selected["proposal"]]
        if s["design"]:
            data["design"] = select(s["design"], "change", "control", "risk")
    if node == "audit":
        data.update(measurement=gov.measurement(state), trials=trials(state["experiment"]))
    if work:
        binding = s["optimizer"]
        data.update(select(binding, "owner", "revisions"))
        data["author"] = binding["proposal"]
        data["remaining"] = s["info"]["budget"] - s["spent"]
        data["history"] = [work_record(item) for item in state.get("experiments", [])[binding["first"] :]]
        if "experiment" in state:
            data["active"] = work_record(state["experiment"])
        if node == "design":
            data["required"] = list(gov.FIELDS[node])
            data["format"] = "proposal 填 author 代号，owner 保持原值。"
    if s["history"] and s["history"][-1]["to"] == node and (work or node == "research"):
        data["advice"] = s["history"][-1]["reason"]
    return data
