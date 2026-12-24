"""清单检测输入。两侧都通过格式检查后，才允许访问 Riot CDN。"""

import re
from dataclasses import dataclass

from ..messages import error

MAX_MANIFEST = 64 * 1024 * 1024


def invalid(role="Riot CDN"):
    return error("invalid", role=role)


def unavailable(role="Riot CDN"):
    return error("unavailable", role=role)


def _part(data, role):
    if isinstance(data, dict):
        if data.keys() == {"file"}:
            raw = data["file"]
            if isinstance(raw, bytes) and 0 < len(raw) <= MAX_MANIFEST:
                return raw
        if data.keys() == {"manifest_id"}:
            value = data["manifest_id"]
            if isinstance(value, str) and re.fullmatch(
                r"[0-9a-fA-F]{16}", value.strip()
            ):
                return value.strip().upper()
    raise invalid(role)


@dataclass(frozen=True, slots=True)
class ManifestInput:
    """按角色保存 ID 或上传字节。只有默认地址的纯 ID 组合允许查已打开的会话。"""

    game: str | bytes
    lcu: str | bytes | None
    bundle_url: str | None

    @property
    def reuse_key(self):
        if (
            self.bundle_url is None
            and isinstance(self.game, str)
            and not isinstance(self.lcu, bytes)
        ):
            return self.game, self.lcu
        return None

    @classmethod
    def parse(cls, data: dict):
        parts = data.copy()
        if "bundle_url" in parts and not isinstance(parts["bundle_url"], str):
            raise invalid()
        url = parts.pop("bundle_url", None)
        if not ({"game", "lcu"} & parts.keys()):
            return cls(_part(parts, "GAME"), None, url)
        if parts.keys() - {"game", "lcu"}:
            raise invalid()
        game = _part(parts.get("game"), "GAME")
        lcu = _part(parts.get("lcu"), "LCU")
        if game == lcu:
            raise invalid("GAME + LCU")
        return cls(game, lcu, url)
