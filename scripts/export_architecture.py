"""从定稿中提取独立架构图，避免维护另一份图源。"""

import hashlib
import json
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
DESIGN = ROOT / "docs/design"
OUTPUT = ROOT / "local_data/exports"
REPORT = "rsi_technical_design"


def read_report(directory=DESIGN):
    """先校验两份定稿，再从已校验的 HTML 读取内容。"""
    entries = (directory / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    if len(entries) != 2:
        raise ValueError("定稿校验清单应仅包含 HTML 和 Markdown")
    contents = {}
    for ext in ("html", "md"):
        name = f"{REPORT}.{ext}"
        data = (directory / name).read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if f"{digest}  {name}" not in entries:
            raise ValueError(f"{name} 与定稿校验清单不符，请检查文件和 Git 差异")
        contents[ext] = data
    return contents["html"].decode("utf-8")


def embedded_json(html, name):
    # 只读取静态 JSON，不执行报告中的 JavaScript。
    _, marker, value = html.partition(f"const {name}=")
    if not marker:
        raise ValueError(f"报告中缺少 {name} 数据")
    return json.JSONDecoder().raw_decode(value.lstrip())[0]


def architecture(report):
    page = embedded_json(report, "full")
    start = page.index("<svg ")
    end = page.index("</svg>", start) + len("</svg>")
    svg = page[start:end]
    if ElementTree.fromstring(svg).get("id") != "system":
        raise ValueError("未找到全链路架构图")
    return {"architecture.html": page, "architecture.svg": svg}


def export(directory=OUTPUT):
    files = architecture(read_report())
    directory.mkdir(parents=True, exist_ok=True)
    # 先检查全部目标，避免一个文件命名冲突时只导出半套。
    pending = {}
    for name, text in files.items():
        path = directory / name
        data = text.encode("utf-8")
        if not path.exists() and not path.is_symlink():
            pending[path] = data
        elif path.is_symlink() or not path.is_file() or path.read_bytes() != data:
            raise FileExistsError(f"保留已有文件，请先核对 {path}")
    for path, data in pending.items():
        with path.open("xb") as stream:
            stream.write(data)
    return [directory / name for name in files]


if __name__ == "__main__":
    try:
        for target in export():
            print(target)
    except (OSError, ValueError, ElementTree.ParseError) as error:
        raise SystemExit(f"导出失败，{error}") from error
