"""检测 GAME 和可选的 LCU。各自校验身份与版本，只读取版本载体和清单目录。"""

import json
import re
from contextlib import ExitStack
from dataclasses import dataclass
from hashlib import sha256

from riotmanifest import File, Manifest, ManifestError
from riotmanifest.game import LeagueManifestError, LeagueManifestInspector

from ..messages import error, known_error_code
from .cdn_cache import CdnCache
from .cdn_files import VersionFiles, open_file
from .manifest_input import ManifestInput, invalid, unavailable
from .manifest_sessions import check_cancelled
from .riot_transport import BundleSource, download_manifest

_METADATA = "content-metadata.json"
_EXE = "League of Legends.exe"
_LCU = ("LeagueClient.exe", "Contents/LoL/LeagueClient.app/Contents/Info.plist")
_WAD = re.compile(
    r"(DATA/FINAL/(?:Champions/[A-Za-z0-9]+|Maps/Shipping/(?:Common|Map[1-9][0-9]*)))"
    r"(?:\.([a-z]{2}_[A-Z]{2}))?\.wad\.client"
)
_ASSET = re.compile(r"(?:default|[a-z]{2}_[A-Z]{2})-assets[0-9]*\.wad")
# GAME 地区包可能共用配音。沿用 CloudBox 的 18 个语音地区，LCU 资料不受此限制。
_VOICE_LOCALES = frozenset(
    [
        "zh_CN",
        "en_US",
        "ja_JP",
        "ko_KR",
        "fr_FR",
        "de_DE",
        "ru_RU",
        "ar_AE",
        "cs_CZ",
        "el_GR",
        "hu_HU",
        "it_IT",
        "pl_PL",
        "ro_RO",
        "tr_TR",
        "es_ES",
        "es_MX",
        "pt_BR",
    ]
)


@dataclass(slots=True)
class _Part:
    manifest: Manifest
    version: str
    digest: str
    archives: list[File]

    @property
    def manifest_id(self):
        return f"{self.manifest.manifest_id:016X}"

    def describe(self):
        return {"manifest_id": self.manifest_id, "version": self.version}


@dataclass(slots=True)
class GameManifest:
    """一个来源拥有一份或两份清单。单 GAME 归档继续使用原有身份。"""

    game: _Part
    builds: dict[str, str]
    locales: list[str]
    lcu: _Part | None

    @property
    def identity(self):
        value = f"riot:{self.game.manifest_id}/{self.game.digest}"
        if self.lcu:
            value += f"/lcu/{self.lcu.manifest_id}/{self.lcu.digest}"
        return value

    def close(self):
        try:
            if self.lcu:
                self.lcu.manifest.close()
        finally:
            self.game.manifest.close()

    def check_patch(self, expected):
        """选版表只给候选，实际版本由清单中的构建载体确定。"""
        if expected is not None and _patch(self.game.version) != _patch(expected):
            raise error(
                "cdn_patch_mismatch",
                role="GAME",
                requested=expected,
                game_version=self.game.version,
                lcu_version=self.lcu.version if self.lcu else None,
            )


def _packages(manifest):
    if any(name in manifest.files for name in _LCU):
        raise invalid("GAME")
    archives = []
    names = set()
    pairs = []
    for name in manifest.files:
        if not (match := _WAD.fullmatch(name)):
            continue
        item = manifest.files[name]
        if item.link or (item.size and not item.chunk_count):
            continue
        archives.append(item)
        # 名单和全选预检要区分空包与缺包。只有非空主包和配音包才能配对。
        if not item.size:
            continue
        names.add(name)
        if (locale := match[2]) in _VOICE_LOCALES:
            pairs.append((match[1] + ".wad.client", locale))
    locales = sorted({locale for base, locale in pairs if base in names})
    if not locales:
        raise invalid("GAME")
    return archives, locales


def _build(manifest):
    if _METADATA in manifest.files:
        item = manifest.files[_METADATA]
        if item.link or not 0 < item.size <= 64 * 1024:
            raise invalid("GAME")
        with open_file(item) as source:
            raw = source.read()
        try:
            data = json.loads(raw)
        except (ValueError, RecursionError) as exc:
            raise invalid("GAME") from exc
        version = data.get("version") if isinstance(data, dict) else None
        if not isinstance(version, str) or not re.fullmatch(
            r"[0-9]+\.[0-9]+\.[0-9]+(?:\+[A-Za-z0-9._-]+)?", version
        ):
            raise invalid("GAME")
        return {"content": version}, version.partition("+")[0]

    if _EXE not in manifest.files or manifest.files[_EXE].link:
        raise invalid("GAME")
    # 3.0.0 的公开 inspect_manifest 会重新打开清单。只借用其从 PE 尾部按需取版本的实现。
    info = LeagueManifestInspector()._resolve_game_version(VersionFiles(manifest))
    return {"code": info.exe_version}, info.normalized_build


def _assets(manifest):
    """只挂载当前客户端目录下的 game-data 包，拒绝把 GAME 当成资料来源。"""
    files = manifest.files
    markers = [path for path in _LCU if path in files]
    if len(markers) != 1 or _METADATA in files or _EXE in files:
        raise invalid("LCU")
    marker = files[markers[0]]
    if marker.link or not marker.size or not marker.chunk_count:
        raise invalid("LCU")
    mac = marker.name == _LCU[1]
    if mac and marker.size > 1024 * 1024:
        raise invalid("LCU")
    prefix = ("Contents/LoL/" if mac else "") + "Plugins/rcp-be-lol-game-data/"
    assets = []
    for name in files:
        if name.startswith(prefix) and _ASSET.fullmatch(name[len(prefix) :]):
            item = files[name]
            if not item.link and item.size and item.chunk_count:
                assets.append(item)
    if not assets:
        raise invalid("LCU")
    return assets


def _open(stack, part, url, role, cache):
    bundles = BundleSource(url, role=role, cache=cache)
    name = part if isinstance(part, str) else None
    check_cancelled()
    # 上传文件始终按本次提供的字节打开。只有官方 ID 的下载可进入清单缓存。
    raw = cache.manifests.get([name]).get(name) if name else part
    download = raw is None
    if download:
        try:
            raw = download_manifest(name, on_transfer=cache.on_transfer)
        except ValueError as exc:
            if known_error_code(exc) == "unavailable":
                raise unavailable(role) from exc
            raise error("cdn_manifest_download", role=role, requested=name) from exc
    try:
        manifest = stack.enter_context(
            Manifest(
                raw,
                expected_id=int(name, 16) if name else None,
                range_source=bundles,
                cache_bytes=16 << 20,
                concurrency=8,
                max_retries=0,
            )
        )
    except ManifestError as exc:
        if name and exc.code == "version_mismatch":
            raise error("cdn_manifest_identity", role=role, requested=name) from exc
        raise invalid(role) from exc
    except ValueError as exc:
        raise invalid(role) from exc
    if role == "GAME":
        archives, locales = _packages(manifest)
    else:
        archives, locales = _assets(manifest), []
    check_cancelled()
    if download:
        cache.manifests.put({name: raw})
    return manifest, sha256(raw).hexdigest(), archives, locales


def _patch(version):
    # 版本已按各自载体验证过。逐段去除前导零，不把修订号当作配对条件。
    return tuple(part.lstrip("0") or "0" for part in version.split(".", 2)[:2])


def _inspect_lcu(stack, request, game, cache):
    manifest, digest, archives, _ = _open(
        stack, request.lcu, request.bundle_url, "LCU", cache
    )
    if manifest.manifest_id == game.manifest.manifest_id:
        raise invalid("GAME + LCU")
    # 3.0.0 的公开配对入口会重开清单并限制构建先后。沿用其 PE / plist 版本解析。
    resolver = LeagueManifestInspector()._lcu_version_resolver
    version = resolver._resolve_from_manifest(VersionFiles(manifest)).exe_version
    if _patch(version) != _patch(game.version):
        raise error(
            "cdn_pair_mismatch",
            role="GAME + LCU",
            game_version=game.version,
            lcu_version=version,
        )
    return _Part(manifest, version, digest, archives)


def inspect_manifest(request: ManifestInput, *, cache=None) -> GameManifest:
    """仅在两侧都成功后移交所有权。取消、错版或缺件时关闭本次全部读取器。"""
    cache = cache or CdnCache()
    with ExitStack() as stack:
        try:
            with cache.inspecting(request.game, check_cancelled):
                manifest, digest, archives, locales = _open(
                    stack, request.game, request.bundle_url, "GAME", cache
                )
                builds, version = _build(manifest)
        except (LeagueManifestError, ManifestError) as exc:
            raise invalid("GAME") from exc
        game = _Part(manifest, version, digest, archives)
        lcu = None
        if request.lcu is not None:
            try:
                with cache.inspecting(request.lcu, check_cancelled):
                    lcu = _inspect_lcu(stack, request, game, cache)
            except (LeagueManifestError, ManifestError) as exc:
                raise invalid("LCU") from exc
            builds["lcu"] = lcu.version
        source = GameManifest(game, builds, locales, lcu)
        source.check_patch(request.expected_patch)
        if request.reuse_key is not None:
            hints = [cache.local.positions.attach(game)]
            if lcu:
                hints.append(cache.local.positions.attach(lcu))
            cache.manifests.remember(hints)
        stack.pop_all()
        return source
