# RSI 使用指南

[返回首页](../README.md) · [研究运行图](#研究运行图) · [实验命令](experiments.md) · [回复优化工作台](reply_optimization.md) · [开发与文档](#开发与文档)

## 安装与更新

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

两种包都包含通用实验、运行图、回复优化引擎和人工审批工作台。Git 离线包是独立快照，不跟踪源码仓库更新。npm 安装需要 Node.js 18+ 和 npm 7+，升级与卸载见[安装说明](../skills/rsi/README.md)。

| 客户端 | Git 离线包 | npm 安装包 |
| --- | --- | --- |
| Codex | `git clone ./rsi-skill.bundle ~/.agents/skills/rsi` | `npx ./rsi-research-skill-0.3.1.tgz install` |
| Claude Code | `git clone ./rsi-skill.bundle ~/.claude/skills/rsi` | `npx ./rsi-research-skill-0.3.1.tgz install --claude` |

### 发起研究

安装后在**要研究的项目**中新开会话，输入目标。

- Codex　`$rsi 优化当前项目的训练数据和模型能力。`
- Claude Code　`/rsi 优化当前项目的训练数据和模型能力。`

助手会先查项目的训练入口、数据处理、评测脚本和历史结果，再根据证据决定做哪些对照。可以补充数据路径、预算或限制，例如「只分析已有实验，不启动训练」。接续研究时指定上次的记录或运行目录。

[Skill](../skills/rsi/SKILL.md) 随当前会话运行，使用项目已有工具和权限。独立评审需要宿主支持，训练与发布须另行获批。研究任务默认启动独立的只读运行图。通用实验跟随当前会话，运行图不会在会话退出后自行提出新方案。

## 研究运行图

调用 `$rsi` 开始研究后，主会话会返回本机链接、任务 ID 和快照路径。**打开链接即可看 6 个阶段、26 个节点。** 点节点查看职责、输入、执行摘要和交接来源，点「跟随当前」回到正在处理的节点。研究过程可退回重做，未执行的节点保持灰色。

- **研究计划**　研究架构师根据交付目标选择路径。查因任务从提案互评进入独立复验，离线优化须经过方案审查、实测和验收，补丁交付再经人工批准。用户已指定课题时省略「发现问题」。图中标出本次不适用的节点和理由。
- **进度与证据**　`make next RUN=任务ID` 查看当前节点、缺项和接续信息。点击节点查看产出、分支、投票与退回原因。只写一条完成日志无法推进主线。按[提交方式](../skills/rsi/SKILL.md#通用研究的提交方式)提交计划和证据，退回后下游结论失效，历史记录保留。旧图可查看，继续旧的手工任务需重新提交计划。
- **会话分工**　主管用 `make next RUN=任务ID` 获取调度指令，宿主按指令新开空白会话或接续原会话。成员用 `make brief RUN=任务ID` 领取本人材料。初次提案互不可见，验收不带开发分数或研究记录。退回修订时保留原优化研究员、改动和失败记录。旧任务若尚未绑定优化研究员，设计或实施前先[指派负责人](../skills/rsi/SKILL.md#成员如何领取材料)。
- **评审与交付**　分组后由成员独立提交，收齐后计票。会话 UUID 仅用于本机区分席位，不能防止同一系统账号伪造环境变量或读取私有状态。验收回执使用脱敏文件校验摘要，原题隔离和回执真实性由执行环境保障。交付需要人工在终端核对并确认，仅提供本地补丁。

### 日志与隐私

- **采集边界**　Codex 按 `CODEX_THREAD_ID` 匹配本地会话，Claude Code 按 `CLAUDE_CODE_SESSION_ID` 匹配配置目录下的 `projects` 日志。主会话采集期间，成员执行调度指令中的 `brief 任务ID --track` 后，运行图按成员显示领取后的工具操作，交卷或分工结束即停止。独立验收不采集成员工具活动。收到轮次结束信号或检测到日志异常即停止，Claude Code 也在下一条用户消息处停止。缺少日志或两个宿主 ID 同时存在时，仅记录显式事件和实验结果。接续研究用 `resume 任务ID` 重新绑定会话。启动时可加 `--no-capture` 关闭采集。
- **节点日志**　点节点查看已核实的发现、下一步、成员提交进度和操作耗时。操作只展示类别、工具及常见项目文件名，不复制搜索词、命令原文和输出正文。启动时可用 `--show-file evaluate.py` 指定允许主会话展示的源码文件名。实验对比显示有效候选相对基线的指标差值，回归失败保留分数但不参与择优。

### 查看与接续

- **访问范围**　需要 Linux 或 macOS、Python 3.9+。每个任务使用独立的本机随机端口，仅监听 `127.0.0.1`。远端使用已授权的端口转发，或打开最近的离线快照。记录默认保存在 `~/.local/state/rsi/<任务ID>/`，遵循 `XDG_STATE_HOME`。链接仅供获授权的查看者使用。
- **接续与关闭**　服务空闲一小时后退出，记录保留。可要求助手重新打开或关闭运行图，也可在本仓库执行 `make board RUN=任务ID` 或 `make stop-board RUN=任务ID`。关闭页面不取消任务。仅讨论方案、明确要求关闭或环境不允许时不启动 Web。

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
- `make report` 打印审阅稿和[原定稿](../docs/design/rsi_technical_design.html)路径。`make export` 从原定稿提取交互图和 SVG 到 `local_data/exports/`，保留已经修改过的导出物。
- [原定稿 Markdown](../docs/design/rsi_technical_design.md) 和 HTML 的校验值见 [SHA256SUMS](../docs/design/SHA256SUMS)。

[全局架构图](drafts/engine/rsi_global_architecture.html) · [交互技术方案](drafts/engine/rsi_technical_design.html) · [在线阅读 Markdown](drafts/engine/rsi_technical_design.md)

交互图请在克隆后用浏览器打开本地 HTML 文件。
