"""同一便携包的 CLI 和工作台按相同的受信公钥、版本及平台选包。"""

import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from time import time

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from . import manifest, network
from .formats import PLATFORMS, parse_manifest, version_order

# 随程序审查并固化发行公钥，不信任服务端返回或用户目录里的密钥。尚未开通正式签发。
PUBLIC_KEYS: tuple[bytes, ...] = ()
DAY = 86400


def stamp(seconds):
    return (
        datetime.fromtimestamp(seconds, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        if seconds
        else None
    )


@dataclass(frozen=True)
class Installation:
    version: str
    platform: str
    package: str

    @property
    def channel(self):
        return "preview" if "-" in self.version else "stable"

    @property
    def identity(self):
        return [self.version, self.platform, self.package]


def installed():
    if not getattr(sys, "frozen", False):
        return None
    from BUILD_CONSTANTS import LAU_PACKAGE, LAU_PLATFORM, LAU_SERVER_VERSION

    if LAU_PLATFORM in PLATFORMS and LAU_PACKAGE in ("cli", "full"):
        return Installation(LAU_SERVER_VERSION, LAU_PLATFORM, LAU_PACKAGE)
    return None


def failure(exc):
    if isinstance(exc, manifest.Expired):
        return "lau_update_expired"
    if isinstance(exc, manifest.Missing):
        return "lau_update_missing"
    if isinstance(exc, manifest.Rollback):
        return "lau_update_rollback"
    if isinstance(exc, OSError) and exc.errno in network.OFFLINE:
        return "lau_update_offline"
    if isinstance(exc, (ValueError, TypeError, KeyError, RecursionError)):
        return "lau_update_invalid"
    return "lau_update_failed"


def _candidate(install, root, release):
    if release is None:
        return "no_match", None, None
    current = version_order(install.version)
    candidate = version_order(release["version"])
    # 首次检查也有本机版本作下限，镜像尚未同步时不能断言已是最新。
    if root == network.CNB and candidate < current:
        raise manifest.Rollback("镜像版本低于当前安装版本")
    if current >= candidate:
        return "up_to_date", None, None
    item = next(
        a
        for a in release["assets"]
        if a["platform"] == install.platform and a["package"] == install.package
    )
    asset = {k: item[k] for k in ("filename", "bytes", "sha256")}
    asset["download_url"] = (
        root + "download/v" + release["version"] + "/" + item["filename"]
    )
    summary = {k: release[k] for k in ("version", "published_at", "summary")}
    summary["notes_available"] = bool(release["notes"])
    return "available", summary, asset


class Checker:
    def __init__(self, install):
        self.install = install
        keys = [Ed25519PublicKey.from_public_bytes(raw) for raw in PUBLIC_KEYS]
        self.keys = {manifest.key_id(key): key for key in keys}

    def inspect(self, state, *, online):
        """联网时在私有副本上推进下限，缓存命中也重新验签，不信任落盘链接。"""
        if not self.keys:
            raise ValueError("没有受信公钥")
        root = network.base(state["route"])
        baselines = state["baselines"]
        releases = []
        deadlines = []
        channels = (
            ("stable", "preview") if self.install.channel == "preview" else ("stable",)
        )
        for lane in channels:
            if online:
                raw = network.fetch(network.manifest_url(root, lane))
                payload = parse_manifest(raw).get("payload")
                if not isinstance(payload, dict):
                    raise ValueError("缺少签名载荷")
                claimed = payload.get("channel")
                if claimed != lane and not (
                    channels == ("stable",) and claimed == "preview"
                ):
                    raise ValueError("清单渠道不符")
            else:
                claimed = state["checked"][lane]
                raw = baselines[claimed].encode()
            previous = baselines.get(claimed)
            doc = manifest.verify(
                raw,
                self.keys,
                channel=claimed,
                previous=previous.encode() if previous is not None and online else None,
            )
            deadlines.append(manifest.timestamp(doc["expires_at"]).timestamp())
            if claimed == lane:
                releases.append(doc)
            if online:
                baselines[claimed] = raw.decode()
                state["checked"][lane] = claimed
        release = max(releases, key=lambda r: version_order(r["version"]), default=None)
        result, summary, asset = _candidate(self.install, root, release)
        if online:
            if asset:
                network.fetch(asset["download_url"], size=asset["bytes"])
            now = int(time())
            if min(deadlines) <= now:
                raise manifest.Expired("检查期间清单已过期")
            state.update(success=now, expires=min(now + DAY, int(min(deadlines))))
        return result, summary, asset, release["notes"] if release else ""
