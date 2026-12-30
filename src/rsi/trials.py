"""配对重放。同一批数据、同一版本的基线在候选间复用。"""

from collections import Counter
from dataclasses import dataclass, replace
from secrets import randbits
from statistics import median
from time import monotonic

from .spec import LOW, Stop, digest


def tasks(cases):
    """缺乏精确任务号的工作台以会话保守去重，优先保留低分轮次。"""
    groups = {}
    for case in cases:
        if case.group not in groups or (case.low and not groups[case.group].low):
            groups[case.group] = case
    return sorted(groups.values(), key=lambda c: c.key)


def problem_counts(cases):
    totals = Counter(c.category for c in cases)
    lows = Counter(c.category for c in cases if c.low)
    return [
        {"category": k, "low": lows[k], "control": n - lows[k]}
        for k, n in sorted(totals.items(), key=lambda x: (-lows[x[0]], x[0]))
        if lows[k]
    ]


def split_unseen(cases, rules):
    """按任务预留独立验收题。先分组再选场景，不把同一会话的其他轮次给研究员。"""
    grouped = tasks(cases)
    occurrences = Counter(c.identifiers()[1] for c in cases)
    reserved = []
    for group in problem_counts(grouped):
        if group["low"] <= rules.min_low or group["control"] <= rules.min_control:
            continue
        unique = [
            c for c in grouped if c.category == group["category"] and occurrences[c.identifiers()[1]] == 1
        ]
        low = [c for c in unique if c.low][: group["low"] - rules.min_low]
        good = [c for c in unique if not c.low][: group["control"] - rules.min_control]
        if not low or not good or len(low) + len(good) < rules.min_holdout:
            continue
        n = max(rules.min_holdout - len(good), min(len(low), rules.min_holdout // 2))
        reserved += [replace(c, batch=1) for c in low[:n] + good[: rules.min_holdout - n]]
    hidden = {c.group for c in reserved}
    return [c for c in grouped if c.group not in hidden], reserved


def choose(cases, category, rules):
    low = [c for c in cases if c.low and c.category == category]
    controls = sorted((c for c in cases if not c.low), key=lambda c: c.category != category)
    low, controls = low[: rules.max_per_group], controls[: rules.max_per_group]
    chosen = low + controls
    # 给研究员的有限示例与实验全集分开；至少覆盖一条成功对照。
    n = max(rules.min_low, rules.max_examples - min(len(controls), rules.max_examples // 2))
    few = low[:n]
    few += controls[: max(1, rules.max_examples - len(few))]
    return chosen, [c.evidence() for c in few]


@dataclass(frozen=True)
class Observation:
    passed: bool
    fault: str
    ms: float
    answer: str = ""
    grades: tuple = ()


def outcome(team, data, c, patch):
    """只将本次请求可见的输入交给回复程序，参考答案留给独立评分。"""
    start = monotonic()
    context = {"input": c.dialogue(), "system": data.prompt, "tools": data.tools, "append": patch}
    try:
        answer = team.call("respond", "respond", context)["answer"]
    except Stop as e:
        if e.state != "worker_timeout":
            raise
        return Observation(False, "timeout", (monotonic() - start) * 1000)
    ms = (monotonic() - start) * 1000
    if not answer:
        return Observation(False, "empty", ms)
    grades = ()
    if team.config.get("grading", "exact") == "judge":
        # 验收逐题由三个隔离席位分别评分，均看不到原分、期望票和版本身份。
        group = "verify" if c.batch else "grade"
        checks = ("先核对用户诉求是否得到解决", "先核对回答与事实依据", "先检查遗漏的条件和反例")
        grades = tuple(
            team.call(
                "verify" if c.batch else "grade",
                f"{group}.{i}",
                {
                    "review_focus": focus + "，再按同一份完整评分标准独立判分。",
                    "input": c.dialogue(),
                    "answer": answer,
                    "reference": c.reference,
                    "system": data.prompt,
                    "tools": data.tools,
                    "rubric": team.rubric,
                },
                "grade",
            )["score"]
            for i, focus in enumerate(checks, 1)
        )
        passed = sum(score not in LOW for score in grades) > len(grades) / 2
    else:
        passed = answer.strip() == c.reference.strip()
    return Observation(passed, "", ms, "" if c.batch else answer, grades)


def admissible(cases, team, data):
    if not cases:
        raise Stop("needs_data", "没有可重放的独立任务")
    if team.config.get("grading", "exact") == "judge":
        if not team.rubric:
            raise Stop("needs_rubric", "未指定本轮固定评分标准，不能比较候选")
    elif any(not c.reference.strip() for c in cases):
        raise Stop(
            "needs_reference",
            "精确比对需要每题的参考答案",
            "开放式回复请在 CONFIG 中设置 grading=judge 和固定 rubric 文件",
        )
    if data.source == "query":
        for c in cases:
            msgs = c.inputs.get("messages")
            if not isinstance(msgs, list) or not msgs:
                raise Stop("needs_context", "缺少回复当时的上下文，需先补齐原始记录")
            systems = [m.get("content") for m in msgs if isinstance(m, dict) and m.get("role") == "system"]
            if systems != [data.prompt]:
                raise Stop(
                    "baseline_changed",
                    "回放样本的系统提示词与项目基线不一致",
                    "指定与该批请求一致的 PROMPT 文件，或按版本分别研究",
                )


def replay(team, data, cases, patch="", progress=None):
    admissible(cases, team, data)
    results = {}
    for c in cases:
        if progress:
            progress("lab", "回放候选" if patch else "回放基线", current=len(results), total=len(cases))
        results[c.key] = outcome(team, data, c, patch)
    return results


def blind_replay(team, data, cases, patch, progress=None):
    admissible(cases, team, data)
    before, after = {}, {}
    for c in cases:
        if progress:
            progress("verify", "独立盲评", current=len(before), total=len(cases))
        pair = [(before, ""), (after, patch)]
        if randbits(1):
            pair.reverse()
        for bucket, addition in pair:
            bucket[c.key] = outcome(team, data, c, addition)
    return before, after


def measures(cases, before, after):
    if not cases or set(before) != set(after) or set(before) != {c.key for c in cases}:
        raise Stop("invalid_pairs", "配对任务不完整，不能计算净改善")
    total = len(cases)
    fixes, losses, critical, maintained = [], [], 0, 0
    for case in cases:
        a, b = before[case.key].passed, after[case.key].passed
        if not a and b:
            fixes.append(case.key)
        if a and not b:
            losses.append(case.key)
        new, old = after[case.key].grades, before[case.key].grades
        new_risk = new.count(0) > len(new) / 2 and old.count(0) <= len(old) / 2
        critical += (a and not b and case.critical) or new_risk
        if a and b:
            maintained += 1
    return {
        "n": total,
        "baseline": maintained + len(losses),
        "candidate": maintained + len(fixes),
        "fixed": len(fixes),
        "regressed": len(losses),
        "critical": critical,
        "gain_pp": (len(fixes) - len(losses)) * 100 / total,
        "grading_splits": sum(len(set(v not in LOW for v in o.grades)) > 1 for o in after.values()),
        "baseline_faults": dict(Counter(x.fault for x in before.values() if x.fault)),
        "candidate_faults": dict(Counter(x.fault for x in after.values() if x.fault)),
        "baseline_ms": round(median(x.ms for x in before.values()), 2),
        "candidate_ms": round(median(x.ms for x in after.values()), 2),
    }


def qualifies(stats, rules):
    return (
        stats["baseline"] > 0
        and not stats["critical"]
        and stats["regressed"] <= rules.max_regressions
        and stats["gain_pp"] >= rules.min_gain_pp
        and not stats["baseline_faults"]
        and not stats["candidate_faults"]
    )


def compare(cases, before, after, rules, sealed=False):
    result = measures(cases, before, after)
    result["meets"] = qualifies(result, rules)
    if not sealed:
        result["fixed_ids"] = [c.key for c in cases if not before[c.key].passed and after[c.key].passed]
        result["lost_ids"] = [c.key for c in cases if before[c.key].passed and not after[c.key].passed]
        result["by_set"] = {}
        for label, low in (("开发", True), ("回归", False)):
            subset = [c for c in cases if c.low == low]
            if subset:
                result["by_set"][label] = measures(
                    subset, {c.key: before[c.key] for c in subset}, {c.key: after[c.key] for c in subset}
                )
    return result


def lock(plan, candidate):
    return digest({"plan": plan, "candidate": {k: v for k, v in candidate.items() if k != "id"}})
