"""终端的 CDN 来源。一个命令只检测一次清单，不创建 HTTP 服务或工作台会话。"""

import sys
from contextlib import closing, contextmanager
from dataclasses import dataclass
from threading import Lock

from .app.request import parse_target
from .lookup.game_files import GamePath
from .lookup.query import audio_locale
from .messages import error, message
from .web.cdn_cache import CdnCache
from .web.manifest_input import resolve_source
from .web.manifest_sessions import fork_readers, game_root, map_wad_bytes
from .web.manifest_versions import ManifestVersions
from .web.riot_cdn import GameManifest, inspect_manifest

# 与工作台 isLargeCdnMap 一致，只对基础包和当前配音合计至少 2 GiB 的地图提示。
_LARGE_MAP = 2 << 30


class _Traffic:
    """只统计本次物理请求读到的正文。迟到的工作线程不得再输出进度。"""

    def __init__(self, on_progress):
        self.lock = Lock()
        self.on_progress = on_progress
        self.total = 0

    def received(self, size):
        with self.lock:
            self.total += size
            if self.on_progress is not None:
                self.on_progress(
                    {"phase": "download", "target": None, "network_bytes": self.total}
                )

    def close(self):
        with self.lock:
            self.on_progress = None


def versions(*, on_progress=None) -> dict:
    """有效空表仍是成功。刷新失败只能提供上次的正式服，不能列出过期的 PBE。"""
    with closing(_Traffic(on_progress)) as traffic:
        cache = CdnCache(on_transfer=traffic.received)
        result = ManifestVersions(cache).list_versions()
        if result["stale"]:
            if not result["pairs"]:
                raise error("cdn_versions_unavailable")
            result["limitations"] = [message("cdn_versions_stale")]
        return dict(result, status="ok", network_bytes=traffic.total)


def _maps(root, request):
    if request.all_maps:
        from .app.tasks import map_numbers

        return map_numbers(root)
    if request.map is not None:
        return {request.map}
    targets = map(parse_target, request.target or ())
    return {number for name, number in targets if name == "map"}


@dataclass(slots=True)
class Source:
    """清单本体和读取器由 open_source 持有。describe 的返回值可在命令结束后使用。"""

    root: GamePath
    choice: GameManifest
    locale: str | None
    stale: bool
    traffic: _Traffic

    @property
    def locales(self) -> list[str]:
        return self.choice.locales

    def describe(self) -> dict:
        limits = []
        if self.stale:
            limits.append(message("cdn_versions_stale"))
        if self.choice.lcu is None:
            limits.append(message("cdn_game_only"))
        return {
            "kind": "cdn",
            "game": self.choice.game.describe(),
            "lcu": self.choice.lcu.describe() if self.choice.lcu else None,
            "builds": self.choice.builds,
            "locale": self.locale,
            "locales": self.locales,
            "stale": self.stale,
            "limitations": limits,
            "network_bytes": self.traffic.total,
        }

    def confirm(self, request, *, allow_large_download=False, interactive=False):
        """在首次查询或交付前只读清单大小。明确同意仅适用于本命令。"""
        if allow_large_download:
            return
        maps = self.root / "Game/DATA/FINAL/Maps/Shipping"
        large = {}
        for number in sorted(_maps(self.root, request)):
            size = map_wad_bytes(maps, number, self.locale)
            if size and size >= _LARGE_MAP:
                large[number] = size
        if not large:
            return
        details = {"maps": list(large), "wad_bytes": sum(large.values())}
        if not interactive:
            raise error("cdn_confirmation_required", **details)
        print(message("cdn_confirm", **details), file=sys.stderr, end=" ", flush=True)
        if sys.stdin.readline().strip().casefold() not in {"y", "yes", "是"}:
            raise KeyboardInterrupt


@contextmanager
def open_source(
    *,
    cdn=None,
    game_manifest=None,
    lcu_manifest=None,
    bundle_url=None,
    locale=None,
    list_locales=False,
    on_progress=None,
):
    """检测、查找和交付使用同一份清单、分片读锁和有限重试预算。"""
    with closing(_Traffic(on_progress)) as traffic, fork_readers():
        cache = CdnCache(on_transfer=traffic.received)
        request = resolve_source(
            cdn=cdn,
            game_manifest=game_manifest,
            lcu_manifest=lcu_manifest,
            bundle_url=bundle_url,
            versions=ManifestVersions(cache),
        )
        with closing(inspect_manifest(request, cache=cache)) as choice:
            selected = (
                None
                if list_locales
                else audio_locale(locale, choice.locales, required=True)
            )
            root = game_root(choice, reuse=request.reuse_key is not None)
            source = Source(root, choice, selected, request.stale, traffic)
            # 上传字节只供检测。长任务不再额外持有用户提供的两份原始清单。
            del request
            yield source
