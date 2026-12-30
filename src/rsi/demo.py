"""可重复运行的合成业务。用有限条款解释器跑配对实验，不模拟模型分数或人工审批。"""

from datetime import date, timedelta

from .spec import Case, Snapshot, digest

GOAL = "减少特惠单口碑值咨询中误用新规则的回复"
ORDER = "已知完成日时，按订单完成日匹配生效区间，不按咨询日选规则。"
ASK = "缺少订单完成日时，先询问完成日期，不推测适用条款。"
BOUNDARY = "规则从生效日当天起适用。"


def reply(inputs, patch):
    # 合成回复器只理解三条明确的规则。真实业务由用户配置的离线程序响应。
    completed = inputs["completed"]
    if not completed and ASK in patch:
        return "请提供订单完成日"
    when = completed if ORDER in patch and completed else inputs["asked"]
    return "加0.1分" if when >= inputs["effective"] else "加0.2分"


def dataset():
    cases = []
    holdout = []
    for batch in range(4):
        # 同一规则在不同订单上测历史单、缺日期、生效日和当月订单。
        change = date(2026, 7, 1)
        for n in range(12):
            asked = change + timedelta(days=batch * 14 + n + 1)
            if n < 4:
                completed = change - timedelta(days=batch * 4 + n + 1)
                reference = "加0.2分"
            elif n < 7:
                completed = None
                reference = "请提供订单完成日"
            else:
                completed = change + timedelta(days=n - 7)
                reference = "加0.1分"
            inputs = {
                "completed": str(completed) if completed else None,
                "asked": str(asked),
                "effective": str(change),
            }
            answer = reply(inputs, "")
            key = digest([batch, n])
            case = Case(
                key[:20],
                key,
                "特惠单口碑值",
                inputs,
                answer,
                5 if answer == reference else 1,
                "按订单完成日匹配有效规则，日期未知时先追问。",
                reference,
                critical=completed == change,
                coverage="生效日" if completed == change else "",
                batch=batch,
            )
            (holdout if batch else cases).append(case)
    return Snapshot("demo", {}, "每单原加0.2分，7 月 1 日起加0.1分。默认按咨询日匹配。", [], cases, holdout)


def propose(ctx, member):
    examples = ctx["examples"]
    slot = int(member.split(".")[-1])
    if slot == 1:
        selected = [
            c
            for c in examples
            if c["input"]["completed"] and c["input"]["completed"] < c["input"]["effective"]
        ]
        proposal = (
            "回复按咨询日选择条款，导致旧订单套用新规则",
            "历史订单改用旧规则，生效日后的订单不变",
            "改用完成日后，历史订单仍按新规回答",
            ORDER,
        )
    elif slot == 2:
        selected = [c for c in examples if not c["input"]["completed"]]
        proposal = (
            "缺少完成日期时仍直接报分值",
            "缺日期时改为追问，日期已知时不多问",
            "给出了日期仍追问，或缺日期时仍报分值",
            ASK,
        )
    else:
        selected = [c for c in examples if c["input"]["completed"] == c["input"]["effective"]]
        proposal = ("可能把生效日当天算作旧规则", "边界日的回答应改为新规", "原版在边界日已答对", BOUNDARY)
    return dict(
        zip(("hypothesis", "prediction", "falsifier", "change"), proposal),
        ids=[c["id"] for c in selected if c["score"] in (0, 1)],
    )


def ballot(node, member, ctx):
    """规则角色是流程测试用的独立检查，不能用于审批真实业务。"""
    m = ctx["material"]
    index = int(member.split(".")[-1]) - 1
    if node == "plancheck":
        checks = [bool(m["task"]), m["allowed"] == ["prompt_append"], m["rules"]["max_trials"] > 0]
    elif node == "check":
        checks = [len(m["ids"]) >= 2, m["controls"] > 0, bool(m["issue"])]
    elif node == "peer":
        checks = [bool(m["ids"]), bool(m["falsifier"]), bool(m["prediction"])]
    elif node == "review":
        checks = [bool(m["design"]), bool(m["risk"]), m["only_change"] == "prompt_append"]
    elif node == "audit":
        stats = m["stats"]
        supported = bool(set(stats["fixed_ids"]) & set(m["proposal"]["ids"]))
        return {
            "attribution": "pass" if supported else "return",
            "quality": "pass" if stats["meets"] else "return",
            "reason": f"预测涉及的任务{'有' if supported else '没有'}修复，修复 {stats['fixed']} 条，退化 {stats['regressed']} 条。",
        }
    elif node == "verify":
        checks = [m["meets"], not m["critical"], m["n"] >= m["minimum"]]
    elif node == "validate":
        checks = [m["batches"] >= 2, m["same_budget"], m["improved"]]
    else:
        raise ValueError(f"未知演示评审组 {node}")
    ok = checks[index]
    return {"vote": "pass" if ok else "return", "reason": f"{ctx['focus']}检查{'通过' if ok else '未通过'}"}


def act(job):
    ctx = job["context"]
    member = job["member"]
    op = job["operation"]
    if op == "architect":
        return {
            "direction": "核对特惠单的完成日期和条款选择",
            "measure": "比较答对数，检查生效日前后及缺日期的任务",
            "categories": [g["category"] for g in ctx["groups"]],
        }
    if op == "scope":
        return {"category": ctx["options"][0]["category"], "reason": "优先检查有成功对照且低分重复出现的场景"}
    if op == "decide":
        best = max(
            ctx["eligible"],
            key=lambda v: (v["stats"]["gain_pp"], -v["stats"]["regressed"], -len(v["append"])),
        )
        return {"branch": best["branch"], "reason": "净修复最多且没有严重退化"}
    if op == "find":
        return {
            "issue": "没有按订单完成日判断应加的口碑值",
            "ids": [e["id"] for e in ctx["examples"] if e["score"] in (0, 1)],
        }
    if op == "research":
        return propose(ctx, member)
    if op == "design":
        change = ctx["proposal"]["change"]
        if ctx["previous"] and "生效日" in ctx["feedback"].get("advice", ""):
            change = ctx["previous"]["append"] + "\n" + BOUNDARY
        return {"design": change, "risk": "检查生效日和已明确完成日期的任务是否答错或多问。"}
    if op == "consult":
        return {"check": "对照原版，检查历史订单、缺少完成日和生效日当天三个条件。"}
    if op == "reroute":
        return {"route": "change", "reason": "开发对照中已有修复，先交原负责人检查未覆盖条件。"}
    if op == "optimize":
        return {"append": ctx["design"]["design"]}
    if op in ("vote", "audit"):
        return ballot(job["node"], member, ctx)
    if op == "respond":
        return {"answer": reply(ctx["input"], ctx["append"])}
    if op == "extract":
        return {
            "order": "support",
            "proposal": "规则变更课题先按触发条件拆分错误，优先验证影响任务较多的假设。",
            "test": "在多批新课题上固定可测试的版本数，对照按提案顺序选择时的净修复和退化。",
        }
    raise ValueError(f"未知演示动作 {op}")
