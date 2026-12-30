"""在项目 HEAD 的独立副本上测量。宿主 Agent 交付假设和改动，引擎维护可复验的实验历史。"""

import argparse
from contextlib import contextmanager, redirect_stdout
from datetime import datetime
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import board


def require(ok, message):
    if not ok:
        raise ValueError(message)


def label(value):
    return isinstance(value, str) and 0 < len(value.strip()) <= 240


def number(value):
    return type(value) in (int, float) and abs(value) <= sys.float_info.max and math.isfinite(value)


def validate(plan):
    for key in ("goal", "metric", "context"):
        require(label(plan.get(key)), f"请提供简短的 {key}")
    require(plan.get("direction") in ("min", "max"), "direction 应为 min 或 max")
    require(number(plan.get("target")), "target 须为有限数字")
    for key in ("budget", "timeout"):
        require(type(plan.get(key)) is int and plan[key] > 0, f"{key} 须为正整数")
    for key in ("verify", "guard", "scope"):
        if key == "guard" and key not in plan:
            continue
        items = plan.get(key)
        require(isinstance(items, list) and items and all(label(v) for v in items),
                f"{key} 应为非空字符串数组")
    for name in plan["scope"]:
        path = Path(name)
        require(not path.is_absolute() and path.as_posix() == name and path.parts
                and not set(path.parts).intersection({".git", ".."}), "scope 只接受项目内的相对文件路径")
        for command in (plan["verify"], plan.get("guard", [])):
            require(not any(Path(arg) == path for arg in command), "不得修改评测入口")
    require(type(plan.get("combine", False)) is bool, "combine 应为布尔值")
    extra = set(plan) - {"goal", "metric", "context", "direction", "target", "budget",
                         "timeout", "verify", "guard", "scope", "combine"}
    require(not extra, f"未知配置项 {sorted(extra)}")


def git(cwd, *args):
    result = subprocess.run(["git", "-c", "core.hooksPath=/dev/null", *args], cwd=cwd,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120,
                            env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")})
    require(not result.returncode, f"git {args[0]} 失败，请核对仓库、提交及补丁")
    return result.stdout


def revision(root):
    require(not git(root, "rev-parse", "--show-prefix").strip(), "PROJECT 应为 Git 项目根目录")
    require(not git(root, "status", "--porcelain", "--untracked-files=no"),
            "已跟踪文件存在改动，请先核对基线。未修改工作区")
    return git(root, "rev-parse", "--verify", "HEAD").decode().strip()


def change(root, scope, edits):
    require(isinstance(edits, list) and edits, "实验须提供 edits")
    for edit in edits:
        require(isinstance(edit, dict) and set(edit) == {"path", "before", "after"}, "改动字段不完整")
        name, before, after = edit["path"], edit["before"], edit["after"]
        require(name in scope, "超出允许修改的文件范围")
        path = root / name
        require(path.resolve() == path and path.is_file(), "只支持已跟踪的普通文件")
        require(isinstance(before, str) and before and isinstance(after, str) and before != after,
                "请提供不同的原文和新文本")
        data = path.read_bytes()
        require(data.count(before.encode()) == 1, "原文须在所选父版本中唯一匹配")
        path.write_bytes(data.replace(before.encode(), after.encode()))


class CommandFailed(ValueError):
    """命令执行完毕且返回非零。启动失败和超时另计。"""


def environment(project, work):
    # 外层 make 的参数会覆盖被测项目的 ?= 默认值，尤其是 PROJECT 和 CONFIG。
    outer = set(("MAKEFLAGS MFLAGS MAKELEVEL MAKEOVERRIDES TASK COMMENT ADVICE COVERAGE PROJECT DATA "
                 "PROMPT TOOLS HOLDOUT CONFIG DAY SOURCE WAIT_SECONDS RUN ACTION ROUTE STUDIES POLICY "
                 "WEB_PORT RSI_BOARD OLDPWD").split())
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") and k not in outer}
    if "PYTHONPATH" in env:
        paths = []
        for item in env["PYTHONPATH"].split(os.pathsep):
            path = Path(item)
            if path.is_absolute() and path.resolve().is_relative_to(project):
                item = str(work / path.resolve().relative_to(project))
            paths.append(item)
        env["PYTHONPATH"] = os.pathsep.join(paths)
    return dict(env, PWD=str(work), PYTHONDONTWRITEBYTECODE="1")


def measure(root, env, command, timeout, metric=None):
    # 不向运行图或实验记忆复制命令输出。超时一并终止本次命令的子进程。
    with tempfile.TemporaryFile() as output:
        with subprocess.Popen(command, cwd=root, stdin=subprocess.DEVNULL, stdout=output,
                              stderr=subprocess.DEVNULL, start_new_session=True,
                              env=env) as proc:
            try:
                code = proc.wait(timeout=timeout)
            except (subprocess.TimeoutExpired, KeyboardInterrupt):
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                raise
        require(code >= 0, f"命令被信号 {-code} 终止")
        if code:
            raise CommandFailed(f"命令退出码 {code}")
        if metric is None:
            return
        offset = max(0, output.tell() - 65536)
        output.seek(offset)
        if offset:
            output.readline()
        lines = output.read().rstrip().splitlines()
        require(lines, "未输出指标")
        try:
            value = json.loads(lines[-1])
        except (UnicodeError, ValueError):
            raise ValueError("最后一行须为数字或 JSON") from None
        feedback = ""
        if isinstance(value, dict):
            feedback = value.get("rsi_feedback", "")
            require(feedback == "" or label(feedback), "rsi_feedback 须为简短的脱敏摘要")
            value = value.get(metric)
        require(number(value), "指标缺失或非有限数字")
        return value, feedback


def event(node, status, note, source=None):
    return dict(node=node, status=status, note=note, source=source, actor="实验引擎",
                time=datetime.now().astimezone().isoformat(timespec="seconds"))


@contextmanager
def locked(folder):
    # 和运行图的采集器共用短锁，执行实验时页面仍能刷新。
    with (folder / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = board.load_state(folder)
        yield state


def publish(folder, exp, *events):
    with locked(folder) as state:
        require(not state.get("engine") and not state["run"].get("finished"), "研究已结束或已绑定")
        state["experiment"] = exp
        run = state["run"]
        if state.get("study"):
            board.gov.observe_experiment(state, events)
        else:
            run["events"].extend(events)
        plan = exp["plan"]
        run["experiment"] = {k: plan[k] for k in ("metric", "target", "direction", "budget")}
        run["experiment"].update(best=exp["best"], trials=exp["trials"], status=exp["status"])
        if exp["pending"]:
            run["experiment"]["pending"] = {k: exp["pending"][k] for k in ("id", "hypothesis")}
        board.persist(folder, state)


def recall(root, project, key, match):
    # 只召回相同项目、目标、指标和数据口径下的摘要。旧分数不参与本次排序。
    path = root / "history" / hashlib.sha256(str(project).encode()).hexdigest()
    history = []
    if path.is_dir():
        for item in sorted(path.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
            if item.stem != key:
                record = board.read(item)
                if record["match"] == match:
                    history.append(record)
                    if len(history) == 3:
                        break
    return path / (key + ".json"), history


def checkpoint(folder, exp, *events):
    publish(folder, exp, *events)
    path = Path(exp["memory"])
    path.parent.mkdir(exist_ok=True, parents=True)
    board.write(path, board.dump(dict(run=folder.name, commit=exp["commit"], match=exp["match"],
                                     trials=exp["trials"], best=exp["best"])))


def decide(exp, row):
    plan, trials = exp["plan"], exp["trials"]
    index = row["id"]
    sign = 1 if plan["direction"] == "max" else -1
    if row["result"] == "measured":
        if not index:
            row.update(result="baseline", reason="记录基线")
            exp["best"] = 0
        elif sign * (row["score"] - trials[exp["best"]]["score"]) > 0:
            row.update(result="keep", reason="优于当前最佳")
            exp["best"] = index
        else:
            row.update(result="discard", reason="未超过当前最佳，保留原版本")
    trials.append(row)
    exp["pending"] = None
    if exp["best"] is None:
        exp["status"] = "baseline_failed"
    elif sign * (trials[exp["best"]]["score"] - plan["target"]) >= 0:
        exp["status"] = "target_reached"
    elif len(trials) >= 3 and all(r["result"] == "error" for r in trials[-3:]):
        exp["status"] = "errors"
    elif index >= plan["budget"]:
        exp["status"] = "budget_exhausted"
    else:
        exp["status"] = "active"


def complete(folder, exp, row):
    decide(exp, row)
    message = f"#{row['id']}　{row['reason']}"
    if row.get("score") is not None:
        message += f" · {exp['plan']['metric']} {row['score']}"
    outcome = {"error": "failed", "guard_failed": "returned"}.get(row["result"], "done")
    best = exp["best"]
    if best is not None:
        message += f" · 当前最佳 #{best}"
    status = exp["status"]
    next_step = {
        "baseline_failed": "基线未通过，检查评测命令后重新建任务",
        "budget_exhausted": "已用完实验预算，未达目标",
        "errors": "连续三次执行失败，停止实验",
        "target_reached": "开发指标达标，仍需独立验收",
        "active": "结合剩余问题选择下一个假设",
    }[status]
    if status == "active" and row["result"] in ("error", "discard", "guard_failed"):
        next_step = "分析失败原因，从保留版本换一种改法"
    exp["next"] = next_step
    result = "waiting" if status == "active" and not exp["queue"] else "done"
    if status in ("errors", "baseline_failed"):
        result = "failed"
    measured = event("lab", outcome, message)
    measured["test"] = {k: row[k] for k in ("hypothesis", "feedback") if k in row}
    checkpoint(folder, exp, measured, event("pool", "done", message, "lab"),
               event("decide", result, next_step, "pool"))


def combination(exp):
    """只追加一轮互补实验，两个单项要分别胜过原版，组合结果重新测量。"""
    if not exp["plan"].get("combine") or exp.get("combined") or not exp["best"]:
        return None
    best = exp["trials"][exp["best"]]
    if best["parent"] != 0:
        return None
    sign = 1 if exp["plan"]["direction"] == "max" else -1
    baseline = exp["trials"][0]["score"]
    paths = {e["path"] for e in exp["edits"][str(best["id"])]}
    eligible = []
    for other in exp["trials"][1:]:
        if other["parent"] != 0 or other["result"] not in ("keep", "discard"):
            continue
        edits = exp["edits"][str(other["id"])]
        if sign * (other["score"] - baseline) > 0 and paths.isdisjoint(e["path"] for e in edits):
            eligible.append(other)
    if eligible:
        other = max(eligible, key=lambda t: sign * t["score"])
        exp["combined"] = True
        return dict(hypothesis=f"验证 #{best['id']} 和 #{other['id']} 的改动能否同时获益",
                    parent=best["id"], edits=exp["edits"][str(other["id"])])


def checked_patch(folder, exp, index):
    path = folder / f"{exp.get('prefix', '')}{index}.patch"
    require(hashlib.sha256(path.read_bytes()).hexdigest() == exp["trials"][index]["digest"],
            "补丁与测量记录不一致")
    return path


def snapshot(work, scope):
    patch = git(work, "diff", "--binary", "--no-color", "--no-ext-diff", "--no-textconv",
                "--src-prefix=a/", "--dst-prefix=b/", "HEAD", "--")
    # Git 可能规范化换行符。额外比对实际参与实验的文件内容。
    return patch, [hashlib.sha256((work / name).read_bytes()).digest() for name in scope]


def trial(folder, exp, idea):
    plan = exp["plan"]
    index = len(exp["trials"])
    parent = idea.get("parent", exp["best"])
    row = dict(id=index, parent=parent, hypothesis=idea["hypothesis"], score=None, result="error")
    if index:
        exp["edits"][str(index)] = idea["edits"]
    exp["pending"] = row
    if index:
        publish(folder, exp, event("optimize", "running", f"#{index}　{row['hypothesis']}"))
    else:
        publish(folder, exp, event("mem", "done", f"找到 {len(exp['recalled'])} 次同条件历史实验，仅供参考"),
                event("engine", "done", "已固定项目提交、评测命令和预算"))
    stage = "准备实验"
    try:
        with tempfile.TemporaryDirectory(prefix="rsi-project-") as tmp:
            work = Path(tmp).resolve()
            git(work, "clone", "--shared", "--no-checkout", "--", exp["project"], ".")
            git(work, "checkout", "--detach", exp["commit"])
            if index:
                require(parent < index and exp["trials"][parent]["result"] in
                        ("baseline", "keep", "discard"), "父版本不存在或未通过检查")
                if parent:
                    git(work, "apply", str(checked_patch(folder, exp, parent)))
                change(work, plan["scope"], idea["edits"])
            env = environment(exp["project"], work)
            patch, hashes = snapshot(work, plan["scope"])

            def check_work(message):
                require(git(work, "rev-parse", "HEAD").decode().strip() == exp["commit"]
                        and snapshot(work, plan["scope"]) == (patch, hashes), message)

            require(index or not patch, "基线副本与提交不一致")
            if index:
                require(patch, "候选与原版相同")
                digest = hashlib.sha256(patch).hexdigest()
                require(not any(t.get("digest") == digest and t["result"] != "error"
                                for t in exp["trials"]), "候选重复")
                row["digest"] = digest
                path = folder / f"{exp.get('prefix', '')}{index}.patch"
                path.write_bytes(patch)
                git(work, "restore", "--source=HEAD", "--worktree", "--",
                    *[":(literal)" + name for name in plan["scope"]])
                git(work, "apply", str(path))
                check_work("补丁重放与候选内容不一致")
                publish(folder, exp, event("optimize", "done", f"#{index} 从 #{parent} 修改", "decide"))
            publish(folder, exp, event("lab", "running", f"正在测量 #{index}",
                                       "optimize" if index else "engine"))
            stage = "评测"
            row["score"], feedback = measure(work, env, plan["verify"], plan["timeout"], plan["metric"])
            stage = "一致性检查"
            check_work("测量期间已跟踪文件发生变化")
            if feedback:
                row["feedback"] = feedback
            if plan.get("guard"):
                stage = "回归检查"
                measure(work, env, plan["guard"], plan["timeout"])
                stage = "一致性检查"
                check_work("测量期间已跟踪文件发生变化")
            row["result"] = "measured"
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        detail = str(exc) if isinstance(exc, ValueError) else (
            "超时" if isinstance(exc, subprocess.TimeoutExpired) else "命令或文件不可用")
        if stage == "回归检查" and isinstance(exc, CommandFailed):
            row["result"] = "guard_failed"
        row["reason"] = f"{stage}失败，{detail}"
        if stage == "准备实验" and index:
            publish(folder, exp, event("optimize", "failed", row["reason"]))
    complete(folder, exp, row)


def run(folder, project, payload):
    with locked(folder) as state:
        require(not state.get("engine"), "该图已关联回复优化任务")
        exp = state.get("experiment")
        finished = state["run"].get("finished")
    if exp:
        require(str(project) == exp["project"], "任务属于另一个项目")
    if payload is not None:
        require(not finished and isinstance(payload, dict), "任务已结束或输入格式错误")
        payload = payload.copy()
        ideas = payload.pop("ideas", [])
        require(isinstance(ideas, list), "ideas 应为数组")
        for idea in ideas:
            require(isinstance(idea, dict) and label(idea.get("hypothesis")) and idea.get("edits")
                    and not set(idea) - {"hypothesis", "edits", "parent"}, "请提供假设与改动")
            if "parent" in idea:
                require(type(idea["parent"]) is int and idea["parent"] >= 0, "父版本编号无效")
    study = state.get("study")
    if study and board.contexts.participant(state):
        require(board.contexts.optimizer(study) and board.gov.current(study) in ("optimize", "lab"),
                "此会话没有实验权限")
    if payload is not None and study:
        require(board.contexts.optimizer(study), "仅已指派的优化研究员可执行实验")
        require(board.gov.current(study) in ("optimize","lab"), "当前节点不能执行实验")
        require(str(project) == state["project"], "与计划项目不符")
        board.gov.validate_evidence(state)
        approved = study["plan"]
        require(not payload, "已审核的实验只接受 ideas")
        if not exp:
            payload = approved["experiment"].copy()
            payload["budget"] -= study["spent"]
            require(payload["budget"] > 0, "实验预算已用完，请重新规划并审查")
    if not exp:
        require(payload, "首次实验需要计划")
        validate(payload)
    if payload is not None:
        plan = exp["plan"] if exp else payload
        for arg in plan["verify"] + plan.get("guard", []):
            require(str(project) not in arg, "评测和回归命令请用副本内相对路径，不能指向原项目")
    if not exp:
        match = {k: payload.get(k) for k in ("goal", "metric", "direction", "context", "verify", "guard", "scope")}
        match = hashlib.sha256(json.dumps(match, sort_keys=True).encode()).hexdigest()
        memory, matching = recall(folder.parent, project, folder.name, match)
        commit = revision(project)
        if study:
            require(commit == approved["baseline"], "基线已改变，请重新规划")
        for name in payload["scope"]:
            path = project / name
            require(path.resolve() == path and path.is_file()
                    and git(project, "ls-files", "-z", "--", ":(literal)" + name) == os.fsencode(name) + b"\0",
                    "scope 必须为已跟踪的普通文件")
        exp = dict(plan=payload, commit=commit, project=str(project), queue=ideas,
                   status="active", trials=[], edits={}, pending=None, best=None, memory=str(memory), match=match,
                   recalled=matching)
        if study:
            exp.update(offset=study["spent"], prefix=f"r{study['revision']}_{len(state.get('experiments', []))}_")
        trial(folder, exp, {"hypothesis": "原始版本"})
    elif payload is not None:
        require(not payload, "续跑只接受 ideas，不能修改测量条件或预算")
        require(exp["status"] == "active", "实验已停止")
        require(revision(project) == exp["commit"], "项目 HEAD 已变化，须重新测量基线")
        if exp["best"]:
            checked_patch(folder, exp, exp["best"])
        if exp["pending"]:
            row = exp["pending"]
            row.update(result="error", reason="上次实验中断，未采纳")
            publish(folder, exp, event("optimize", "failed", row["reason"]))
            complete(folder, exp, row)
        exp["queue"].extend(ideas)
    if payload is not None:
        while exp["status"] == "active":
            idea = exp["queue"].pop(0) if exp["queue"] else combination(exp)
            if not idea:
                break
            trial(folder, exp, idea)
    result = {k: exp.get(k) for k in ("status", "commit", "trials", "best", "next", "pending", "recalled")}
    result.update(run=folder.name, remaining=exp["plan"]["budget"] - max(0, len(exp["trials"]) - 1),
                  metric=exp["plan"]["metric"], direction=exp["plan"]["direction"], target=exp["plan"]["target"])
    if exp["best"]:
        result["patch"] = str(checked_patch(folder, exp, exp["best"]))
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", type=Path, default=Path.cwd())
    parser.add_argument("--run")
    parser.add_argument("--input", help="JSON 计划或后续想法，- 从标准输入读取")
    args = parser.parse_args()
    os.umask(0o077)
    project = args.project.resolve()
    payload = None
    if args.input:
        payload = json.load(sys.stdin) if args.input == "-" else board.read(Path(args.input))
        require(isinstance(payload, dict), "请提供 JSON 对象")
    key = args.run
    if not key:
        require(payload, "请提供计划或任务 ID")
        validate({k: v for k, v in payload.items() if k != "ideas"})
        revision(project)
        with redirect_stdout(sys.stderr):
            key = board.main(["start", "--", payload["goal"]])
    folder = board.state_root() / key
    require(re.fullmatch("[0-9a-f]{16}", key) and folder.is_dir(), "任务不存在")
    with (folder / "experiment.lock").open("a") as lock:
        if payload is not None:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError("该任务正在运行") from None
        result = run(folder, project, payload)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(bool(args.input) and result["status"] in ("baseline_failed", "errors"))


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit("实验中断，未采纳本轮结果")
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
