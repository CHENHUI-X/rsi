<h1 align="center"><img src="docs/images/rsi.svg" width="36" height="36" alt=""> RSI 研究蜂群</h1>

<p align="center"><strong>Codex 和 Claude Code 的自主研究 Skill</strong></p>

<p align="center">
  <a href="#快速开始">快速开始</a> ·
  <a href="#研究运行图">运行图</a> ·
  <a href="docs/experiments.md">复现实验</a> ·
  <a href="docs/usage.md">使用指南</a> ·
  <a href="docs/drafts/engine/rsi_technical_design.md">技术方案</a>
</p>

在已有的 Git 项目中，用一句话告诉 RSI 要改进什么、哪些行为必须保留。

```text
$rsi 减少分词错误，最多试 3 种改法。
保留 ID-42 这类编号，不要拆开。
```

多个 Agent 独立分析原因，提出改法。RSI 在 Git 副本中运行项目已有的评测脚本，逐一对比候选方案。只有改动通过回归检查，并且指标优于当前最佳结果，RSI 才会保留它。

![分词实验对比。原版错了 5 条，三个候选分别错了 3、0、0 条。第二个候选未通过回归检查。](docs/images/experiments.png)

**方案 2 和 3 都通过了 6 条分词样例。** 但在单独的回归测试中，方案 2 把 `ID-42` 拆成了两个词。RSI 最终保留了只按空白字符切分的方案 3。[用合成样例复现这次对比 →](docs/experiments.md)

## 快速开始

需要 Linux 或 macOS、Git、GNU Make 和 Python 3.9+。在运行客户端的机器上克隆仓库。

```bash
git clone https://github.com/CHENHUI-X/rsi.git
cd rsi
```

| 客户端 | 安装命令 | 调用方式 |
| --- | --- | --- |
| Codex | `make install-skill` | `$rsi` |
| Claude Code | `make install-claude` | `/rsi` |

安装命令会创建符号链接，请保留仓库目录。之后在这里执行 `git pull --ff-only` 即可更新。[直接克隆、离线安装与卸载](docs/usage.md#安装与更新)

在**目标项目**中新开会话，输入任务。下例使用 Claude Code。

```text
/rsi 分析最近一次评测中的错答。
区分检索遗漏和回答错误，只出报告，不改代码。
```

启动后，助手会返回本机运行图链接、任务 ID 和离线快照路径。可以先给目标，再根据提示补充数据位置或评测命令。

**先试用，无需模型。** 在 RSI 仓库执行 `make demo`，打开终端打印的 `overview.html`。这个[回复优化示例](docs/reply_optimization.md)用合成订单演示从发现问题到人工审批的全过程。

## 研究运行图

![RSI 运行图。左侧显示研究流程，右侧列出所选节点的实验结果和退回原因。](docs/images/run_graph.png)

图中是上面分词实验的运行记录。**对照实验已完成，下一步是实验审查。** 点击任意节点，可查看分工、操作和提交结果。示例使用模拟评审成员，实验分数由脚本实测。

| 你的目标 | RSI 如何处理 | 交付物 |
| --- | --- | --- |
| 查明原因 | 研究员独立提出假设，交叉检查反例，再由独立成员复验 | 结论、依据和仍未排除的原因 |
| 比较改法 | 固定基线、评测命令和预算，逐个验证候选，检查已有能力是否退化 | 实验记录、指标变化和淘汰原因 |
| 交付改动 | 锁定候选，用研究组未见的数据验收，再由你审批 | 本地 Git 补丁 |

完整评审需要客户端支持独立子会话。开启自动采集后，运行图会记录工具操作。只有提交相应证据，流程才会推进。关闭页面不影响任务，退出会话后 Agent 会停止提出新方案。

## 文档

- [使用指南](docs/usage.md) · 安装、查看日志、接续任务、打包与开发
- [Git 项目实验](docs/experiments.md) · 可运行示例、评测命令、回归检查和预算
- [回复优化工作台](docs/reply_optimization.md) · 接入历史回复、配置离线模型、盲评和审批
- [架构与技术方案](docs/drafts/engine/rsi_technical_design.md) · 研究引擎、研究蜂群与子任务
- [开发规则](AGENTS.md) · 在仓库根目录运行 `make help` 查看命令，`make check` 执行离线检查

**运行前请确认评测脚本可信。** Git 副本隔离文件改动，脚本仍可访问本机资源和网络。RSI 不会自动把补丁写回原项目或发布到生产环境。
