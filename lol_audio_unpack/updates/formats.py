"""构建端和便携程序共用的版本顺序、附件命名和严格 JSON 解析。"""

import json
import re
from hashlib import file_digest
from pathlib import Path

PLATFORMS = ("win-amd64", "linux-x86_64", "macos-arm64")
_NUMBER = r"(0|[1-9][0-9]*)"
_VERSION = re.compile(
    rf"{_NUMBER}\.{_NUMBER}\.{_NUMBER}(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
)


def require(condition, message: str) -> None:
    if not condition:
        raise ValueError(message)


def version_order(version: str) -> tuple:
    """支持三段版本和预发布标识。数字按整数比，同版正式版排在预发布之后。"""
    match = (
        _VERSION.fullmatch(version)
        if isinstance(version, str) and len(version) <= 100
        else None
    )
    if not match:
        raise ValueError(f"不支持的版本 {version!r}")
    major, minor, patch, pre = match.groups()
    parts = []
    for part in pre.split(".") if pre else ():
        if part.isdigit():
            require(
                len(part) == 1 or not part.startswith("0"), "预发布序号不能有前导零"
            )
            parts.append((0, int(part)))
        else:
            parts.append((1, part))
    return int(major), int(minor), int(patch), not pre, parts


def parse_manifest(data: bytes) -> dict:
    def unique(pairs):
        obj = dict(pairs)
        require(len(obj) == len(pairs), "清单包含重复的键")
        return obj

    result = json.loads(data, object_pairs_hook=unique)
    require(isinstance(result, dict), "清单必须是 JSON 对象")
    return result


def prefix(server: str, update: str = "") -> str:
    return f"lol-audio-unpack-{server}" + (f"-web-{update}" if update else "")


def filename(server: str, system: str, variant: str, update: str = "") -> str:
    """常规包只按 Server 命名，同版新 Web 只允许新增独立的 full。"""
    require(not update or variant == "full", "只更新工作台时不能构建 CLI")
    suffix = ".zip" if system.startswith("win") else ".tar.gz"
    return f"{prefix(server, update)}-{system}-{variant}{suffix}"


def checksum(path: Path) -> str:
    with path.open("rb") as source:
        return file_digest(source, "sha256").hexdigest()
