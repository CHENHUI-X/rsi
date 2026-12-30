"""人工审批、退回和跨课题验证。没有生产写入或训练入口。"""

from dataclasses import replace
from pathlib import Path

from .agents import Team
from .engine import execute
from .records import Run, now, save
from .report import ROUTES
from .spec import Stop, business_day, digest, required


def resume(previous, day="", source="", on_start=None, **paths):
    with previous.guard():
        state = previous.info["state"]
        if state in ("approved_offline", "awaiting_human", "paused"):
            raise ValueError("不能通过重试跳过人工决策或独立验收")
        if previous.info.get("next"):
            raise ValueError(f"已有后续运行 {previous.info['next']}，请从后续记录继续")
        overrides = {k: str(Path(v).expanduser().resolve()) for k, v in paths.items() if v}
        locked = next((r for r in previous.ancestors() if r.info.get("locked")), None)
        if locked and set(overrides) - {"holdout"}:
            raise ValueError("锁版后只能补充独立验收集，变更其他输入请另立任务")
        if previous.request.source == "demo" and overrides:
            raise ValueError("演示不允许使用真实输入")
        old = previous.request
        if day and old.day and old.day != day:
            raise ValueError("恢复时不能改变业务日期，请另起任务")
        if source and (
            locked or source not in ("jsonl", "query") or old.source != "auto" or previous.info.get("source")
        ):
            raise ValueError("已确定的数据来源不能切换，请另起任务")
        request = replace(
            old, day=business_day(old.task, day) if day else old.day, source=source or old.source, **overrides
        )

        def follow(child):
            previous.info["next"] = child.info["id"]
            previous.persist()
            if on_start:
                on_start(child)

        new_run = execute(request, previous.root, previous, follow)
        previous.finish(state, previous.info["message"], previous.info["hint"])
        return new_run


def _extract(run):
    info = run.info
    strategy = {
        "proposal": "暂无研究建议。",
        "test": "尚未安排验证。",
        "status": "待新课题验证，未改变任何研究策略。",
    }
    team = Team(run.request.config, run.request.source == "demo")
    team.on_call = run.calling
    if team.identity() != info["runtime"]:
        raise Stop("baseline_changed", "审批后离线程序已经变化，保留意见，暂不提炼策略")
    team.calls = len(info["calls"])
    try:
        if team.calls < team.rules.max_calls:
            advice = team.call(
                "extract",
                "strategy.1",
                {
                    "task": run.request.task,
                    "decision": info["feedback"],
                    "trials": [
                        {
                            "branch": t["branch"],
                            "support": len(t["proposal"]["ids"]),
                            "fixed": t["stats"]["fixed"],
                            "regressed": t["stats"]["regressed"],
                        }
                        for t in info["trials"]
                        if t["branch"] in ("A", "B", "C")
                    ],
                    "scope": "仅研究在固定一次验证预算下，先试支持任务数较多的提案是否有益",
                },
            )
            strategy.update(advice)
            if advice["order"] == "skip":
                strategy["status"] = "本次不提议调整实验顺序。"
        else:
            strategy["status"] = "预算耗尽，尚未提炼。"
    finally:
        info["calls"].extend(team.ledger)
    info["strategy"] = strategy
    run.mark("extract", strategy["status"])


def decide(run, action, comment, route="", holdout="", on_start=None, *, advice="", coverage=""):
    if action not in ("approve", "return", "pause"):
        raise ValueError("ACTION 应为 approve、return 或 pause")
    if (action == "return" and route not in ROUTES) or (action != "return" and route):
        raise ValueError("退回必须指定 ROUTE=cause、change 或 coverage，其他决定不填 ROUTE")
    if holdout and action != "return":
        raise ValueError("只有退回时可指定新的独立验收集")
    required(comment, "COMMENT")
    if advice:
        advice = required(advice, "ADVICE", 1000)
    if route == "coverage":
        coverage = required(coverage, "COVERAGE", 80)
    elif coverage:
        raise ValueError("只有覆盖不足退回时可指定 COVERAGE")
    with run.guard():
        info = run.info
        if info["state"] not in ("awaiting_human", "paused"):
            raise ValueError("当前状态不可审批，不能重复使用旧批准")
        version = run.check_lock()
        if not info["acceptance"].get("version"):
            raise ValueError("旧记录未绑定验收版本，请重新立项")
        if (
            not info["acceptance"]["meets"]
            or info["acceptance"].get("version") != version["id"]
            or info["acceptance"]["vote"] != "pass"
            or not version["qualified"]
        ):
            raise ValueError("候选未满足送审条件")
        feedback = {
            "time": now(),
            "task": run.request.task,
            "run": info["id"],
            "version": version["id"],
            "owner": version["owner"],
            "action": action,
            "route": route,
            "advice": advice,
            "coverage": coverage,
        }
        history = info.setdefault("history", [])
        save(run.folder / f"decision_{len(history) + 1}.json", {**feedback, "comment": comment}, exclusive=True)
        history.append(feedback)
        info["feedback"] = feedback
        run.mark("human", {"approve": "批准离线交付", "pause": "暂缓决定", "return": "退回"}[action])
        run.mark("memory", "审批原话、处理去向与版本绑定。")
        if action == "pause":
            run.finish("paused", "已暂缓，保留原版本等待复审", "恢复审批仍须提供人工决定")
            return run
        if action == "approve":
            save(
                run.folder / "handoff.json",
                {
                    "scope": "offline_only",
                    "published": False,
                    "version": version["id"],
                    "baseline": info["plan"]["prompt_sha"],
                    "append": version["append"],
                    "decision": feedback,
                    "rollback": "撤销本次追加规则",
                },
                exclusive=True,
            )
            run.mark("release", "已生成离线交付包，未修改业务项目或线上配置。")
            status, message = "approved_offline", "已批准离线交付，未发布到线上"
        else:
            status, message = "returned", "已退回，" + ROUTES[route]
        run.mark("mem", "关联本次决定与实验结果，线上效果未知。")
        run.finish(status, message)
        try:
            _extract(run)
        except (Stop, OSError, ValueError) as exc:
            run.mark("extract", f"已保留原决定，策略提炼暂停。{exc}", "waiting")
        run.finish(status, message)
    return resume(run, holdout=holdout, on_start=on_start) if action == "return" else run


def study_tasks(run):
    return set.union(*run.used_tasks())


def validate_strategy(run, ids):
    """在后续独立课题上离线回看两种选题顺序。只比较实测过的单项，不推算未测效果。"""
    with run.guard():
        info = run.info
        if (
            not info.get("strategy")
            or info["strategy"].get("order") != "support"
            or info["strategy"].get("result")
            or not any(c["node"] == "extract" and c["status"] == "ok" for c in info["calls"])
        ):
            raise ValueError("需要一条已提炼、尚未验证的策略")
        if len(set(ids)) < 2 or len(ids) != len(set(ids)):
            raise ValueError("至少提供两个互不重复的新课题")
        seen = {info["plan"]["inputs_sha"]}
        used = study_tasks(run)
        rows = []
        for name in ids:
            other = Run.load(name, run.root)
            item = other.info
            plan = item.get("plan", {})
            if (
                item["created"] <= info["feedback"]["time"]
                or item.get("source") != info["source"]
                or item.get("runtime") != info["runtime"]
                or item.get("parent")
                or any(
                    plan.get(key) != info["plan"][key]
                    for key in ("project_sha", "prompt_sha", "tools_sha", "rubric_sha")
                )
                or item.get("scope") != info["scope"]
                or plan.get("policy")
                or plan.get("inputs_sha") in seen
                or not item.get("acceptance")
            ):
                raise ValueError("验证必须用提议之后同一研究配置下的新课题，不能复用原批、重试或未验收的记录")
            locked = other.check_lock()
            cohort = study_tasks(other)
            if cohort & used:
                raise ValueError("研究或验收任务重叠，不能用于验证跨课题收益")
            used.update(cohort)
            seen.add(plan["inputs_sha"])
            trials = [t for t in item["trials"] if t["branch"] in ("A", "B", "C")]
            if len(trials) < 2 or len({t["stats"]["n"] for t in trials}) != 1:
                raise ValueError("每个课题需有至少两个同批任务上的单项实测结果")
            a, b = trials[0], max(trials, key=lambda t: len(t["proposal"]["ids"]))
            if (item["acceptance"].get("version") != locked["id"]
                    or {k: v for k, v in locked.items() if k != "id"} != b):
                raise ValueError("须独立验收按支持数选中的单项版本，不能借用其他版本的验收结果")

            def metric(t):
                m = t["stats"]
                return {
                    "net": m["fixed"] - m["regressed"],
                    "lost": m["regressed"],
                    "critical": m["critical"],
                    "gain_pp": m["gain_pp"],
                }

            rows.append(
                {
                    "run": name,
                    "version": locked["id"],
                    "first": metric(a),
                    "supported": metric(b),
                    "qualified": b["qualified"]
                    and item["acceptance"]["meets"]
                    and item["acceptance"]["vote"] == "pass",
                }
            )
        material = {
            "batches": len(rows),
            "same_budget": True,
            "results": rows,
            "improved": all(
                r["supported"]["gain_pp"] > r["first"]["gain_pp"]
                and r["supported"]["lost"] <= r["first"]["lost"]
                and not r["supported"]["critical"]
                and r["qualified"]
                for r in rows
            ),
        }
        team = Team(run.request.config, run.request.source == "demo")
        team.on_call = run.calling
        if team.identity() != info["runtime"]:
            raise ValueError("评估配置已发生变化")
        team.calls = len(info["calls"])
        if team.rules.max_calls - team.calls < 3:
            raise Stop("budget_exhausted", "剩余预算不足以进行三席策略评估")
        vote = team.panel("validate", material)
        info["calls"].extend(team.ledger)
        info["reviews"].extend(team.votes)
        run.mark("validate", f"评2 复核了 {len(rows)} 批新任务，仅比较相同单项实验预算下的净改善。")
        use = material["improved"] and vote == "pass"
        info["strategy"].update(
            result=material,
            status="通过，仅适用于同来源、同配置的提案排序。" if use else "未通过，沿用旧顺序。",
        )
        if use:
            policy = {
                "order": "support",
                "project": info["plan"]["project_sha"],
                "category": info["scope"],
                "rubric": info["plan"]["rubric_sha"],
                "runtime": digest(info["runtime"]),
                "evidence": ids,
                "verified_versions": [row["version"] for row in rows],
            }
            info["policy_sha"] = digest(policy)
            save(run.folder / "policy.json", policy, exclusive=True)
        run.mark("policy", info["strategy"]["status"])
        run.finish(info["state"], info["message"], info["hint"])
    return run
