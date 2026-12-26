"""只用已见过的官方清单定位旧版文件中的分片，候选位置不代表内容已核实。"""

from contextlib import suppress

from riotmanifest import Manifest, ManifestError

from .cache import Recent
from .manifest_sessions import check_cancelled


def patch_of(version):
    return ".".join(version.partition("+")[0].split(".")[:2])


def _locations(file):
    """按 RMAN 展开长度计算文件内的逻辑位置。重复引用只需保留一个候选。"""
    offsets = {}
    cursor = 0
    for i, chunk in enumerate(file.chunks):
        if not i % 1024:
            check_cancelled()
        offsets.setdefault((chunk.id, chunk.size), cursor)
        cursor += chunk.size
    return offsets if cursor == file.size else {}


class Positions:
    """服务内的候选有上限，不持有安装文件句柄、打开的清单或路径授权。"""

    def __init__(self):
        self.known = Recent(32)
        self.offsets = Recent(64, bytes_limit=100_000)
        self.verified = Recent(8192, weight=lambda _: 1)

    def attach(self, part):
        """只在角色和版本均核实、输入整组为默认官方 ID 时调用。"""
        source = part.manifest.range_source
        patch = patch_of(part.version)
        key = source.role, patch
        prior = self.known.get(key) or ()
        self.known.put(key, tuple(dict.fromkeys((part.manifest_id, *prior)))[:2])
        source.patch = patch
        source.archives = frozenset(f.name for f in part.archives)


class Previous:
    """同一任务只按需打开一份旧清单。没有缓存就不再尝试，不请求版本表或 Bundle。"""

    def __init__(self, cache):
        self.cache = cache
        self.pairs = None
        self.current = None
        self.missing = set()

    def close(self):
        if self.current is not None:
            self.current.close()
            self.current = None

    def _candidate(self, role, patch, target):
        for name in self.cache.local.positions.known.get((role, patch)) or ():
            if int(name, 16) != target:
                return name
        if self.pairs is None:
            from .manifest_versions import cached_live

            self.pairs = cached_live(self.cache)
        return self.pairs.get((role, patch))

    def _open(self, name):
        if self.current and self.current.manifest_id == int(name, 16):
            return self.current
        self.close()
        raw = self.cache.manifests.get([name]).get(name)
        if raw:
            with suppress(ManifestError, ValueError):
                self.current = Manifest(raw, expected_id=int(name, 16), cache_bytes=0)
                return self.current
        self.missing.add(name)
        return None

    def offsets(self, patch, file, size):
        """只索引本次确有缺口的同名 WAD。旧清单不提供路径，也不提供校验上下文。"""
        source = file.manifest.range_source
        name = self._candidate(source.role, patch, file.manifest.manifest_id)
        if (
            not name
            or name in self.missing
            or int(name, 16) == file.manifest.manifest_id
        ):
            return {}
        key = name, file.name, file.hash_type, size
        index = self.cache.local.positions.offsets
        cached = index.get(key)
        if cached is not None:
            return cached
        offsets = {}
        with suppress(ManifestError, KeyError):
            if manifest := self._open(name):
                other = manifest.files[file.name]
                if (
                    not other.link
                    and other.size == size
                    and other.hash_type == file.hash_type
                    and other.chunk_count <= index.bytes_limit
                ):
                    offsets = _locations(other)
        index.put(key, offsets)
        return offsets
