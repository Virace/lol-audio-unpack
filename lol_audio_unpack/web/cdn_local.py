"""按目标清单核对用户已打开过的本机安装。只读指定 WAD 的完整分片。"""

import json
import os
import stat
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from threading import Lock

from riotmanifest import Chunk, ManifestError
from riotmanifest.manifest import restore

from ..app import paths
from ..lookup.resources import identity
from .cache import Recent
from .cdn_cache import Piece
from .cdn_offsets import Positions, Previous, patch_of
from .manifest_sessions import check_cancelled

try:
    from compression import zstd
except ImportError:
    zstd = None


def _verify(algorithm, chunk, body):
    """3.0 的公开 restore 接收压缩片。只临时封装本机字节，目标 ID、算法和展开长度不变。"""
    if zstd is None or len(body) != chunk.size:
        return None
    try:
        packed = zstd.compress(body, level=-5)
        local = Chunk(chunk.id, 0, 0, len(packed), chunk.size)
        return restore(local, algorithm, packed)
    except ManifestError, zstd.ZstdError:
        return None


def _stamp(root, relative):
    """沿已确认的根逐级检查，拒绝目录联接、符号链接和非常规文件。"""
    path = root / relative
    if not path.is_relative_to(root) or ".." in path.parts:
        raise ValueError
    current = Path(path.anchor)
    for part in path.parts[1:]:
        current /= part
        info = current.lstat()
        if (
            stat.S_ISLNK(info.st_mode)
            or getattr(info, "st_file_attributes", 0)
            & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise ValueError
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError
    return identity(info)


@contextmanager
def _opened(root, relative):
    """读取前后核对实际打开的文件，更新、替换和短读不能留下可用候选。"""
    before = _stamp(root, relative)
    with (root / relative).open("rb", buffering=0) as stream:
        if identity(os.fstat(stream.fileno())) != before:
            raise ValueError
        yield stream, before
        if (
            identity(os.fstat(stream.fileno())) != before
            or _stamp(root, relative) != before
        ):
            raise ValueError


@dataclass(frozen=True, slots=True)
class _Install:
    root: Path
    patch: str
    marker: str | None
    stamp: tuple | None

    def unchanged(self):
        return self.marker is None or _stamp(self.root, self.marker) == self.stamp


def _install(root):
    """版本仅用于排序和寻找旧 RMAN。没有版本资料时仍可尝试目标的同文件同位置。"""
    check_cancelled()
    for marker in ("Game/content-metadata.json", "Game/code-metadata.json"):
        with suppress(OSError, ValueError, RecursionError):
            with _opened(root, marker) as (stream, stamp):
                if not 0 < stamp[2] <= 65536:
                    continue
                data = json.loads(stream.read(stamp[2]))
            version = data.get("version") if isinstance(data, dict) else None
            if isinstance(version, str) and version:
                return _Install(root, patch_of(version), marker, stamp)
    return _Install(root, "", None, None)


class Installations:
    """长期选择沿用工作台的已确认路径。临时打开的路径只在本次服务内有效。"""

    def __init__(self):
        self.lock = Lock()
        self.opened = {}
        self.positions = Positions()
        self.recent = Recent(4096)

    def remember(self, path):
        with self.lock:
            self.opened[paths.local_path(path)] = None

    def _roots(self):
        roots = {}
        with suppress(OSError, ValueError, RecursionError):
            config = paths.settings()
            prior = config.get("previous_clients")
            for path in (
                config.get("client"),
                *(prior if isinstance(prior, dict) else ()),
            ):
                if isinstance(path, str):
                    with suppress(ValueError):
                        roots[paths.local_path(path)] = None
        with self.lock:
            roots.update(self.opened)
        return roots

    def candidates(self):
        return [_install(root) for root in self._roots()]

    def resident(self, file, key):
        """只读试听可能恰好落在刚核实的目录片内。再次确认路径、版本和文件身份。"""
        source = file.manifest.range_source
        hint = self.recent.get((file.name, key))
        if not hint or file.name not in source.archives:
            return None
        install, relative, stamp = hint
        _, _, file_identity = stamp
        piece = source.cache.recent.get((stamp, key))
        if piece and install.root in self._roots():
            with suppress(OSError, ValueError):
                if (
                    _install(install.root) == install
                    and _stamp(install.root, relative) == file_identity
                ):
                    return piece
        return None


def _names(source, file):
    """文件名来自已校验的角色白名单，版本载体、任意清单条目和其他插件都不能访问本地。"""
    if file.name not in source.archives:
        return ()
    if source.role == "GAME":
        return ("Game/" + file.name,)
    relative = file.name.removeprefix("Contents/LoL/")
    return relative, "LeagueClient/" + relative


def _read_at(stream, algorithm, chunk, offset, size):
    if offset is None or not 0 <= offset < offset + chunk.size <= size:
        return None
    stream.seek(offset)
    return _verify(algorithm, chunk, stream.read(chunk.size))


class LocalReader:
    """一个请求、播放或后台任务按需取得安装快照。进程热缓存与下载分片共享字节上限。"""

    def __init__(self, cache):
        self.cache = cache
        self.installs = cache.local.candidates() if zstd is not None else []
        self.previous = Previous(cache)
        self.hits = Recent(4096)

    def close(self):
        self.previous.close()

    def hot(self, key):
        ref = self.hits.get(key)
        return self.cache.recent.get(ref) if ref else None

    def _candidate(self, stream, install, file, stamp, key, start, chunk):
        ref = stamp, key
        if piece := self.cache.recent.get(ref):
            return piece, None
        _, _, file_identity = stamp
        size = file_identity[2]
        known = self.cache.local.positions.verified.get(ref)
        offsets = (start,) if known in (None, start) else (known, start)
        for offset in offsets:
            if data := _read_at(stream, file.hash_type, chunk, offset, size):
                return Piece(data), offset
        if install.patch:
            positions = self.previous.offsets(install.patch, file, size)
            offset = positions.get((chunk.id, chunk.size))
            if offset not in offsets and (
                data := _read_at(stream, file.hash_type, chunk, offset, size)
            ):
                return Piece(data), offset
        return None, None

    def _file(self, install, relative, file, missing):
        checked = {}
        with _opened(install.root, relative) as (stream, current):
            stamp = install.root / relative, install.stamp, current
            for key, (start, chunk) in missing.items():
                check_cancelled()
                piece, offset = self._candidate(
                    stream, install, file, stamp, key, start, chunk
                )
                if piece:
                    checked[key] = piece, offset
        if not install.unchanged():
            return {}
        check_cancelled()
        result = {}
        for key, (piece, offset) in checked.items():
            ref = stamp, key
            if offset is not None:
                self.cache.local.positions.verified.put(ref, offset)
                self.cache.recent.put(ref, piece)
            self.hits.put(key, ref)
            self.cache.local.recent.put((file.name, key), (install, relative, stamp))
            result[key] = piece
        return result

    def read(self, file, missing):
        source = file.manifest.range_source
        found = {}
        for install in sorted(self.installs, key=lambda i: i.patch != source.patch):
            for name in _names(source, file):
                check_cancelled()
                try:
                    with self.cache.inspecting(
                        str(install.root / name), check_cancelled
                    ):
                        pieces = self._file(install, name, file, missing)
                except OSError, ValueError:
                    check_cancelled()
                    continue
                found.update(pieces)
                for key in pieces:
                    del missing[key]
                if not missing:
                    return found
        return found
