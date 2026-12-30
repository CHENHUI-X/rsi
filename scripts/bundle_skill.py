"""从同一份运行文件清单构建 npm 安装包和无项目历史的 Git 快照。"""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills/rsi"


def stage(work, *, npm=False):
    """只复制清单中的文件。引擎和示例适配器直接取自源码，避免维护两份实现。"""
    files = json.loads((SKILL / "package.json").read_text(encoding="utf-8"))["files"]
    if npm:
        files.extend(["package.json", "README.md", "scripts/install.cjs"])
    for name in files:
        adapter = name in ("configs/local_chat.json", "scripts/local_chat.py")
        base = ROOT if name.startswith("src/rsi/") or adapter else SKILL
        source = base / name
        if Path(name).is_absolute() or source.resolve() != source or not source.is_file():
            raise ValueError(f"缺失或非法的分发文件 {name}")
        target = work / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    return files


def pack(directory):
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        stage(Path(tmp), npm=True)
        subprocess.run(
            ["npm", "pack", "--offline", "--ignore-scripts", "--pack-destination", str(directory.resolve())],
            cwd=tmp, check=True,
        )


def bundle(output):
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        files = stage(work)

        def git(*args):
            subprocess.run(["git", *args], cwd=work, check=True,
                           env={"PATH": os.environ["PATH"], "HOME": tmp, "GIT_CONFIG_NOSYSTEM": "1"})

        git("init", "-q")
        git("symbolic-ref", "HEAD", "refs/heads/main")
        git("add", "--", *files)
        git("-c", "user.name=RSI", "-c", "user.email=rsi@example.invalid",
            "commit", "-qm", "RSI Skill")
        git("bundle", "create", str(output.resolve()), "HEAD", "refs/heads/main")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--npm", action="store_true", help="构建 npm 安装包")
    exports = ROOT / "local_data/exports"
    if parser.parse_args().npm:
        pack(exports / "npm")
    else:
        path = exports / "git/rsi-skill.bundle"
        bundle(path)
        print(path)
