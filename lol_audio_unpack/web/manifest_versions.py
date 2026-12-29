"""本机工作台的选版表。只提供候选，清单身份和实际构建仍在检测时核实。"""

import json
import re
from contextlib import suppress
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from time import time

from urllib3.exceptions import HTTPError

from ..app import paths
from ..app.delivery import output
from ..messages import error
from . import cdn_http
from .cdn_cache import CdnCache
from .manifest_sessions import check_cancelled

_URL = "https://lauw.oogoo.top/audio-data/v1/versions.json"
_LIMIT = 256 * 1024
_CACHE_LIMIT = _LIMIT + 4096
_INTERVAL = 60 * 60
_CACHE_NAME = "manifest-versions.json"
_PATCH = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
_ID = re.compile(r"[0-9A-F]{16}")


def _object(items):
    obj = dict(items)
    if len(items) != len(obj):
        raise ValueError
    return obj


def _pair(row, channel, seen):
    if (
        not isinstance(row, dict)
        or row.keys() != {"patch", "gameId", "lcuId"}
        or not all(isinstance(value, str) for value in row.values())
    ):
        raise ValueError
    patch, game, lcu = row["patch"], row["gameId"], row["lcuId"]
    if (
        not _PATCH.fullmatch(patch)
        or not _ID.fullmatch(game)
        or not _ID.fullmatch(lcu)
        or game == lcu
        or (game, lcu) in seen
    ):
        raise ValueError
    seen.add((game, lcu))
    return {
        "channel": channel,
        "game": {"version": patch, "manifest_id": game},
        "lcu": {"version": patch, "manifest_id": lcu},
    }


def _pairs(table):
    if (
        not isinstance(table, dict)
        or table.keys() != {"live", "pbe"}
        or not isinstance(table["live"], list)
    ):
        raise ValueError
    seen = set()
    pairs = []
    previous = (-1, -1)
    for row in table["live"]:
        pair = _pair(row, "live", seen)
        patch = tuple(map(int, row["patch"].split(".")))
        if patch <= previous:
            raise ValueError
        previous = patch
        pairs.append(pair)
    if table["pbe"] is not None:
        pairs.append(_pair(table["pbe"], "pbe", seen))
    pairs.reverse()
    return pairs


def _etag(value):
    # 本地缓存可能被改写。只允许向分发地址发送单个实体标签。
    if isinstance(value, str) and re.fullmatch(r'(?:W/)?"[!#-~]{0,1024}"', value):
        return value
    return None


@dataclass(frozen=True)
class _Snapshot:
    table: dict
    pairs: list
    etag: str | None
    checked_at: int

    @classmethod
    def load(cls, file):
        if file.is_symlink() or not file.is_file() or file.stat().st_nlink != 1:
            return None
        with file.open("rb") as stream:
            body = stream.read(_CACHE_LIMIT + 1)
        if len(body) > _CACHE_LIMIT:
            return None
        data = json.loads(body.decode("utf-8"), object_pairs_hook=_object)
        if (
            not isinstance(data, dict)
            or data.keys() != {"versions", "etag", "checked_at"}
            or type(data["checked_at"]) is not int
        ):
            return None
        table = data.get("versions")
        return cls(table, _pairs(table), _etag(data.get("etag")), data["checked_at"])

    def encode(self):
        data = {
            "versions": self.table,
            "etag": self.etag,
            "checked_at": self.checked_at,
        }
        return json.dumps(data, separators=(",", ":")).encode()

    def save(self, cache):
        file = cache.folder(create=True) / _CACHE_NAME
        if file.is_symlink() or file.exists() and file.stat().st_nlink != 1:
            return
        with NamedTemporaryFile(dir=file.parent, delete_on_close=False) as temp:
            temp.write(self.encode())
            temp.close()
            Path(temp.name).replace(file)


def cached_live(cache):
    """只借用已有正式服选版表辅助找本地位置，不迁移旧表，也不触发在线刷新。"""
    with suppress(OSError, ValueError, RecursionError):
        snapshot = _Snapshot.load(cache.folder() / _CACHE_NAME)
        if snapshot:
            return {
                (role.upper(), pair[role]["version"]): pair[role]["manifest_id"]
                for pair in snapshot.pairs
                if pair["channel"] == "live"
                for role in ("game", "lcu")
            }
    return {}


def _load_cache(cache):
    file = cache.folder() / _CACHE_NAME
    if file.is_symlink() or file.exists():
        return _Snapshot.load(file)
    # 只迁移旧版曾写入的这一份表。允许配置与缓存位于不同卷，发布失败时保留原件。
    old = paths.config_dir() / _CACHE_NAME
    if old.is_symlink() or not old.is_file():
        return None
    before = old.stat()
    snapshot = _Snapshot.load(old)
    if snapshot is not None:
        with suppress(OSError, ValueError):
            cache.folder(create=True)
            with output(file, lambda: None) as stream:
                stream.write(snapshot.encode())
            # 不以访问时间判断是否变更，读取本身就可能更新它。
            current = old.stat()
            if (
                not old.is_symlink()
                and current.st_nlink == 1
                and (
                    current.st_dev,
                    current.st_ino,
                    current.st_size,
                    current.st_mtime_ns,
                )
                == (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns)
                and _Snapshot.load(file) == snapshot
            ):
                old.unlink()
    return snapshot


def _read(response, remaining):
    if response.status == 304:
        return None
    if (
        response.status != 200
        or response.headers.get("Content-Encoding", "identity").lower() != "identity"
        or (response.length_remaining or 0) > _LIMIT
    ):
        raise ValueError
    body = response.read(_LIMIT + 1)
    remaining()
    if len(body) > _LIMIT or response.length_remaining:
        raise ValueError
    table = json.loads(body.decode("utf-8"), object_pairs_hook=_object)
    return _Snapshot(
        table, _pairs(table), _etag(response.headers.get("ETag")), int(time())
    )


def _refresh(previous, on_transfer=None):
    headers = {"Accept-Encoding": "identity", "Cache-Control": "no-cache"}
    if previous and previous.etag:
        headers["If-None-Match"] = previous.etag
    current = cdn_http.fetch_once(
        _URL, headers, check_cancelled, _read, timeout=8, on_transfer=on_transfer
    )
    if current is not None:
        return current
    if not previous or not previous.etag:
        raise ValueError
    return replace(previous, checked_at=int(time()))


class ManifestVersions:
    """只在 CDN 选版时检查缓存。串行刷新，避免并发请求重复下载。"""

    def __init__(self, cache=None):
        self._cache = cache or CdnCache()
        self._lock = Lock()
        self._snapshot = None

    def list_versions(self):
        """把刷新状态与本次候选一起返回，防止有效空表和更新失败互相混淆。"""
        with self._lock:
            check_cancelled()
            if self._snapshot is None:
                with suppress(OSError, ValueError, RecursionError):
                    self._snapshot = _load_cache(self._cache)
            previous = self._snapshot
            if previous and 0 <= int(time()) - previous.checked_at < _INTERVAL:
                return {"pairs": previous.pairs, "stale": False}
            try:
                self._snapshot = _refresh(previous, self._cache.on_transfer)
            except ValueError, RecursionError, OSError, HTTPError:
                check_cancelled()
                pairs = previous.pairs if previous else []
                return {
                    "pairs": [pair for pair in pairs if pair["channel"] == "live"],
                    "stale": True,
                }
            # 缓存不可写时仍可在本次服务中使用已验证的列表。
            with suppress(OSError, ValueError):
                self._snapshot.save(self._cache)
            return {"pairs": self._snapshot.pairs, "stale": False}

    def select(self, version: str) -> tuple[dict, dict]:
        """正式服按主次号精确选择。PBE 不参加同补丁的匹配，也不沿用过期记录。"""
        if version != "pbe" and not _PATCH.fullmatch(version):
            raise error("cdn_version_invalid", requested=version)
        result = self.list_versions()
        available = []
        for pair in result["pairs"]:
            value = "pbe" if pair["channel"] == "pbe" else pair["game"]["version"]
            if value == version:
                return pair, result
            available.append(value)
        raise error(
            "cdn_versions_unavailable" if result["stale"] else "cdn_version_not_found",
            requested=version,
            available=available,
        )
