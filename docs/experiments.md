# 在 Git 项目里跑实验

[返回首页](../README.md) · [实验参数](#实验参数) · [使用指南](usage.md)

## 复现分词实验

以下命令在 RSI 仓库根目录执行。它们会创建一个临时 Git 项目，运行 3 个预先写好的候选方案。无需模型或业务数据。这一步只验证实验和回归检查，不启动多 Agent 评审。

### 1. 建立基线

原版只按单个空格切分。评测集覆盖普通空格、首尾空格、连续空格、制表符和换行。另用一条回归测试保护带连字符的编号。

```bash
project="$(mktemp -d)"
git -C "$project" init -q

cat > "$project/words.py" <<'PY'
import re

def words(text):
    return text.split(" ")
PY

cat > "$project/metric.py" <<'PY'
from words import words

cases = ["red blue", " red blue", "red blue ", "red  blue", "red\tblue", "red\nblue"]
print(sum(words(s) != ["red", "blue"] for s in cases))
PY

cat > "$project/guard.py" <<'PY'
from words import words
assert words("ID-42 blue") == ["ID-42", "blue"]
PY

git -C "$project" add words.py metric.py guard.py
git -C "$project" -c user.name=Demo -c user.email=demo@example.invalid commit -qm baseline
```

### 2. 在同一终端比较三种改法

```bash
make experiment PROJECT="$project" CONFIG=- <<'JSON'
{
  "goal": "减少分词错误，保留带连字符的编号",
  "metric": "errors", "direction": "min", "target": 0,
  "context": "6 条分词样例，1 条编号回归检查",
  "scope": ["words.py"], "budget": 3, "timeout": 3,
  "verify": ["python3", "metric.py"], "guard": ["python3", "guard.py"],
  "ideas": [
    {
      "hypothesis": "去掉首尾空格",
      "edits": [{"path":"words.py", "before":"text.split(\" \")", "after":"text.strip().split(\" \")"}]
    },
    {
      "hypothesis": "按非单词字符切分",
      "edits": [{"path":"words.py", "before":"text.strip().split(\" \")", "after":"re.split(r\"\\W+\", text.strip())"}]
    },
    {
      "hypothesis": "按连续空白切分",
      "edits": [{"path":"words.py", "before":"text.strip().split(\" \")", "after":"text.split()"}]
    }
  ]
}
JSON
```

### 3. 核对结果

![实验结果](images/experiments.png)

原版错 5 条。去掉首尾空格后还错 3 条。第二种改法让错误数降到 0，但把 `ID-42` 拆成 `ID` 和 `42`，回归检查失败。第三种改法从第一种继续，保留完整编号且错误数为 0。命令返回的 `best` 应为 `3`，原项目仍保持基线版本。

## 实验参数

在自己的项目中，把 `PROJECT` 换成目标 Git 仓库的根目录，替换实验计划中的文件、命令和改动。下列命令在 RSI 仓库运行。

```bash
make experiment PROJECT=/绝对路径/项目 CONFIG=实验计划.json
make experiment PROJECT=/绝对路径/项目 RUN=任务ID
make experiment PROJECT=/绝对路径/项目 RUN=任务ID CONFIG=后续提案.json
```

后续提案文件只含 `ideas` 数组。已有研究计划的任务须先通过方案审查，使用原 `RUN`，首次 `CONFIG` 只传 `{}`，后续再传提案。基线、命令和预算沿用计划，退回重试累计消耗预算，修改后重新验收。

- **评测**　使用已提交的 HEAD，已跟踪文件有未提交改动时停止。评测和回归命令用项目内相对路径。每个候选先在副本内重放补丁，测量前后核对提交、差异和候选文件内容。副本不带未跟踪文件、忽略文件和本机虚拟环境。只执行可信的离线命令，副本不能隔离网络、凭据、绝对路径和其他外部副作用。外部数据由项目固定并用 context 标识。实验范围不得包含评分脚本、验收材料或数据。
- **保留条件**　verify 的最后一行输出数字或含 metric 的 JSON 对象。可附加 rsi_feedback 返回最多 240 字的脱敏错误摘要，供下一轮参考并显示在运行图。min 越小越好，max 越大越好。严格优于最佳且通过可选 guard 才保留。guard 以退出码 0 为通过，非零退回候选。启动失败、超时或被信号终止计入执行异常。timeout 按每条命令计秒。候选失败也占 budget，基线不占。只在临时副本试改，输出相对原版的 Git 补丁，不写回项目。
- **选择分支**　候选默认继承最佳，设置 parent 为 0 可从原版对照，也可指定已通过检查的历史实验编号。仅支持 scope 中现有普通文本文件的唯一片段替换。可用 `"combine":true` 授权一次自动组合复测，要求两个独立单项分别优于原版、改动文件不重叠且还有预算。
- **接续与记忆**　命令行跑完所给提案后返回。active 表示仍可继续，助手在 Skill 会话里负责后续提案。目标达成、预算耗尽、基线失败或连续三次执行异常会停止。意外中断后提交空对象可将中断项记为失败并继续队列。下次同项目同目标和口径最多召回三次历史摘要，分数不跨任务沿用。
- **本地记录**　运行目录保留私有状态和补丁，实验摘要位于同一状态根目录的 history 下。目标和假设会展示在运行图中，请脱敏。开发指标达标后仍需独立验收，训练和发布沿用原有审批规则。
