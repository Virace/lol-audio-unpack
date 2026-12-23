"""归档来自本次确认的构建，按白名单检查内容，再交给原发布作业。"""

import hashlib
import os
import re
import tarfile
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

MAX_SIZE = 128 * 1024 * 1024


def validate(payloads: dict[str, bytes], version: str) -> None:
    """只换工作台时收一个 full，其他情况同时收 cli 和 full。"""
    folder = Path("release-input")
    (lock,) = folder.glob("*-workbench.json")
    if lock.name != version:
        raise ValueError("Different workbench input")
    prefix = lock.name.removesuffix("-workbench.json")
    variants = ["full"] if (folder / "baseline.json").exists() else ["cli", "full"]
    if set(payloads) != {
        f"{prefix}-macos-arm64-{variant}.tar.gz" for variant in variants
    }:
        raise ValueError("Wrong macOS package set")
    for name, data in payloads.items():
        with tarfile.open(fileobj=BytesIO(data), mode="r:gz") as package:
            root = name.removesuffix(".tar.gz")
            # 启动器可为 universal2，构建机已用 lipo 验证。解码扩展必须是原生 arm64。
            if not package.getmember(root + "/lau").isfile():
                raise ValueError("Missing macOS launcher")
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
