"""本体更新清单的离线验签、版本下限和逐件校验。信任公钥由调用者提供。"""

import json
import re
from base64 import b64decode
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .formats import (
    PLATFORMS,
    checksum,
    filename,
    parse_manifest,
    require,
    version_order,
)

LIMIT = 256 * 1024
REPOSITORY = "Virace/lol-audio-unpack"
DOMAIN = b"lol-audio-unpack/update/v1\x00"


class Expired(ValueError):
    """超过清单有效期。"""


class Rollback(ValueError):
    """与已接受的版本或修订冲突。"""


class Missing(ValueError):
    """缺少完整的三平台附件。"""


def encode(value: dict) -> bytes:
    """只用字符串、整数、数组和固定 ASCII 键，签名不受外层排版影响。"""
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def timestamp(value: str) -> datetime:
    require(
        isinstance(value, str)
        and re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", value
        ),
        "时刻应使用 UTC 整秒格式",
    )
    return datetime.fromisoformat(value)


def _hash(value) -> bool:
    return isinstance(value, str) and bool(re.fullmatch("[0-9a-f]{64}", value))


def _check_assets(assets: list, version: str) -> None:
    expected = {(p, k) for p in PLATFORMS for k in ("cli", "full")}
    if not isinstance(assets, list) or len(assets) != len(expected):
        raise Missing("需要六个便携包")
    for item in assets:
        require(
            isinstance(item, dict)
            and item.keys() == {"platform", "package", "filename", "bytes", "sha256"},
            "附件字段不符",
        )
        platform, package = item["platform"], item["package"]
        require(
            isinstance(platform, str)
            and isinstance(package, str)
            and (platform, package) in expected,
            "重复或未知的平台、包型",
        )
        expected.remove((platform, package))
        require(
            item["filename"] == filename(version, platform, package)
            and type(item["bytes"]) is int
            and 0 < item["bytes"] < 2**53
            and _hash(item["sha256"]),
            "附件名称、大小或摘要无效",
        )


def validate(payload: dict, now: datetime, *, historical: bool = False) -> None:
    """签名和验签共用结构约束。历史基线可以过期，只用于防止回退。"""
    require(
        isinstance(payload, dict)
        and payload.keys()
        == {
            "schema",
            "repository",
            "revision",
            "version",
            "channel",
            "published_at",
            "expires_at",
            "summary",
            "notes",
            "build",
            "assets",
        },
        "清单字段不符",
    )
    require(
        type(payload["schema"]) is int
        and payload["schema"] == 1
        and payload["repository"] == REPOSITORY,
        "清单版本或仓库错误",
    )
    revision = payload["revision"]
    require(type(revision) is int and 0 < revision < 2**53, "修订号无效")
    version = payload["version"]
    version_order(version)
    channel = "preview" if "-" in version else "stable"
    require(payload["channel"] == channel, "版本与渠道不符")
    published, expires = (
        timestamp(payload["published_at"]),
        timestamp(payload["expires_at"]),
    )
    require(published <= now and published < expires, "发布时间或有效期错误")
    if not historical and now >= expires:
        raise Expired("清单已过期")
    summary = payload["summary"]
    require(
        isinstance(summary, str)
        and summary.strip()
        and len(summary) <= 500
        and isinstance(payload["notes"], str),
        "摘要或日志无效",
    )
    build = payload["build"]
    require(
        isinstance(build, dict)
        and build.keys() == {"commit", "web", "lock_sha256"}
        and isinstance(build["commit"], str)
        and re.fullmatch("[0-9a-f]{40}", build["commit"])
        and _hash(build["lock_sha256"]),
        "构建来源无效",
    )
    version_order(build["web"])
    _check_assets(payload["assets"], version)


def key_id(key: Ed25519PublicKey) -> str:
    return sha256(key.public_bytes_raw()).hexdigest()


def signed_bytes(payload: dict) -> bytes:
    return DOMAIN + encode(payload)


def _authenticate(
    data: bytes, keys: dict[str, Ed25519PublicKey], now: datetime, *, historical: bool
) -> dict:
    require(0 < len(data) <= LIMIT, "清单为空或过大")
    require(
        data.lstrip().startswith(b"{") and b"\x00" not in data, "需要 UTF-8 JSON 对象"
    )
    doc = parse_manifest(data)
    require(
        doc.keys() == {"payload", "key_id", "signature"}
        and _hash(doc["key_id"])
        and isinstance(doc["signature"], str),
        "签名字段不符",
    )
    key = keys.get(doc["key_id"])
    require(key is not None and key_id(key) == doc["key_id"], "公钥不受信任")
    payload = doc["payload"]
    try:
        key.verify(b64decode(doc["signature"], validate=True), signed_bytes(payload))
    except InvalidSignature as exc:
        raise ValueError("签名无效") from exc
    validate(payload, now, historical=historical)
    return payload


def baseline(
    data: bytes, keys: dict, channel: str, *, now: datetime | None = None
) -> dict:
    """已发行清单即使过期也保留版本下限。不得据此提供下载。"""
    old = _authenticate(data, keys, now or datetime.now(UTC), historical=True)
    require(old["channel"] == channel, "不能跨渠道替换基线")
    return old


def verify(
    data: bytes,
    keys: dict[str, Ed25519PublicKey],
    *,
    channel: str,
    previous: bytes | None,
    now: datetime | None = None,
) -> dict:
    """返回已验签且有效的清单。previous 是该渠道上次验收的原文，首次为 None。"""
    now = now or datetime.now(UTC)
    current = _authenticate(data, keys, now, historical=False)
    require(current["channel"] == channel, "与所选渠道不符")
    if previous is not None:
        old = baseline(previous, keys, channel, now=now)
        if current["revision"] <= old["revision"] and current != old:
            raise Rollback("修订回退或冲突")
        if version_order(current["version"]) < version_order(old["version"]):
            raise Rollback("本体版本回退")
        if current["version"] == old["version"] and (
            current["build"] != old["build"] or current["assets"] != old["assets"]
        ):
            raise Rollback("同版本不能替换原构建或附件")
    return current


def verify_files(payload: dict, folder: Path) -> None:
    """按生成器确定或已验签的固定文件名核对本地包，不访问网络或解包执行。"""
    for item in payload["assets"]:
        path = folder / item["filename"]
        require(
            path.is_file()
            and not path.is_symlink()
            and path.stat().st_size == item["bytes"]
            and checksum(path) == item["sha256"],
            f"缺件或内容不符 {path.name}",
        )
