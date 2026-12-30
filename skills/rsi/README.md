# RSI 自主研究 Skill

在已有 Git 项目中提出研究目标。Codex 或 Claude Code 查看项目、提出改法。RSI 在独立副本里执行离线评测，保存实验结果和补丁，并提供本机 Web 运行图。

## 安装

在客户端所在的 Linux 或 macOS 环境准备 Git、GNU Make 和 Python 3.9+（macOS 可通过 `xcode-select --install` 安装）。每个客户端选一种方式安装，所有项目共享。

| 客户端 | 默认安装位置 | 调用方式 |
| --- | --- | --- |
| Codex | `~/.agents/skills/rsi` | `$rsi 研究目标` |
| Claude Code | `~/.claude/skills/rsi` | `/rsi 研究目标` |

**npm 安装包** 需要 Node.js 18+ 和 npm 7+。在下载目录执行相应命令。

```bash
# Codex
npx ./rsi-research-skill-0.3.1.tgz install
# Claude Code
npx ./rsi-research-skill-0.3.1.tgz install --claude
```

将 `install` 换成 `status`、`update` 或 `uninstall` 可查看、升级或卸载。Claude Code 操作保留末尾的 `--claude`，支持自定义 `CLAUDE_CONFIG_DIR`。升级时使用新包。安装器保留手工安装和本地改动，卸载保留研究记录。

**Git 离线包** 可直接克隆。若已有完整 RSI 源码，在仓库中用 `make install-skill` 或 `make install-claude` 链接源码即可。

```bash
# Codex
git clone ./rsi-skill.bundle ~/.agents/skills/rsi
# Claude Code
git clone ./rsi-skill.bundle ~/.claude/skills/rsi
```

## 使用

在目标项目打开新会话，例如在 Claude Code 输入以下内容。

```text
/rsi 分析最近的分词错误，最多比较三个改法，保持带连字符的编号完整。只做离线实验。
```

- 运行图仅监听本机回环地址。自动采集需要客户端提供当前会话 ID 和可读的本地日志。实验历史默认保存在 `~/.local/state/rsi`。任务名、假设和共享建议中请勿写入敏感信息。
- 仅使用可信的离线命令。Git 副本不隔离网络、凭据或外部路径。
- 自动对照需要项目已有可复测的数值指标。开发指标达标后仍需独立验收。训练和发布须另行授权。

## 回复优化与审批

两种安装包都内置回复优化引擎和审批工作台。用合成数据检查安装，无需连接模型或业务系统。

```bash
# Claude Code 改用 ~/.claude/skills/rsi
cd ~/.agents/skills/rsi
make demo
make web
```

打开 http://127.0.0.1:8765/ 查看实验结果并处理审批。共享机器先设置环境变量 `RSI_WEB_TOKEN`。真实任务需指定业务项目、数据和获准的离线程序。审批通过后只生成离线交付文件。

默认在 `~/.local/state/rsi/engine/` 保存任务和导出图。设置了绝对路径 `XDG_STATE_HOME` 时改用其下的 `rsi/engine/`。同一用户的两个客户端共用这些记录。
