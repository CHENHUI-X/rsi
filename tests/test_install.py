"""检查 Skill 安装入口和 npm 安装器，全部写入临时目录，不触碰用户配置。"""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills/rsi"
CLEAN_ENV = {"MAKEFLAGS", "MFLAGS", "MAKELEVEL", "CLAUDE_CONFIG_DIR", "CODEX_HOME", "XDG_STATE_HOME"}
sys.path.insert(0, str(ROOT / "scripts"))
import bundle_skill  # noqa: E402


def environment(**extra):
    env = {k: v for k, v in os.environ.items() if k not in CLEAN_ENV}
    env.update(extra)
    return env


def run(command, env):
    result = subprocess.run(command, cwd=ROOT, env=env, text=True, capture_output=True)
    output = result.stdout + result.stderr
    if result.returncode:
        raise AssertionError(f"{' '.join(command)} 失败（{result.returncode}）：\n{output}")
    return output


def expect_failure(command, env, message):
    result = subprocess.run(command, cwd=ROOT, env=env, text=True, capture_output=True)
    output = result.stdout + result.stderr
    if not result.returncode or message not in output:
        raise AssertionError(f"{' '.join(command)} 应失败并提示「{message}」：\n{output}")


def check_make_install(work):
    config = work / "claude config"
    env = environment(CLAUDE_CONFIG_DIR=str(config))
    run(["make", "-s", "install-claude"], env)
    link = config / "skills/rsi"
    assert link.is_symlink() and link.resolve() == SKILL.resolve(), f"Claude 链接不正确：{link}"
    assert (link / "SKILL.md").is_file()
    run(["make", "-s", "install-claude"], env)

    conflict = work / "conflict"
    (conflict / "skills/rsi").mkdir(parents=True)
    expect_failure(["make", "-s", "install-claude"], environment(CLAUDE_CONFIG_DIR=str(conflict)), "未覆盖")

    home, codex = work / "home", work / "codex"
    env = environment(HOME=str(home), CODEX_HOME=str(codex))
    run(["make", "-s", "install-skill"], env)
    link = codex / "skills/rsi"
    assert link.is_symlink() and link.resolve() == SKILL.resolve(), f"Codex 链接不正确：{link}"
    assert (link / "SKILL.md").is_file()

    other_home = work / "other-home"
    (other_home / ".agents/skills/rsi").mkdir(parents=True)
    env = environment(HOME=str(other_home), CODEX_HOME=str(work / "other-codex"))
    expect_failure(["make", "-s", "install-skill"], env, "已有用户级 RSI")

    repo_home = work / "repo-home"
    (repo_home / ".agents/skills").mkdir(parents=True)
    (repo_home / ".agents/skills/rsi").symlink_to(ROOT)
    env = environment(HOME=str(repo_home), CODEX_HOME=str(work / "repo-codex"))
    output = run(["make", "-s", "install-skill"], env)
    assert "无需重复安装" in output, output


def check_node_installer(work):
    node = shutil.which("node")
    if not node:
        print("跳过 npm 安装器检查：未找到 node")
        return
    version = subprocess.run([node, "--version"], text=True, capture_output=True).stdout.strip()
    if int(version.lstrip("v").split(".")[0]) < 18:
        print(f"跳过 npm 安装器检查：Node.js 版本过低（{version}）")
        return

    package = work / "package"
    bundle_skill.stage(package, npm=True)
    manifest = json.loads((package / "package.json").read_text(encoding="utf-8"))
    assert {"linux", "darwin"} <= set(manifest["os"]), manifest["os"]
    installer = str(package / "scripts/install.cjs")

    config = work / "npm config"
    env = environment(CLAUDE_CONFIG_DIR=str(config), HOME=str(work / "npm-home"))
    run([node, installer, "install", "--claude"], env)
    target = config / "skills/rsi"
    assert (target / "SKILL.md").is_file()
    record = json.loads((target / ".rsi-install.json").read_text(encoding="utf-8"))
    assert record["version"] == manifest["version"]
    assert manifest["version"] in run([node, installer, "status", "--claude"], env)
    run([node, installer, "install", "--claude"], env)
    run([node, installer, "update", "--claude"], env)
    run([node, installer, "uninstall", "--claude"], env)
    assert not target.exists()

    conflict_config = work / "npm conflict"
    (conflict_config / "skills").mkdir(parents=True)
    (conflict_config / "skills/rsi").symlink_to(SKILL)
    expect_failure([node, installer, "install", "--claude"],
                   environment(CLAUDE_CONFIG_DIR=str(conflict_config), HOME=str(work / "npm-home")),
                   "已存在其他安装")

    home, codex = work / "npm-home-codex", work / "npm-codex"
    env = environment(HOME=str(home), CODEX_HOME=str(codex))
    run([node, installer, "install"], env)
    target = home / ".agents/skills/rsi"
    assert (target / "SKILL.md").is_file()
    run([node, installer, "uninstall"], env)
    assert not target.exists()


def main():
    with tempfile.TemporaryDirectory(prefix="rsi install ") as tmp:
        work = Path(tmp)
        check_make_install(work)
        check_node_installer(work)
    print("安装检查通过")


if __name__ == "__main__":
    main()
