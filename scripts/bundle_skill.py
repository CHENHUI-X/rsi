"""将通用 Skill 导出为可直接克隆的单次提交，不携带项目历史或用户 Git 配置。"""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills/rsi"


def bundle(output):
    files = json.loads((SKILL / "package.json").read_text(encoding="utf-8"))["files"]
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)

        def git(*args):
            subprocess.run(["git", *args], cwd=work, check=True,
                           env={"PATH": os.environ["PATH"], "HOME": tmp, "GIT_CONFIG_NOSYSTEM": "1"})

        git("init", "-q")
        git("symbolic-ref", "HEAD", "refs/heads/main")
        for name in files:
            source = (SKILL / name).resolve()
            target = work / source.relative_to(SKILL)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        git("add", "--", *files)
        git("-c", "user.name=RSI", "-c", "user.email=rsi@example.invalid",
            "commit", "-qm", "RSI Skill")
        git("bundle", "create", str(output.resolve()), "HEAD", "refs/heads/main")


if __name__ == "__main__":
    path = ROOT / "local_data/exports/git/rsi-skill.bundle"
    bundle(path)
    print(path)
