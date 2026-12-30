"""不依赖脚本和外链的本地研究报告。所有业务和模型文本都按纯文本转义。"""

from html import escape

NODES = {
    "goal": "接收任务",
    "architect": "研究架构师",
    "plancheck": "计划审查",
    "engine": "启用计划",
    "wb": "读取业务记录",
    "find": "发现问题",
    "check": "问题审查",
    "scope": "主管立项",
    "research": "独立提案",
    "peer": "交叉互评",
    "design": "设计实验",
    "review": "审查设计",
    "optimize": "实施改动",
    "lab": "对照实验",
    "audit": "实验审查",
    "pool": "登记候选",
    "decide": "主管择优",
    "verify": "独立验收",
    "report": "汇总证据",
    "human": "人工审批",
    "release": "离线交付",
    "memory": "人工意见",
    "mem": "研究记录",
    "extract": "提出策略",
    "validate": "对比策略",
    "policy": "策略决策",
}
VOTES = {"pass": "通过", "return": "退回", "evidence": "补证", "no_evidence": "无支持样本"}
ROUTES = {"cause": "独立研究员重查原因", "change": "原优化研究员修订", "coverage": "独立验收组补测"}
CSS = """
*{box-sizing:border-box}
body{margin:0;background:#f5f7fa;color:#1e3449;font:16px/1.65 -apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif}
main{max-width:1020px;margin:26px auto;background:white;padding:32px 50px 45px;border:1px solid #dce4ed;border-radius:10px;overflow-wrap:anywhere}
header,footer{color:#506981;font-size:14px}header{display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap}
h1{margin:14px 0;font-size:28px;line-height:1.38;color:#112d4a}
h2{font-size:20px;margin:26px 0 12px;padding-top:17px;border-top:1px solid #dde5ee;color:#102e4a}
p,ul,ol{margin:8px 0}ul,ol{padding-left:24px}li+li{margin-top:6px}
aside{border-left:4px solid #2276ab;background:#f0f6fb;padding:12px 18px;margin:16px 0}
aside strong{color:#113862;font-size:18px}.warn{background:#fff7ec;border-color:#b16a11}
.small,small{font-size:14px;color:#536e86}.meta{font-size:14px;letter-spacing:.04em;color:#20579b;font-weight:bold}
table{border-collapse:collapse;width:100%;font-size:15px;font-variant-numeric:tabular-nums}
td,th{border-bottom:1px solid #dfe7ef;text-align:left;padding:8px 12px;vertical-align:top}
th{background:#f1f5fa;color:#294c70;font-weight:600}
table tr:last-child td{border-bottom:0}th:first-child{min-width:6em}
details{border-top:1px solid #dee7ef;padding:12px 0;margin-top:15px}
summary{cursor:pointer;font-weight:600;color:#15569d}
code,pre{font:14px/1.65 ui-monospace,monospace}
pre{background:#f6f8fb;padding:10px 14px;white-space:pre-wrap;overflow-wrap:anywhere}
.scroll{overflow-x:auto}footer{margin-top:22px}b{color:#143660}
thead th{white-space:nowrap}.wide{min-width:550px}
details td:first-child{min-width:6.2em}details td:nth-child(2){min-width:7em}
@media(max-width:720px){main{margin:0;padding:22px 16px;border:0;border-radius:0}body{font-size:15px}h1{font-size:23px}td,th{padding:6px;font-size:14px}h2{font-size:18px}aside{padding:10px 12px}}
@media print{body{background:white;font-size:10.5pt}main{max-width:none;padding:0;margin:0;border:0}details::details-content{content-visibility:visible}h2,summary{break-after:avoid}tr,aside,li{break-inside:avoid}table{font-size:10pt}.scroll{overflow:visible}pre{font-size:9pt}}
"""


def esc(value):
    return escape(str(value), quote=True)


def continuation(info):
    """终端和离线报告共用同一个恢复入口。只拼接引擎生成的标识。"""
    state = info["state"]
    if info.get("next") or state not in (
        "waiting_data",
        "needs_input",
        "needs_config",
        "needs_holdout",
        "interrupted",
        "verification_failed",
    ):
        return ""
    cmd = "make resume RUN=" + info["id"]
    if state == "needs_holdout":
        cmd += " HOLDOUT=/路径/independent.jsonl"
    elif state in ("waiting_data", "needs_config") and not info["request"]["config"]:
        cmd += " CONFIG=/路径/agent.json"
    return cmd


def table(headers, rows):
    columns = "".join(f"<th>{esc(t)}</th>" for t in headers)
    body = "".join("<tr>" + "".join(f"<td>{esc(t)}</td>" for t in row) + "</tr>" for row in rows)
    wide = "wide" if len(headers) > 4 or headers[0] in ("分支", "环节") else ""
    return f'<div class="scroll"><table class="{wide}"><thead><tr>{columns}</tr></thead><tbody>{body}</tbody></table></div>'


def summarize(stats):
    if not stats:
        return ""
    scored = stats["scored"]
    low = f"{stats['low']} / {scored}" if scored else "尚无评分"
    body = table(
        ["请求", "不可评", "待评分", "低分 / 已评"],
        [(stats["total"], stats["skipped"], stats["pending"], low)],
    )
    if "watermark" in stats:
        body += f'<p class="small">采集进度　{esc(stats["watermark"] or "未知")}。执行失败或空回复不计入可评数。</p>'
        if scored:
            body += (
                f'<p class="small">按人工分优先、Luna 分其次的顺序统计，0 或 1 分计为低分。'
                f"人工评分 {stats['human']} 条，其中 {stats['changed']} 条与 Luna 不同。"
                f"Luna 与第二评分器对可用性判断不一致、尚无人工分的有 {stats['disagreements']} 条。"
                f"缺少回放上下文 {stats['missing_context']} 条。</p>"
            )
    return "<h2>数据是否到齐</h2>" + body


def render(info):
    task = esc(info["request"]["task"])
    runtime = info.get("runtime", {})
    mode = runtime.get("mode", "本地预检")
    demo = info["request"]["source"] == "demo"
    day = info["request"]["day"] or ("合成任务" if demo else "指定样本")
    parts = [
        f'<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none';style-src 'unsafe-inline'\">"
        f"<title>RSI 研究记录 · {task}</title><style>{CSS}</style><main>"
        f'<header><a class="meta" href="overview.html">RSI　查看运行全图 ↗</a><span>{esc(day)}　·　{esc(mode)}</span></header>'
        f"<h1>{task}</h1>"
    ]
    if demo:
        parts.append('<p class="small">本报告使用合成订单和规则角色验证流程。结果无法推算线上收益。</p>')
    warn = "" if info["state"] in ("awaiting_human", "approved_offline") else "warn"
    brief = ""
    if "acceptance" in info:
        test = info["acceptance"]
        brief = (
            f"<div>独立验收 {test['n']} 个任务。候选 {esc(info['locked']['branch'])} "
            f"改对 {test['fixed']} 个，改错 {test['regressed']} 个。</div>"
        )
    parts.append(
        f'<aside class="{warn}"><strong>{esc(info["message"])}</strong>'
        f"{brief}<div>{esc(info['hint'])}</div></aside>"
    )
    if info.get("previous_feedback"):
        parts.append(f"<p><b>上次退回建议</b>　{esc(info['previous_feedback'].get('advice') or '未提供共享建议')}</p>")
    if info.get("prior_acceptance"):
        prior = info["prior_acceptance"]
        parts.append(f"<p><b>上轮验收未通过</b>　改错 {prior['regressed']} 个，严重退化 {prior['critical']} 个。</p>")
    if info.get("feedback"):
        fb = info["feedback"]
        parts.append(f"<p><b>共享建议</b>　{esc(fb.get('advice') or '无')}　{esc(ROUTES.get(fb['route'], ''))}</p>")
    if coverage := info.get("acceptance", {}).get("coverage"):
        parts.append(f"<p><b>指定补测</b>　{esc(coverage['label'])}　答对 {coverage['passed']}/{coverage['n']}</p>")
    if info.get("next"):
        parts.append(f"<p><b>后续运行</b>　<code>{esc(info['next'])}</code></p>")
    command = continuation(info)
    if command:
        note = "将示例路径替换为实际路径。" if "/路径/" in command else ""
        parts.append(f"<p><b>继续运行</b>　{note}</p><pre>{esc(command)}</pre>")
    if not demo:
        parts.append(summarize(info.get("stats")))
    if "plan" in info:
        plan = info["plan"]
        parts.append("<h2>研究范围</h2>")
        if plan.get("direction"):
            parts.append(
                f"<p>{esc(plan['direction'].rstrip('。'))}。{esc(plan['measure'].rstrip('。'))}。</p>"
            )
        parts.append(
            f"<p>提示词 {info['prompt_length']} 字，工具描述 {info['tool_count']} 个。"
            "本次只比较追加回复提示词的效果，保持工具和评分标准不变。</p>"
        )
        rules = plan["rules"]
        parts.append(
            f'<p class="small">最多 {rules["max_trials"]} 个候选、{rules["max_calls"]} 次离线调用。'
            f"净改善至少 {rules['min_gain_pp']:g} 个百分点，新增错误不超过 {rules['max_regressions']} 个。"
            f"独立验收至少需要同场景的 {rules['min_holdout']} 个未见任务。严重退化、超时或空回复均阻止送验。</p>"
        )
        if info.get("reserved"):
            parts.append(f"<p>研究前已按任务分组，预留 {info['reserved']} 个任务供独立验收。</p>")
    if info.get("groups") and not (demo and len(info["groups"]) == 1):
        how = "同一会话优先保留一条低分记录。" if info.get("source") == "query" else ""
        parts.append(
            f"<h2>哪些场景需要核实</h2><p>{how}研究组可用 {info['unique']} 个任务。"
            "下表只列出现低分的场景。</p>"
        )
        parts.append(
            table(
                ["场景", "低分任务", "成功对照"],
                [(g["category"], g["low"], g["control"]) for g in info["groups"]],
            )
        )
    if info.get("finding"):
        parts.append(f"<p><b>发现的问题</b>　{esc(info['finding']['issue'])}</p>")
    if info.get("priority") and not demo:
        parts.append(f"<p><b>主管选择「{esc(info['scope'])}」的理由</b>　{esc(info['priority'])}</p>")
    if info.get("proposals"):
        parts.append("<h2>研究员提出了哪些解释</h2>")
        parts.append(
            table(
                ["分支", "假设", "什么结果能推翻它", "互评"],
                [
                    (p["branch"], p["hypothesis"], p["falsifier"], VOTES.get(p.get("peer"), "待评"))
                    for p in info["proposals"]
                ],
            )
        )
    if info.get("trials"):
        parts.append("<h2>同一批任务上的版本对照</h2>")
        rows = []
        for v in info["trials"]:
            s = v["stats"]
            issue = s.get("issue")
            rows.append(
                (
                    v["branch"],
                    f"{issue['fixed']} / {issue['reproduced']}" if issue else "未记录",
                    f"{s['baseline']} → {s['candidate']} / {s['n']}",
                    s["fixed"],
                    s["regressed"],
                    f"{s['gain_pp']:+.2f}",
                    "是" if v.get("qualified") else "否",
                )
            )
        parts.append(table(["候选", "原问题修复 / 复现", "答对数 / 任务数", "改对", "改错", "净增百分点", "可送验"], rows))
        parts.append(
            '<p class="small">每个任务比较原版与候选。净增百分点 = 100 ×（改对数 − 改错数）÷ 配对任务数。'
            "低分与回归样本是定向选择的，结果仅描述本批任务。</p>"
        )
    if info.get("locked"):
        v = info["locked"]
        parts.append(
            f"<h2>送验版本 {esc(v['branch'])}</h2><p>{esc(v['proposal']['hypothesis'])}</p>"
            f"<p><b>追加到原提示词的内容</b></p><pre>{esc(v['append'])}</pre>"
            f"<p><b>需要核对的风险</b>　{esc(v['design']['risk'])}</p>"
            "<p><b>回退办法</b>　撤销本次追加，恢复原提示词。引擎不会改写业务文件或切换线上流量。</p>"
        )
        if info.get("selection"):
            parts.append(f"<p><b>送验依据</b>　{esc(info['selection'])}</p>")
        parts.append(f'<p class="small">负责人 {esc(v["owner"])}　锁定标识 {esc(v["id"])}</p>')
    if info.get("acceptance"):
        s = info["acceptance"]
        parts.append(
            f"<h2>独立验收</h2><p>另用 {s['n']} 个未见任务，答对数由 {s['baseline']} 变为 {s['candidate']}，"
            f"改对 {s['fixed']} 个，改错 {s['regressed']} 个，严重退化 {s['critical']} 个。"
            f"净改善 {s['gain_pp']:+.2f} 个百分点。评委表决为{VOTES[s['vote']]}。</p>"
        )
    if info.get("strategy"):
        s = info["strategy"]
        parts.append(
            f"<h2>研究方法</h2><p>{esc(s['proposal'])}</p><p>{esc(s['test'])}</p><p>{esc(s['status'])}</p>"
        )
    if info.get("reviews"):
        rows = []
        for r in info["reviews"]:
            for vote in r["ballots"]:
                choice = (
                    VOTES.get(vote.get("vote"))
                    or f"归因 {VOTES.get(vote.get('attribution'), '缺票')}，达标 {VOTES.get(vote.get('quality'), '缺票')}"
                )
                rows.append((NODES[r["node"]] + " " + r["item"], vote["member"], choice, vote["reason"]))
        parts.append(
            "<details><summary>查看逐票理由和分歧</summary>"
            + table(["环节", "席位", "意见", "理由"], rows)
            + "</details>"
        )
    if info.get("inputs"):
        parts.append(
            "<details><summary>查看数据和配置位置</summary>"
            + table(["来源", "本地路径"], info["inputs"].items())
            + "</details>"
        )
    parts.append(
        "<details><summary>查看执行记录</summary>"
        + table(
            ["时间", "节点", "记录"],
            [(e["time"][11:19], NODES[e["node"]], e["detail"]) for e in info["events"]],
        )
        + "</details>"
    )
    parts.append(
        f"<footer>运行标识　{esc(info['id'])}　·　离线调用 {len(info.get('calls', []))} 次"
        f"<br>更新时间　{esc(info['updated'])}</footer></main></html>"
    )
    return "".join(parts)
