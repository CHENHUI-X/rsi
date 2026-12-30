# RSI 研究蜂群

在已有项目中用 Codex 的 `$rsi` 或 Claude Code 的 `/rsi` 提出目标。助手查看项目、提出改法，RSI 在独立副本中执行项目已有的评测命令，记录每次改动的效果。回复提示词优化还可以使用专用的回放、盲评和审批流程。

[RSI 全局架构图](docs/drafts/engine/rsi_global_architecture.html) · [研究蜂群与技术方案](docs/drafts/engine/rsi_technical_design.html) · [审阅稿 Markdown](docs/drafts/engine/rsi_technical_design.md) · [开发规则](AGENTS.md)

## 安装 Skill

在运行 Codex 或 Claude Code 的 Linux 或 macOS 机器上安装一次，所有项目共享。需要 Git、GNU Make 和 Python 3.9+（macOS 可通过 `xcode-select --install` 安装）。两个客户端可以同时安装，每个客户端选一种方式即可。

### 从 Git 仓库安装

**Codex** 可以直接加载完整仓库中的 `skills/rsi/SKILL.md`。

```bash
git clone https://github.com/CHENHUI-X/rsi.git ~/.agents/skills/rsi
```

**Claude Code** 需要技能目录下直接有 `SKILL.md`。在克隆的仓库里执行一次链接命令。

```bash
git clone https://github.com/CHENHUI-X/rsi.git rsi
make -C rsi install-claude
```

已有源码时，在同一个仓库里分别运行 `make install-skill` 和 `make install-claude`，即可供两个客户端使用。链接默认位于 `~/.codex/skills/rsi` 和 `~/.claude/skills/rsi`，支持 `CODEX_HOME` 和 `CLAUDE_CONFIG_DIR`。保留源码目录，后续在原仓库执行 `git pull --ff-only` 更新。

### 从安装包安装

两种包都包含通用实验、运行图、回复优化引擎和人工审批工作台。Git 离线包是独立快照，不跟踪源码仓库更新。npm 安装需要 Node.js 18+ 和 npm 7+，升级与卸载见[安装说明](skills/rsi/README.md)。

| 客户端 | Git 离线包 | npm 安装包 |
| --- | --- | --- |
| Codex | `git clone ./rsi-skill.bundle ~/.agents/skills/rsi` | `npx ./rsi-research-skill-0.3.1.tgz install` |
| Claude Code | `git clone ./rsi-skill.bundle ~/.claude/skills/rsi` | `npx ./rsi-research-skill-0.3.1.tgz install --claude` |

### 发起研究

安装后在**要研究的项目**中新开会话，输入目标。

- Codex　`$rsi 优化当前项目的训练数据和模型能力。`
- Claude Code　`/rsi 优化当前项目的训练数据和模型能力。`

助手会先查项目的训练入口、数据处理、评测脚本和历史结果，再根据证据决定做哪些对照。可以补充数据路径、预算或限制，例如「只分析已有实验，不启动训练」。接续研究时指定上次的记录或运行目录。

[Skill](skills/rsi/SKILL.md) 随当前会话运行，使用项目已有工具和权限。独立评审需要宿主支持，训练与发布须另行获批。研究任务默认启动独立的只读运行图。通用实验跟随当前会话，运行图不会在会话退出后自行提出新方案。

### 查看 Skill 的全局运行图

调用 `$rsi` 开始研究后，主会话会返回本机链接、任务 ID 和快照路径。**打开链接即可看 6 个阶段、26 个节点。** 点节点查看职责、输入、执行摘要和交接来源，点「跟随当前」回到正在处理的节点。研究过程可退回重做，未执行的节点保持灰色。

- **研究计划**　研究架构师根据交付目标选择路径。查因任务从提案互评进入独立复验，离线优化须经过方案审查、实测和验收，补丁交付再经人工批准。用户已指定课题时省略「发现问题」。图中标出本次不适用的节点和理由。
- **进度与证据**　`make next RUN=任务ID` 查看当前节点、缺项和接续信息。点击节点查看产出、分支、投票与退回原因。只写一条完成日志无法推进主线。按[提交方式](skills/rsi/SKILL.md#通用研究的提交方式)提交计划和证据，退回后下游结论失效，历史记录保留。旧图可查看，继续旧的手工任务需重新提交计划。
- **会话分工**　主管用 `make next RUN=任务ID` 获取调度指令，宿主按指令新开空白会话或接续原会话。成员用 `make brief RUN=任务ID` 领取本人材料。初次提案互不可见，验收不带开发分数或研究记录。退回修订时保留原优化研究员、改动和失败记录。旧任务若尚未绑定优化研究员，设计或实施前先[指派负责人](skills/rsi/SKILL.md#成员如何领取材料)。
- **评审与交付**　分组后由成员独立提交，收齐后计票。会话 UUID 仅用于本机区分席位，不能防止同一系统账号伪造环境变量或读取私有状态。验收回执使用脱敏文件校验摘要，原题隔离和回执真实性由执行环境保障。交付需要人工在终端核对并确认，仅提供本地补丁。
- **采集边界**　Codex 按 `CODEX_THREAD_ID` 匹配本地会话，Claude Code 按 `CLAUDE_CODE_SESSION_ID` 匹配配置目录下的 `projects` 日志。主会话采集期间，成员执行调度指令中的 `brief 任务ID --track` 后，运行图按成员显示领取后的工具操作，交卷或分工结束即停止。独立验收不采集成员工具活动。收到轮次结束信号或检测到日志异常即停止，Claude Code 也在下一条用户消息处停止。缺少日志或两个宿主 ID 同时存在时，仅记录显式事件和实验结果。接续研究用 `resume 任务ID` 重新绑定会话。启动时可加 `--no-capture` 关闭采集。
- **节点日志**　点节点查看已核实的发现、下一步、成员提交进度和操作耗时。操作只展示类别、工具及常见项目文件名，不复制搜索词、命令原文和输出正文。启动时可用 `--show-file evaluate.py` 指定允许主会话展示的源码文件名。实验对比显示有效候选相对基线的指标差值，回归失败保留分数但不参与择优。
- **访问范围**　需要 Linux 或 macOS、Python 3.9+。每个任务使用独立的本机随机端口，仅监听 `127.0.0.1`。远端使用已授权的端口转发，或打开最近的离线快照。记录默认保存在 `~/.local/state/rsi/<任务ID>/`，遵循 `XDG_STATE_HOME`。链接仅供获授权的查看者使用。
- **接续与关闭**　服务空闲一小时后退出，记录保留。可要求助手重新打开或关闭运行图，也可在本仓库执行 `make board RUN=任务ID` 或 `make stop-board RUN=任务ID`。关闭页面不取消任务。仅讨论方案、明确要求关闭或环境不允许时不启动 Web。

## 在 Git 项目里跑实验

已提交研究计划时，方案审查通过后用同一 RUN，首次 CONFIG 只传 `{}`，后续传 ideas。基线、命令与预算取自计划。退回重试累计消耗，改动后重新验收。下面的独立开发测量也可单跑，不能据此通过研究验收或交付。

在目标项目中输入 `$rsi 减少分词错误，最多试 5 个方案，保持带连字符的编号完整`。助手负责找评测命令、确定改动范围并根据实测结果继续提案。打开运行图的「实验对比」可查看父版本、假设、指标和取舍。

也可从 RSI 仓库直接运行。下面的计划格式假定目标项目已有对应文件，示范命令和目标需按项目替换。

```bash
make experiment PROJECT=/绝对路径/项目 CONFIG=- <<'JSON'
{
  "goal":"减少分词错误", "metric":"errors", "direction":"min", "target":0,
  "context":"开发集快照及评分规则标识", "scope":["tokenize.py"],
  "verify":["python3","check.py"], "guard":["python3","guard.py"],
  "budget":5, "timeout":30,
  "ideas":[{"hypothesis":"连续空格只分隔一次",
            "edits":[{"path":"tokenize.py","before":"split(\" \")","after":"split()"}]}]
}
JSON

# 查看历史。继续实验时加 CONFIG=后续提案.json，文件只含 ideas 数组
make experiment PROJECT=/绝对路径/项目 RUN=任务ID
```

- **评测**　使用已提交的 HEAD，已跟踪文件有未提交改动时停止。评测和回归命令用项目内相对路径。每个候选先在副本内重放补丁，测量前后核对提交、差异和候选文件内容。副本不带未跟踪文件、忽略文件和本机虚拟环境。只执行可信的离线命令，副本不能隔离网络、凭据、绝对路径和其他外部副作用。外部数据由项目固定并用 context 标识。实验范围不得包含评分脚本、验收材料或数据。
- **保留条件**　verify 的最后一行输出数字或含 metric 的 JSON 对象。可附加 rsi_feedback 返回最多 240 字的脱敏错误摘要，供下一轮参考并显示在运行图。min 越小越好，max 越大越好。严格优于最佳且通过可选 guard 才保留。guard 以退出码 0 为通过，非零退回候选。启动失败、超时或被信号终止计入执行异常。timeout 按每条命令计秒。候选失败也占 budget，基线不占。只在临时副本试改，输出相对原版的 Git 补丁，不写回项目。
- **选择分支**　候选默认继承最佳，设置 parent 为 0 可从原版对照，也可指定已通过检查的历史实验编号。仅支持 scope 中现有普通文本文件的唯一片段替换。可用 `"combine":true` 授权一次自动组合复测，要求两个独立单项分别优于原版、改动文件不重叠且还有预算。
- **接续与记忆**　命令行跑完所给提案后返回。active 表示仍可继续，助手在 Skill 会话里负责后续提案。目标达成、预算耗尽、基线失败或连续三次执行异常会停止。意外中断后提交空对象可将中断项记为失败并继续队列。下次同项目同目标和口径最多召回三次历史摘要，分数不跨任务沿用。
- **本地记录**　运行目录保留私有状态和补丁，实验摘要位于同一状态根目录的 history 下。目标和假设会展示在运行图中，请脱敏。开发指标达标后仍需独立验收，训练和发布沿用原有审批规则。

## 回复优化工作台

下文的 `make` 命令在源码仓库根目录执行。用 npm 或 Git 离线包安装时，进入上表对应的 Skill 目录执行。先用 `make demo` 跑一次合成任务，再用 `make web` 查看结果和审批。真实任务请用绝对路径指定项目和配置。

源码版记录保存在仓库的 `local_data/`。安装包将回复任务和导出图保存在 `${XDG_STATE_HOME:-~/.local/state}/rsi/engine/` 下的 `runs/` 和 `exports/`，升级或卸载不会删除。Codex 和 Claude Code 在相同状态目录下共享这些记录。

回复引擎可通过 `make run`、`make resume`、`make review` 的 `RSI_BOARD=任务ID` 将当前节点、等待原因和执行结果同步到已有 Skill 图。引擎运行标识 RUN 单独保留，独立验收题及原始回复不进入运行图。

引擎只读业务记录，保留当时的工具结果，只允许向原提示词追加候选规则。审批通过后生成离线交付文件。暂未接入生产发布、模型训练、知识库和工具修改，也不会自动安装后台任务。

先看架构可以执行 `make overview`，直接打开命令打印的 HTML 文件。图中不含任何运行数据。

查看运行进度，在仓库根目录执行 `make web`，用同一台机器的浏览器打开 [http://127.0.0.1:8765/](http://127.0.0.1:8765/)。需要 Linux 或 macOS、GNU Make、Python 3.9 及以上版本。无需前端构建，也无需安装 Python 第三方库。

首页展示 **6 个模块、26 个节点**。有历史任务时默认打开最近一次运行。点击「新建任务」可以填写优化目标，也可以直接运行合成示例。

| 想看什么 | 在哪里看 |
| --- | --- |
| 任务到哪了，卡在哪里 | 「全局架构」高亮当前节点。实线表示本轮已传递的数据，虚线表示尚未走到的路径。沿用上轮的结果单独标记 |
| 谁在做，交付了什么 | 「看职责」切换节点说明。点模块看进度，点节点看成员、模型、分支、结果和表决，点箭头看上下游交接 |
| 哪些回复改对了，哪些改错了 | 「实验对比」选分支或任务编号。真实任务展示摘要编号和判定，合成任务还可查看原版与候选回复。独立验收只给汇总 |
| 研究过程如何演进 | 「执行记录」按时间查看每次尝试。回放可逐步前进或拖动，退回后点「上一轮」「下一轮」追溯人工意见 |
| 如何继续 | 缺材料时点「恢复任务」。验收通过后点「处理审批」，核对原始问题、改动、收益、风险和异议 |

工作台与命令行共用运行目录。命令行发起的任务会出现在「任务记录」。页面自动刷新，关掉浏览器不会取消任务。用 Ctrl+C 停止接收新请求，已发起的任务会继续执行到结束。

服务只监听本机，可用 `make web WEB_PORT=8766` 更换端口。默认适合可信单用户环境。**共享机器先通过环境变量 `RSI_WEB_TOKEN` 设置访问口令**，不要把口令写进仓库。业务路径和离线程序在启动时绑定，例如 `make web PROJECT=/路径/业务项目 CONFIG=/路径/agent.json`。网页不能提交任意文件路径或执行命令。

## 从命令行发起回复优化任务

```bash
# 使用合成的特惠单样本和规则程序，无需模型或真实数据
make demo

# 读取本机查询工作台，自动定位业务日期、数据、提示词和工具描述
make run TASK='对线上查询Agent今天的回复低分case进行优化'
```

命令受理后立即打印运行标识和 `overview.html` 的绝对路径。直接打开这个文件也能看全图。任务结束后，运行目录还会生成 `report.html`，方便阅读和打印。离线文件只供查看，审批和恢复在工作台或命令行操作。合成示例中的回复由规则程序逐题生成，结果只用于核对流程。

| 看到的状态 | 如何继续 |
| --- | --- |
| `waiting_data` | 当天采集或评分尚未结束。数据齐备后运行 `make resume RUN=运行标识`，也可以在启动或恢复时加 `WAIT_SECONDS=3600`，让当前进程每分钟检查一次，最多等一小时 |
| `needs_input` | 按提示补充项目、路径或日期。未识别的项目可以提供下文的 JSONL 文件 |
| `needs_config` | 数据预检已完成。用 `make resume RUN=运行标识 CONFIG=/绝对路径/agent.json` 指定可信离线程序 |
| `needs_holdout` | 候选已锁定。用 `make resume RUN=运行标识 HOLDOUT=/绝对路径/independent.jsonl` 补充同场景的新验收题 |
| `awaiting_human` | 打开报告，核对初始问题、改动、验收结果、异议和风险，再决定是否交付 |
| `no_issue`、`insufficient_evidence`、`no_candidate` | 本批未发现低分、共性证据不足或没有合格候选。具体原因见报告 |

`make status RUN=运行标识` 查看进度。恢复时保留原任务和业务日期，创建新运行并与原记录关联。锁版前会重新核对数据和计划，锁版后仅可补充验收集。更换基线、评分标准或离线程序需另立任务。

## 接入业务

### 查询 Agent

```bash
# 指定项目、数据库目录和固定日期。可省略能自动发现的字段
make run TASK='优化查询 Agent 低分回复' DAY=2026-12-24 \
  PROJECT=../search_agent DATA="$HOME/.local/share/query_agent_latency"
```

- **取数**　按北京时间解析“今天”“昨天”或具体日期。`DAY=YYYY-MM-DD` 优先。当前每次处理一个业务日。工作台采集进度必须覆盖全天，可评回复必须已有最终分。等待期间不触发采集、重评或线上调用。
- **评分**　只读 `latency.sqlite3`、`replies.sqlite3`，可选 `needs.sqlite3`。排除执行失败和空回复，人工分优先，其次取 Luna。0、1 分为低分，4、5 分为成功对照。第二评分器仅用于标记分歧。同一会话优先保留一条低分，去重结果用于选题。
- **回放**　读取项目内 `query_agent_workbench/config/offline_defaults.json` 和最后一次生成回复时的消息。保留历史工具结果，不重新调用工具。`PROMPT` 和 `TOOLS` 可分别指定纯文本和 JSON 数组。系统提示词不一致、缺失上下文或混用多个版本会阻止比较。

### 其他项目

指定 `PROJECT` 后自动查找 `cases.jsonl`、`prompt.txt` 和可选的 `tools.json`。也可以直接指定 `DATA=/路径/cases.jsonl`。每行代表一个独立任务，追问和改写合并在同一 `task_id` 下。以下是一条输入示例。

```json
{"task_id":"example_01","category":"操作进度","input":{"status":"已受理"},"answer":"已完成","score":1,"reference":"已受理","reason":"受理不代表完成"}
```

`input` 只放生成回复时已经可见的信息。`answer` 为原回复，`score` 为原分。可选 `version`、`critical` 分别标记业务版本和不可退化的任务。`grading=exact` 要求每题有 `reference`，`grading=judge` 按固定标准评估开放式回答。JSONL 的日期范围由提供方预先筛选。

**验收数据**　未提供 `HOLDOUT` 时，引擎在研究开始前按场景预留未见的低分和成功任务，保留立项所需的最少开发样本。样本不足可另给独立 JSONL，保留 `task_id`、`category`、`input` 和所需参考答案，`batch` 从 1 开始。查询工作台的验收题使用原会话号作 `task_id`，`input.messages` 包含与基线一致的系统提示词。复验更换批次，研究组只收到汇总结果。

恢复任务时，引擎按任务号和输入核对历次开发与验收记录，排除研究组见过的任务和已用验收批次。跨编号的语义改写仍需数据提供方事先归组。独立验收材料由验收方保管，禁止放进研究程序的工作目录。

## 配置离线 Agent

[本机模型示例](configs/local_chat.json) 调用 [本地适配器](scripts/local_chat.py)，仅访问本机回环地址 `127.0.0.1` 的 Chat Completions 接口。示例端口和模型名需要替换为实际可用、获准处理相应数据的离线服务。未指定 `CONFIG` 时只做本地数据预检，不会尝试连接模型。

```bash
make run TASK='对线上查询Agent今天的回复低分case进行优化' \
  CONFIG=/绝对路径/agent.json WAIT_SECONDS=3600
```

| 配置 | 行为 |
| --- | --- |
| `command` | 本地程序的参数数组，工作目录为配置所在目录。每次调用启动独立进程，标准输入和输出各一个 JSON 对象 |
| `models` | 依次查找成员、节点、`default`。例如 `research.2` 指定第二名研究员，`optimizer.1` 跟进方案 A 的设计与实施，`supervisor` 负责立项和择优。`respond`、`grade`、`verify` 可单独配置 |
| `grading`、`rubric` | 默认精确比对。开放式回复指定 `judge` 及评分文件。查询项目可自动查找 `docs/query_agent_eval/reply_judge_qa_20261103/reply_judge.md` |
| `rules` | 限定最低样本量、净改善、退化数、候选数、调用次数和单次超时。初始值见 [Rules](src/rsi/spec.py)，业务阈值由项目自行确定 |

自定义程序读取 `node`、`member`、`operation`、`model`、`instruction`、`fields` 和 `context`，按 [JOBS](src/rsi/agents.py) 返回所需字段。回复程序只收到输入、基线、工具描述和追加规则。验收评分员看不到版本身份或原分，评审员互相看不到投票。开放式回答的三名评分员分别从诉求、事实和遗漏条件入手，均须使用完整的同一份评分标准。使用同一模型时，三人仍可能犯相同的错误。工作进程继承最小环境，**进程隔离无法替代文件和网络权限隔离**。只运行可信配置，在受控环境中处理受限数据。密钥留在仓库外。

## 判断与退回

三名研究员先独立提案，再由三名组外成员互评。优化研究员和提案人共同设计实验，设计通过后由同一优化研究员实现。平台逐题比较原版和候选。组合改动单独实测。**净改善百分点 = 100 ×（改对数 − 改错数）÷ 同批配对任务数**。定向抽样结果只代表这批任务。

- **送验**　基线须复现立项问题。候选在这组任务上改对的数量必须多于改错的数量，同时满足整批指标和风险要求。只改善其他问题不能送验。
- **评审**　分别表决归因和效果。每组收齐三票及理由后计票，通过和退回均须过半。验收出现严重退化，须先改方案，不能只换题再试。
- **审批**　验收通过后由人工决定是否交付。验收结果绑定送验版本。旧记录缺少版本或原问题对照证据时，请重新立项。

```bash
# 人工决定示例，RUN 替换为实际运行标识
make review RUN=运行标识 ACTION=return ROUTE=change COMMENT='缺日期时仍给了分值' ADVICE='缺少完成日时先追问'
# 如需补测，改用下方命令。示例中的标签与合成订单一致
make review RUN=运行标识 ACTION=return ROUTE=coverage COMMENT='需要核对切换当天' COVERAGE='生效日'
```

- `ROUTE=cause` 交独立研究员重新查因，`change` 交原优化研究员修订，`coverage` 保持候选不变、换题补测。修改后重新实验、验收和审批。
- 补测时由验收方在 JSONL 对应任务上标注 `"coverage":"生效日"`。新批次至少有一条标签与 `COVERAGE` 一致，所有命中任务都要答对，整批仍须达标。缺题时等待补充，标签准确性由验收方负责。
- `ACTION=pause` 暂缓，`ACTION=approve` 生成离线 `handoff.json`。两者都要提供 `COMMENT`，不填 `ROUTE`。
- `COMMENT` 必填。原话仅写入本轮 `decision_序号.json`（权限 600）。建议在工作台提交，避免写入命令历史。可选 `ADVICE` 会进入研究流程和报告，只填可共享的脱敏建议。
- 人工意见先作为研究记录保存。`make strategy RUN=原课题 STUDIES='新课题标识1 新课题标识2'` 在后续同场景、不重叠的课题上比较两种提案排序。每种只允许选一个已实测的单项。按支持数选中的单项须有自己的独立验收结果，组合版通过不能替代单项验收。通过独立评估后，可在新任务中用 `POLICY=原课题标识` 显式采用。

## 开发与文档

| 路径 | 内容 |
| --- | --- |
| `src/rsi/` | 任务解析、数据接入、角色派发、配对实验、验收和审批 |
| `src/rsi/workbench/` | 运行状态、工作台接口、架构图和节点详情。离线图与工作台使用同一份视图 |
| `configs/`、`scripts/` | 非敏感示例、离线模型适配器和文档导出工具 |
| `local_data/runs/<主题>/<运行标识>/` | 本地计划、状态、事件、候选、评审意见和 HTML 报告。可能含业务信息，禁止提交 |
| `docs/design/`、`docs/drafts/engine/`、`docs/archive/` | 已确认的定稿、引擎审阅稿、历史图件 |

- `make help` 查看所有命令。`make check` 离线检查引擎、Skill 入口和安装命令，并校验设计文档，支持 `PYTHON=python3.11`。
- `make bundle-skill` 在 `local_data/exports/git/rsi-skill.bundle` 生成可离线克隆的 Git 快照。按 npm 包的运行文件清单读取当前工作区，不含原仓库历史。
- `make pack-skill` 在 `local_data/exports/npm/` 生成可分发的 npm 包。两种包共用运行文件清单，包含示例适配器和示例配置，排除测试、私有配置和运行记录。npm 包另含安装器与说明，无第三方 npm 依赖。用 `npm publish --dry-run --offline --ignore-scripts ./local_data/exports/npm/<文件名>.tgz` 检查发布内容。此步骤不会上传。对外发布前确认包名、许可、目标仓库、可见范围与授权。
- `make report` 打印审阅稿和[原定稿](docs/design/rsi_technical_design.html)路径。`make export` 从原定稿提取交互图和 SVG 到 `local_data/exports/`，保留已经修改过的导出物。
- [原定稿 Markdown](docs/design/rsi_technical_design.md) 和 HTML 的校验值见 [SHA256SUMS](docs/design/SHA256SUMS)。
