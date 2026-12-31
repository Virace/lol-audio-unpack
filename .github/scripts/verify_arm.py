"""归档来自本次确认的构建，按白名单检查内容，再交给原发布作业。"""

import hashlib
import json
import os
import re
import runpy
import tarfile
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

MAX_SIZE = 128 * 1024 * 1024
check_archive = runpy.run_path(
    str(Path(__file__).resolve().parents[2] / "tools/freeze/workbench.py")
)["check_archive"]


def validate(payloads: dict[str, bytes], version: str) -> None:
    """普通构建和仅换页面的试包都只接收一个属于本次构建的归档。"""
    folder = Path("release-input")
    (lock,) = folder.glob("*-workbench.json")
    if lock.name != version:
        raise ValueError("Different workbench input")
    prefix = lock.name.removesuffix("-workbench.json")
    if set(payloads) != {f"{prefix}-macos-arm64.tar.gz"}:
        raise ValueError("Wrong macOS package set")
    for name, data in payloads.items():
        with tarfile.open(fileobj=BytesIO(data), mode="r:gz") as package:
            root = name.removesuffix(".tar.gz")
            # 二进制启动器可为 universal2，构建机已用 lipo 验证。脚本按原文核实。
            trial = (folder / "baseline.json").is_file()
            build = check_archive(package, root, parse=json.loads, allow_legacy=trial)
            if (
                build.get("platform") != "macos-arm64"
                or bool(build.get("previous")) != trial
            ):
                raise ValueError("Unexpected macOS build layout")
            (extension,) = (
                member
                for member in package.getmembers()
                if member.isfile()
                and member.name.startswith(root + "/lib/pyvgmstream/_native")
                and member.name.endswith(".so")
            )
            binary = package.extractfile(extension)
            if binary is None or binary.read(8) != bytes.fromhex("cffaedfe0c000001"):
                raise ValueError("Expected a Mach-O arm64 decoder")


def main() -> None:
    """先检查每个文件，再写入新的归集目录。"""
    with ZipFile("macos-arm-release.zip") as archive:
        entries = archive.infolist()
        names = set(archive.namelist())
        files = names - {"source-commit.txt", "SHA256SUMS"}
        if (
            len(names) != len(entries)
            or len(names) != len(files) + 2
            or sum(entry.file_size for entry in entries) > MAX_SIZE
            or any(not re.fullmatch(r"[a-zA-Z0-9_.+-]+", name) for name in files)
        ):
            raise ValueError("Unexpected archive contents")
        if (
            archive.read("source-commit.txt").decode().strip()
            != os.environ["RELEASE_SHA"]
        ):
            raise ValueError("Wrong release commit")
        payloads = {name: archive.read(name) for name in files}
        expected = sorted(
            [hashlib.sha256(data).hexdigest(), name] for name, data in payloads.items()
        )
        manifest = archive.read("SHA256SUMS").decode().splitlines()
        if sorted(line.split() for line in manifest) != expected:
            raise ValueError("Invalid file digest list")
    validate(payloads, os.environ["RELEASE_VERSION"])
    out = Path("verified-arm")
    out.mkdir()
    for digest, name in expected:
        print(f"Verified {name} sha256={digest}")
        (out / name).write_bytes(payloads[name])


if __name__ == "__main__":
    main()
