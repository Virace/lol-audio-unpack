"""在 Apple Silicon 上恢复主任务已选定的工作台及原版 full。"""

import base64
import json
import os
import zlib
from pathlib import Path

from release_packages import macos_needs_rust
from release_plan import Plan, download_base
from workbench_package import require
from workbench_releases import pin, validate_lock


def restore(folder: Path, name: str, encoded: str) -> Plan:
    """GitHub 直接读取归档。M2 只接收两份公开记录，按原摘要补取文件。"""
    require(
        Path(name).name == name and name.endswith("-workbench.json"),
        "构建记录文件名无效",
    )
    lock = folder / name
    baseline = folder / "baseline.json"
    if encoded:
        data = json.loads(zlib.decompress(base64.b64decode(encoded, validate=True)))
        folder.mkdir()
        lock.write_text(json.dumps(data["lock"]), encoding="utf-8")
        if "base" in data:
            baseline.write_text(json.dumps(data["base"]), encoding="utf-8")

    record = json.loads(lock.read_bytes())
    validate_lock(record, record["server"], published=True)
    update = record["web"] if baseline.is_file() else ""
    plan = Plan("v" + record["server"], update, folder)
    require(plan.lock == lock, "工作台构建记录与目标版本不符")
    pin(
        lock,
        plan.server,
        locked=lock,
        manifest=None,
        version=record["web"],
        allow_prerelease=record["prerelease"],
    )
    plan.record()
    if update:
        download_base(plan, public=bool(encoded))
    return plan


if __name__ == "__main__":
    current = restore(
        Path("release-input"),
        os.environ["RELEASE_VERSION"],
        os.environ.get("LAU_BUILD_INPUT", ""),
    )
    print(current.tag, "rust" if not current.update and macos_needs_rust() else "ready")
