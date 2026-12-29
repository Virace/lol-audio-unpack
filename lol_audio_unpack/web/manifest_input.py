"""清单检测输入。两侧都通过格式检查后，才允许访问 Riot CDN。"""

import re
from dataclasses import dataclass, field, replace
from pathlib import Path

from ..messages import error

MAX_MANIFEST = 64 * 1024 * 1024


def invalid(role="Riot CDN"):
    return error("invalid", role=role)


def unavailable(role="Riot CDN"):
    return error("unavailable", role=role)


def manifest_id(value: str) -> str | None:
    """仅把完整的 16 位十六进制字符串当作 ID，保留 ./ 指定同名文件的语义。"""
    if isinstance(value, str) and re.fullmatch(r"[0-9a-fA-F]{16}", value):
        return value.upper()
    return None


def _part(data, role):
    if isinstance(data, dict):
        if data.keys() == {"file"}:
            raw = data["file"]
            if isinstance(raw, bytes) and 0 < len(raw) <= MAX_MANIFEST:
                return raw
        if data.keys() == {"manifest_id"}:
            value = data["manifest_id"]
            if isinstance(value, str) and (name := manifest_id(value.strip())):
                return name
    raise invalid(role)


@dataclass(frozen=True, slots=True)
class ManifestInput:
    """按角色保存 ID 或上传字节。只有默认地址的纯 ID 组合允许查已打开的会话。"""

    game: str | bytes
    lcu: str | bytes | None
    bundle_url: str | None
    expected_patch: str | None = None
    versions: dict | None = field(default=None, compare=False, repr=False)

    @property
    def stale(self) -> bool:
        return self.versions is not None and self.versions["stale"]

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


def local_part(value, role):
    """读取启动时的单侧输入。不能把页面提交的字符串直接当作本机路径。"""
    if name := manifest_id(value):
        return {"manifest_id": name}
    if not value:
        raise invalid(role)
    file = Path(value)
    # 启动预选的错误也会显示在页面，保留角色及文件名，不暴露完整本机路径。
    display = file.name or f"{role}.manifest"
    try:
        if not file.is_file():
            raise error("cdn_manifest_file_unreadable", role=role, path=display)
        size = file.stat().st_size
        if 0 < size <= MAX_MANIFEST:
            with file.open("rb") as stream:
                raw = stream.read(size + 1)
            if len(raw) == size:
                return {"file": raw}
    except OSError as exc:
        raise error("cdn_manifest_file_unreadable", role=role, path=display) from exc
    raise error("cdn_manifest_file_invalid", role=role, path=display)


def resolve_source(
    *, cdn=None, game_manifest=None, lcu_manifest=None, bundle_url=None, versions=None
) -> ManifestInput:
    """CLI 和启动预选只读显式提供的本机路径。HTTP 请求仍只接受 ID 和上传字节。"""
    if (
        cdn is not None and (game_manifest is not None or lcu_manifest is not None)
    ) or (cdn is None and game_manifest is None):
        raise invalid()
    options = {}
    if bundle_url is not None:
        from .riot_transport import bundle_base

        # 必须在选版联网前拒绝错误地址，保留显式地址以限制本机复用。
        bundle_base(bundle_url)
        options["bundle_url"] = bundle_url
    if cdn is not None:
        from .manifest_versions import ManifestVersions

        pair, listing = (versions or ManifestVersions()).select(cdn)
        for role in ("game", "lcu"):
            options[role] = {"manifest_id": pair[role]["manifest_id"]}
        return replace(
            ManifestInput.parse(options),
            expected_patch=pair["game"]["version"],
            versions=listing,
        )
    game = local_part(game_manifest, "GAME")
    if lcu_manifest is None:
        options.update(game)
    else:
        options.update(game=game, lcu=local_part(lcu_manifest, "LCU"))
    return ManifestInput.parse(options)
