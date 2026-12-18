"""从仓库根运行日常质量检查。发布前还要用真实资源复核受影响的操作。"""

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"


def review_size(directory: Path, suffixes: set[str]) -> None:
    """提示审查职责，保留对声明表、纯组件等内聚模块的判断空间。"""
    for path in sorted(directory.rglob("*")):
        if path.suffix not in suffixes:
            continue
        count = len(path.read_text(encoding="utf-8").splitlines())
        if count > 400:
            print(f"复核职责  {path.relative_to(ROOT)}  {count} 行", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python-only", action="store_true", help="仅检查 Python")
    args = parser.parse_args()
    review_size(ROOT / "lol_audio_unpack", {".py"})
    if not args.python_only:
        review_size(FRONTEND / "src", {".js", ".jsx", ".ts", ".tsx"})
    sources = ["lol_audio_unpack", "tests", "tools"]
    checks = [
        ["ruff", "check", "--no-cache", *sources],
        ["ruff", "format", "--check", "--no-cache", *sources],
        [sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-v"],
    ]
    if not args.python_only:
        checks.append(["npm", "--prefix", str(FRONTEND), "run", "check"])
    for command, *options in checks:
        executable = shutil.which(command)
        if not executable:
            parser.error(f"请先安装 {command} 并将它加入 PATH")
        result = subprocess.run([executable, *options], cwd=ROOT, check=False)
        if result.returncode:
            return result.returncode
    return 0


if __name__ == "__main__":
    sys.exit(main())
