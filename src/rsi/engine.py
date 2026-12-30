"""按审阅稿 00–04 执行一批任务。模型提出判断，状态转移和硬条件由引擎约束。"""

import sqlite3
from dataclasses import asdict
from itertools import combinations
from pathlib import Path

from .agents import Team
from .contexts import select
from .records import Run, save
from .sources import load
from .spec import RUNS, Stop, digest, read_json
from .trials import (
    admissible,
    blind_replay,
    choose,
    compare,
    lock,
    problem_counts,
    replay,
    split_unseen,
    tasks,
)

ANGLES = ("用户目标与历史对话", "工具或检索结果与回复依据", "业务规则、提示词和评分反例")


def reviewed(team, node, material):
    verdict = team.panel(node, material)
    if verdict != "pass":
        raise Stop(
            "needs_evidence" if verdict == "evidence" else "returned",
            f"{node} 未通过，保留逐票理由，补充证据后重审",
        )


def eligible_ids(proposal, examples):
    actual = {c["id"] for c in examples if c["score"] in (0, 1)}
    if set(proposal["ids"]) - actual:
        raise Stop("invalid_evidence", "研究结论引用了未提供或不属于低分的任务")


class Study:
    def __init__(self, run, parent):
        self.run = run
        self.info = run.info
        # 如果一次补测在读入文件时失败，再恢复时仍须沿用最近一次锁定的候选。
        self.parent = parent = (
            next((r for r in parent.ancestors() if r.info.get("locked")), None) if parent else None
        )
        self.request = run.request
        self.team = Team(self.request.config, self.request.source == "demo")
        self.team.on_call = run.calling
        self.rules = self.team.rules
        self.info.update(runtime=self.team.identity(), reviews=self.team.votes, calls=self.team.ledger)
        self.feedback = dict(parent.info.get("feedback", {})) if parent else {}
        self.feedback.pop("comment", None)  # 旧记录里的人工原话未经授权共享
        self.coverage = self.feedback.get("coverage") or (parent.info.get("coverage") if parent else "") or ""
        if self.coverage:
            self.info["coverage"] = self.coverage
            self.info["coverage_advice"] = (
                self.feedback.get("advice", "") if self.feedback.get("coverage")
                else parent.info.get("coverage_advice", "")
            )
        self.route = self.feedback.get("route", "")
        if self.feedback:
            self.info["previous_feedback"] = self.feedback
        if parent and parent.info.get("state") == "verification_failed":
            self.route = "reroute"
            self.feedback = {
                "advice": "独立验收未通过。请核对开发实验与验收汇总。",
                "summary": parent.info["acceptance"],
            }
            self.info["prior_acceptance"] = parent.info["acceptance"]

    def prepare(self):
        req = self.request
        self.run.mark("goal", req.task)
        self.run.working("architect", "定位项目、业务数据和可用配置")
        self.data = data = load(req)
        self.info.update(
            source=data.source,
            inputs=data.paths,
            stats=data.stats,
            prompt_length=len(data.prompt),
            tool_count=len(data.tools),
        )
        self.cases = tasks(data.cases)
        self.sealed = data.holdout
        auto_split = (
            self.parent.info["plan"]["auto_split"]
            if self.parent
            else bool(self.team.config and not req.holdout and not data.gaps)
        )
        if auto_split:
            self.cases, reserved = split_unseen(data.cases, self.rules)
            if not req.holdout:
                self.sealed = reserved
            self.info["reserved"] = len(reserved)
        self.info["groups"] = problem_counts(self.cases)
        self.info["unique"] = len(self.cases)
        if self.team.config.get("grading") == "judge" and not self.team.rubric and data.paths.get("rubric"):
            self.team.rubric = Path(data.paths["rubric"]).read_text(encoding="utf-8")
        self.plan = plan = {
            "task": req.task,
            "day": req.day,
            "source": data.source,
            "auto_split": auto_split,
            "allowed": ["prompt_append"],
            "metric": "同批独立任务净改善百分点",
            "rules": asdict(self.rules),
            "inputs_sha": data.fingerprint(),
            "prompt_sha": digest(data.prompt),
            "tools_sha": digest(data.tools),
            "rubric_sha": digest(self.team.rubric),
            "runtime_sha": self.team.identity()["digest"],
            "policy": req.policy,
            "project_sha": digest([data.source, data.paths.get("project")]),
            "branches": [
                "数据未齐等待",
                "核对重复低分与成功对照",
                "原版与候选配对实验",
                "锁版后用未见任务验收",
                "人工审批",
            ],
        }
        self.info["plan"] = plan
        save(self.run.folder / "plan.json", plan)
        self.run.mark(
            "architect",
            f"定位 {data.source} 数据源，找到 {len(data.tools)} 个工具描述。本次仅允许生成离线提示词候选。",
        )
        if data.gaps:
            waiting = req.day and {"latency", "replies"}.issubset(data.paths)
            self.run.mark("wb", "；".join(data.gaps), "waiting")
            raise Stop(
                "waiting_data" if waiting else "needs_input",
                "；".join(data.gaps),
                "采集和评分完成后恢复，业务日期不变" if waiting else "补充缺少的日期或路径后恢复",
            )
        self.run.working("wb", "核对已评任务、样本覆盖和回放材料")
        if not self.cases:
            raise Stop("no_data", "没有已评分的可评任务，无法判断低分问题")
        possible = [
            g
            for g in self.info["groups"]
            if g["category"] != "未分类"
            and g["low"] >= self.rules.min_low
            and g["control"] >= self.rules.min_control
        ]
        if not possible:
            self.run.mark("wb", f"核对 {len(self.cases)} 个研究任务，按场景统计低分和成功对照。")
            self.run.mark("find", "本批没有同时满足重复低分与同类成功对照条件的场景。")
            if not self.info["groups"]:
                raise Stop("no_issue", "已评分任务中没有低分，结束本批")
            raise Stop("insufficient_evidence", "尚不足以把个例归为共性问题，保留统计供下次核对")
        if not data.prompt.strip():
            raise Stop("needs_input", "没有定位到回复提示词", "请指定与当前版本一致的 PROMPT 文件")
        if not self.team.config and not self.team.demo:
            self.run.mark("wb", f"已读取评分，发现 {len(possible)} 个优先核实的场景。")
            raise Stop(
                "needs_config",
                "只读预检完成，尚未配置离线研究与回放程序",
                "配置可信本地程序后用 CONFIG=配置文件 恢复。预检不会替评委投票",
            )
        if self.team.config.get("grading") == "judge" and not self.team.rubric.strip():
            raise Stop("needs_rubric", "开放式回复必须指定固定 rubric 文件")
        if self.parent and self.parent.info.get("locked"):
            self.parent.check_lock()
            previous = self.parent.info["plan"]
            if any(plan[k] != previous[k] for k in plan):
                raise Stop(
                    "baseline_changed",
                    "输入、基线、评分标准或资源配置已改变，须重新立项",
                    "请另起任务，原始审批仍绑定原版本",
                )
            return self.continue_locked()
        possible = [g.copy() for g in possible]
        for group in possible:
            group["has_holdout"] = any(
                sum(c.category == group["category"] and c.batch == batch for c in self.sealed)
                >= self.rules.min_holdout
                for batch in {c.batch for c in self.sealed}
            )
        plan.update(
            self.team.call(
                "architect",
                "architect.1",
                {
                    "plan": plan,
                    "tools": [
                        t.get("function", {}).get("name", "") for t in data.tools if isinstance(t, dict)
                    ],
                    "statistics": data.stats,
                    "groups": possible,
                },
            )
        )
        allowed = set(plan["categories"])
        if not allowed or allowed - {g["category"] for g in possible}:
            raise Stop("needs_scope", "计划没有匹配可核实的场景，请检查研究目标和分类")
        possible = [g for g in possible if g["category"] in allowed]
        save(self.run.folder / "plan.json", plan)
        self.run.mark("architect", plan["direction"] + " · " + plan["measure"])
        reviewed(
            self.team,
            "plancheck",
            {**plan, "groups": possible, "grading": self.info["runtime"]["grading"]},
        )
        self.run.mark("plancheck", "审0 核对目标、可用材料、实验预算和改动范围。")
        self.run.mark("engine", "启用本批计划，研究员只使用开发与回归任务。")
        self.run.mark(
            "wb", f"共 {len(data.cases)} 条已评分请求，归并和划分后有 {len(self.cases)} 个研究任务。"
        )
        while possible:
            priority = self.team.call("scope", "supervisor", {"plan": plan, "options": possible})
            group = next((g for g in possible if g["category"] == priority["category"]), None)
            if group is None:
                raise Stop("invalid_reply", "主管选择了未通过计划审查的场景")
            possible.remove(group)
            self.select(group["category"])
            finding = self.team.call("find", "find.1", {**self.brief(), "examples": self.examples})
            eligible_ids(finding, self.examples)
            self.run.mark("find", f"{self.category}，找到 {len(finding['ids'])} 条相关低分证据。")
            if len(finding["ids"]) < self.rules.min_low:
                continue
            self.info["finding"] = finding
            vote = self.team.panel(
                "check",
                {
                    **self.brief(),
                    **finding,
                    "controls": group["control"],
                    "examples": self.examples,
                    "rubric": self.team.rubric,
                },
                self.category,
            )
            self.run.mark("check", f"审1 核实「{self.category}」，表决 {vote}。")
            if vote == "pass":
                break
        else:
            raise Stop("needs_evidence", "未确认可复现的共性问题，需补充证据")
        self.info["scope"] = self.category
        self.info["priority"] = priority["reason"]
        if req.policy:
            self.apply_policy()
        self.run.mark("scope", f"主管立项「{self.category}」，最多测试 {self.rules.max_trials} 个候选。")
        return self.experiment(self.research())

    def apply_policy(self):
        prior = Run.load(self.request.policy, self.run.root)
        file = prior.folder / "policy.json"
        if not file.exists():
            raise Stop("invalid_policy", "所选研究方法尚未通过跨课题验证")
        policy = read_json(file)
        if (
            not prior.info.get("strategy", {}).get("result", {}).get("improved")
            or prior.info.get("policy_sha") != digest(policy)
            or policy.get("project") != self.plan["project_sha"]
            or policy.get("category") != self.category
            or policy.get("rubric") != self.plan["rubric_sha"]
            or policy.get("runtime") != digest(self.info["runtime"])
            or policy.get("order") != "support"
            or not policy.get("verified_versions")
        ):
            raise Stop("invalid_policy", "已验证策略不适用于当前项目、场景或资源配置")
        self.run.mark("policy", "复用同场景已验证的提案排序，只调整尝试次序。")

    def select(self, category):
        self.category = category
        self.sample, self.examples = choose(self.cases, category, self.rules)
        self.run.record_development(self.sample)
        admissible(self.sample, self.team, self.data)
        # 逐题追踪只关联研究组可见的散列编号。业务原文和独立验收题不落盘。
        self.info["samples"] = [
            {"id": c.key, "category": c.category, "score": c.score, "critical": c.critical}
            for c in self.sample
        ]

    def trace(self, branch, before, after):
        rows = {}
        for c in self.sample:
            a, b = before[c.key], after[c.key]
            row = {"before": a.passed, "after": b.passed, "fault": b.fault}
            if self.request.source == "demo":
                row.update(example=c.inputs, original=a.answer, candidate=b.answer)
            rows[c.key] = row
        self.info.setdefault("comparisons", {})[branch] = rows

    def brief(self):
        """只传递已审查的任务目标、验法和边界，不附带别的角色的判断或投票。"""
        return {
            "task": self.request.task,
            "category": self.category,
            "direction": self.plan["direction"],
            "measure": self.plan["measure"],
            "allowed": self.plan["allowed"],
        }

    def continue_locked(self):
        prior = self.parent.info
        old = prior["locked"]
        if not old.get("stats", {}).get("issue"):
            raise Stop("invalid_lock", "旧候选缺少原问题的对照记录，请重新立项")
        self.select(prior["scope"])
        for field in ("scope", "finding", "plan", "proposals"):
            self.info[field] = prior[field]
        self.plan = prior["plan"]
        save(self.run.folder / "plan.json", self.plan)
        self.run.mark("wb", "已核对原任务的输入、基线与评分标准，沿用已审查的研究计划。")
        if self.route == "reroute":
            decision = self.team.call(
                "reroute",
                "supervisor",
                {
                    "task": self.request.task,
                    "summary": self.feedback["summary"],
                    "development": prior["locked"]["stats"],
                    "rules": self.plan["rules"],
                },
            )
            self.route = decision["route"]
            if self.route not in ("cause", "change", "coverage", "pause"):
                raise Stop("invalid_reply", "主管给出了不支持的验收退回方式")
            self.feedback["advice"] = decision["reason"]
            self.run.mark("decide", f"主管复核验收失败原因，{decision['reason']}")
            if self.route == "pause":
                raise Stop("needs_evidence", "验收证据不足，主管暂缓处理")
            if self.route == "coverage" and prior["acceptance"]["critical"]:
                self.route = "change"
                self.feedback["advice"] = "验收出现严重退化，必须先修订原方案。"
                self.run.mark("decide", self.feedback["advice"], "returned")
        self.info["continuation"] = {
            "route": self.route or "coverage",
            "from": prior["id"],
            "branch": old["branch"],
            "owner": old["owner"],
        }
        if self.route == "cause":
            self.run.mark("scope", "原归因存疑，交独立研究员重新提案。")
            return self.experiment(self.research())
        if self.route == "change":
            self.run.mark("scope", f"根据退回意见修订，交回原负责人 {old['owner']}。")
            return self.experiment([old["proposal"]], previous=old)
        self.info["trials"] = prior["trials"]
        self.info["comparisons"] = prior.get("comparisons", {})
        self.run.store_lock(old)
        self.run.mark("decide", "沿用原锁定版本及开发实验，独立验收组换新题补测。")
        return self.validate(old)

    def research(self):
        self.run.branch = ""
        proposals = []
        # 一轮独立提案全部封存后才开始互评。每份提案的三位互评员来自独立席位。
        for index, angle in enumerate(ANGLES, 1):
            author = f"research.{index}"
            proposal = self.team.call(
                "research",
                author,
                {
                    **self.brief(),
                    "angle": angle,
                    "finding": self.info["finding"],
                    "examples": self.examples,
                    "system": self.data.prompt,
                    "tools": self.data.tools,
                    "feedback": select(self.feedback, "advice"),
                },
            )
            eligible_ids(proposal, self.examples)
            proposals.append(
                {**proposal, "author": author, "branch": chr(64 + index), "owner": f"optimizer.{index}"}
            )
        self.info["proposals"] = proposals
        self.run.mark("research", "三名研究员分别提交假设、预测和反证条件。")
        passed = []
        seen = set()
        for item in proposals:
            if not item["ids"]:
                item["peer"] = "no_evidence"
                continue
            alternatives = [p["hypothesis"] for p in proposals if p["author"] != item["author"]]
            self.run.branch = item["branch"]
            decision = self.team.panel(
                "peer",
                {
                    **self.brief(),
                    **item,
                    "examples": self.examples,
                    "alternatives": alternatives,
                    "system": self.data.prompt,
                    "tools": self.data.tools,
                },
                item["branch"],
                (item["author"], item["owner"]),
            )
            item["peer"] = decision
            item["comments"] = [v["reason"] for v in self.team.votes[-1]["ballots"]]
            if decision == "pass" and item["change"] not in seen:
                seen.add(item["change"])
                passed.append(item)
        self.run.branch = ""
        self.run.mark("peer", f"互评后保留 {len(passed)} 个有证据且改动不同的提案。")
        if not passed:
            raise Stop("needs_evidence", "没有提案满足独立互评和证据条件")
        if self.request.policy:
            passed.sort(key=lambda p: len(p["ids"]), reverse=True)
        return passed

    def design(self, item, previous):
        self.run.branch = item["branch"]
        material = {
            **self.brief(),
            "proposal": item,
            "examples": self.examples,
            "system": self.data.prompt,
            "tools": self.data.tools,
            "feedback": self.feedback,
            "previous": previous,
        }
        design = self.team.call("design", item["owner"], material)
        design.update(
            self.team.call(
                "design",
                item["author"],
                {**self.brief(), "proposal": item, "design": design, "feedback": self.feedback},
                "consult",
            )
        )
        self.info.setdefault("designs", {})[item["branch"]] = {
            "owner": item["owner"],
            "author": item["author"],
            **design,
        }
        self.run.mark("design", f"{item['owner']} 为 {item['branch']} 制定对照实验。")
        review = self.team.panel(
            "review",
            {
                **self.brief(),
                **design,
                "proposal": review_proposal(item),
                "only_change": "prompt_append",
                "examples": self.examples,
                "system": self.data.prompt,
                "tools": self.data.tools,
                "rules": asdict(self.rules),
            },
            item["branch"],
            (item["author"], item["owner"]),
        )
        self.run.mark("review", f"审2 复核 {item['branch']} 的对照设计，表决 {review}。")
        if review != "pass":
            return None
        patch = self.team.call("optimize", item["owner"], {**material, "design": design})["append"]
        if previous and patch == previous["append"]:
            raise Stop("unchanged", "退回后提示词没有变化，不能作为新版本送验")
        self.info["designs"][item["branch"]]["patch"] = patch
        self.run.mark("optimize", f"{item['owner']} 提交 {item['branch']}，仅在回放时追加回复规则。")
        return {
            "branch": item["branch"],
            "owner": item["owner"],
            "proposal": item,
            "design": design,
            "append": patch,
        }

    def experiment(self, proposals, previous=None):
        baseline = None
        issue = set(self.info["finding"]["ids"])
        blocked = {
            r.info["locked"]["append"] for r in self.run.ancestors()
            if r.info.get("acceptance", {}).get("critical")
        }
        pool = self.info["trials"]
        queue = list(proposals)
        reconsidered = False
        while queue and len(pool) < self.rules.max_trials:
            proposal = queue.pop(0)
            version = self.design(proposal, previous)
            if not version or any(v["append"] == version["append"] for v in pool):
                continue
            if baseline is None:
                baseline = replay(self.team, self.data, self.sample, progress=self.run.working)
                if any(v.fault for v in baseline.values()):
                    raise Stop("baseline_failed", "基线出现空回复或超时，不能以故障基线计算收益")
                reproduced = {key for key in issue if not baseline[key].passed}
                if not reproduced:
                    raise Stop("not_reproduced", "基线重放未复现原低分问题，暂停比较")
                controls = sum(
                    not c.low and c.category == self.category and baseline[c.key].passed for c in self.sample
                )
                if controls < self.rules.min_control:
                    raise Stop("baseline_failed", "原先答对的同场景任务在基线回放中未达到最少成功对照数")
            output = replay(self.team, self.data, self.sample, version["append"], self.run.working)
            stats = compare(self.sample, baseline, output, self.rules)
            stats["issue"] = {
                "n": len(issue), "reproduced": len(reproduced),
                "fixed": len(issue.intersection(stats["fixed_ids"])),
                "regressed": len(issue.intersection(stats["lost_ids"])),
            }
            self.trace(version["branch"], baseline, output)
            version["stats"] = stats
            pool.append(version)
            self.run.mark(
                "lab", f"{version['branch']} 修复 {stats['fixed']} 个，新增错误 {stats['regressed']} 个。"
            )
            changes = [
                {
                    "id": c.key,
                    "input": c.dialogue(),
                    "before": baseline[c.key].answer,
                    "after": output[c.key].answer,
                    "reference": c.reference,
                }
                for c in self.sample
                if baseline[c.key].passed != output[c.key].passed
            ]
            verdict = self.team.panel(
                "audit",
                {
                    **self.brief(),
                    "stats": stats,
                    "finding": self.info["finding"],
                    "proposal": review_proposal(proposal),
                    "changes": changes[: self.rules.max_examples],
                    "rules": asdict(self.rules),
                    "design": version["design"],
                    "patch": version["append"],
                },
                version["branch"],
            )
            version["audit"] = verdict
            target = set(proposal["ids"])
            matched = bool(set(stats["fixed_ids"]) & target)
            if "+" in proposal["branch"]:
                matched = target.issubset(stats["fixed_ids"])
            version["qualified"] = (
                stats["meets"] and matched and verdict["attribution"] == verdict["quality"] == "pass"
                and stats["issue"]["fixed"] > stats["issue"]["regressed"]
                and version["append"] not in blocked
            )
            self.run.mark("audit", f"审3 核对 {version['branch']} 的归因与收益，分别计票。")
            self.run.mark("pool", f"登记 {version['branch']} 和对应实验结果。")
            if not queue and len(pool) < self.rules.max_trials and not previous:
                combo = complementary(pool)
                if combo:
                    queue.append(combo)
                elif not any(v["qualified"] for v in pool):
                    # 原因获支持、收益仍不足时，在本轮预算内给原负责人一次修订机会。
                    partial = [
                        v
                        for v in pool
                        if v["audit"]["attribution"] == "pass"
                        and v["stats"]["issue"]["fixed"]
                        and not v["stats"]["critical"]
                    ]
                    if partial:
                        previous = max(partial, key=lambda v: v["stats"]["gain_pp"])
                        self.feedback = {"advice": "假设仍有支持，但方案未达标，请检查新增和未修复错误。"}
                        self.run.mark("decide", f"退回原负责人 {previous['owner']} 修订并复测。")
                        queue.append({**previous["proposal"], "branch": previous["branch"] + "r"})
                    elif not reconsidered and all(v["audit"]["attribution"] == "return" for v in pool):
                        # 归因被否决时只能重新查因。最多一次，且沿用本批的实验与调用限额。
                        reconsidered = True
                        self.info["prior_proposals"] = self.info["proposals"]
                        self.feedback = {
                            "advice": "原预测被实测推翻，请从证据重新提出假设。",
                        }
                        self.run.mark("decide", "归因被否决，交给三名研究员重新查因。")
                        queue += [{**p, "branch": p["branch"] + "2"} for p in self.research()]
        self.run.branch = ""
        valid = [v for v in pool if v["qualified"]]
        if not valid:
            self.run.mark("decide", "无达标版本，停止本轮，保留失败和反例。")
            raise Stop("no_candidate", "没有候选同时满足归因、收益和风险要求")
        decision = self.team.call("decide", "supervisor", {**self.brief(), "eligible": valid})
        self.info["selection"] = decision["reason"]
        if decision["branch"] == "pause":
            raise Stop("needs_evidence", "主管暂缓送验，" + decision["reason"])
        best = next((v for v in valid if v["branch"] == decision["branch"]), None)
        if not best:
            raise Stop("invalid_reply", "主管不能送验未达标或不存在的分支")
        version = {**best, "id": lock(self.plan, best)}
        self.run.store_lock(version)
        self.run.branch = best["branch"]
        self.run.mark("decide", f"锁定 {best['branch']}，{decision['reason']}。")
        return self.validate(version)

    def validate(self, version):
        self.run.branch = version["branch"]
        self.run.working("verify", "核对锁定版本，分配一批未使用的独立验收任务")
        if version["id"] != lock(self.plan, version):
            raise Stop("invalid_lock", "验收版本不匹配")
        sealed = self.run.reserve_holdout(
            self.sealed, self.category, self.rules, lambda cases: admissible(cases, self.team, self.data),
            self.coverage,
        )
        before, after = blind_replay(self.team, self.data, sealed, version["append"], self.run.working)
        stats = compare(sealed, before, after, self.rules, sealed=True)
        if self.coverage:
            requested = [c for c in sealed if c.coverage == self.coverage]
            passed = sum(after[c.key].passed for c in requested)
            stats["coverage"] = {"label": self.coverage, "n": len(requested), "passed": passed}
            stats["meets"] = stats["meets"] and passed == len(requested)
        decision = self.team.panel(
            "verify",
            {
                **self.brief(), **stats, "minimum": self.rules.min_holdout, "rules": asdict(self.rules),
                "issue": self.info["finding"]["issue"], "advice": self.info.get("coverage_advice", ""),
            },
            version["id"][:12],
        )
        self.info["acceptance"] = dict(stats, vote=decision, version=version["id"])
        self.run.mark("verify", f"评1 独立核验 {stats['n']} 个未见任务，只保留汇总。")
        if not stats["meets"] or decision != "pass":
            self.run.mark("decide", "验收未达标或表决未通过，退回主管，禁止送人工放行。")
            raise Stop(
                "verification_failed",
                "独立验收未通过，只向研究组反馈失败摘要",
                "恢复时由主管判断要重查原因、修订改法还是补测。复验须使用新题",
            )
        self.run.mark("report", "汇总原问题、改动、对照结果、风险、分歧及回退办法。")
        self.run.mark("human", "等待负责人审批，尚未生效。", "waiting")
        raise Stop(
            "awaiting_human",
            "已完成独立验收，等待人工审批",
            "核对原问题、候选差异与风险后，批准离线交付、退回或暂缓",
        )


def review_proposal(item):
    # 互评结论只给协作者，后续审查从原始提案和实验记录独立判断。
    return select(item, "hypothesis", "prediction", "falsifier", "change", "ids")


def complementary(pool):
    """只合并确实各自修复过不同错误的单项方案。组合须重新审查并实测。"""
    if any("+" in v["branch"] for v in pool):
        return None
    for a, b in combinations(pool, 2):
        left, right = set(a["stats"]["fixed_ids"]), set(b["stats"]["fixed_ids"])
        if not (left - right and right - left):
            continue
        if any(v["audit"]["attribution"] != "pass" or v["stats"]["critical"] for v in (a, b)):
            continue
        return {
            "author": a["proposal"]["author"],
            "owner": a["owner"],
            "branch": a["branch"] + "+" + b["branch"],
            "hypothesis": "两处改动修复了不同的错误",
            "prediction": "合并后保留各单项独有的修复",
            "falsifier": "单项已修复的问题重新出现",
            "change": a["append"] + "\n" + b["append"],
            "ids": sorted(left | right),
        }
    return None


def execute(request, root=RUNS, parent=None, on_start=None):
    run = Run.create(request, root, parent)
    with run.guard():
        if on_start:
            on_start(run)
        try:
            study = Study(run, parent)
            study.prepare()
        except Stop as e:
            state, message, hint = e.state, str(e), e.hint
        except (ValueError, OSError, sqlite3.Error) as e:
            state, message, hint = "invalid_input", str(e), "核对输入后恢复"
        except KeyboardInterrupt:
            state, message, hint = "interrupted", "运行已中断", "用原运行标识恢复，重新核对当前数据"
        run.branch = ""
        run.mark("mem", "留存本批运行记录。独立验收原题和回答不进入研究记忆。")
        run.finish(state, message, hint)
    return run
