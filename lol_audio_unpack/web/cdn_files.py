"""将 RMAN 逻辑区间扩到完整分片。只把未命中的部分交给 RiotManifest 读取、合并和校验。"""

from contextlib import contextmanager

from riotmanifest import ManifestError

from .cdn_cache import Piece
from .cdn_local import LocalReader
from .manifest_input import unavailable
from .manifest_sessions import check_cancelled, reading_chunks

_BATCH = 8 << 20


def _key(algorithm, chunk):
    return f"{algorithm}:{chunk.id:016X}:{chunk.size}"


def _pieces(file, ranges, prepared):
    """把批量和单条计划还原到相同的逻辑坐标，过滤命中项后不再按旧下标取区间。"""
    if prepared is not None:
        for plan in prepared:
            for part in plan.parts:
                yield plan.span.start, part
        return
    for part in file.plan(ranges).parts:
        yield ranges[part.request][0], part


def _batches(algorithm, pieces, prefetch):
    """按去重后的展开量限制单批大小。预读超预算时留给后续逐条读取。"""
    locations = {}
    parts = []
    size = 0
    for offset, part in pieces:
        chunk = part.chunk
        key = _key(algorithm, chunk)
        if key not in locations:
            if size + chunk.size > _BATCH:
                if prefetch:
                    return
                if locations:
                    yield locations, parts
                    locations, parts, size = {}, [], 0
            # output 相对本次请求，offset 相对分片。相同内容只需任一完整的逻辑位置。
            start = offset + part.output - part.offset
            locations[key] = start, chunk
            size += chunk.size
        if not prefetch:
            parts.append((key, part))
    if locations:
        yield locations, parts


class _Window:
    def __init__(self, file, source):
        self.file = file
        self.source = source
        self.size = file.size
        self.bundles = file.manifest.range_source

    def _fill(self, locations, media, reader):
        cache = self.bundles.cache
        allowed = self.file.name in self.bundles.archives
        found = {}
        for key in locations:
            piece = cache.recent.get(key)
            if not piece and allowed and reader.local:
                piece = reader.local.hot(key)
            if piece:
                found[key] = piece
        candidates = [k for k in locations if k not in found]
        if candidates:
            for key, piece in cache.chunks.get(candidates, reader=reader).items():
                if len(piece.body) == locations[key][1].size:
                    cache.recent.put(key, piece)
                    found[key] = piece
        if not media:
            mixed = [key for key, piece in found.items() if piece.generation]
            cache.chunks.protect(mixed)
            for key in mixed:
                cache.recent.put(key, Piece(found[key].body))
        missing = {k: span for k, span in locations.items() if k not in found}
        if missing and allowed:
            if reader.local is None:
                reader.local = LocalReader(cache)
            found.update(reader.local.read(self.file, missing))
        if missing:
            check_cancelled()
            ranges = [(start, chunk.size) for start, chunk in missing.values()]
            required = {chunk.id for _, chunk in missing.values()}
            with self.bundles.waiting(self.file.manifest, required, self.source.close):
                bodies = self.source.read_many(ranges)
            check_cancelled()
            records = dict(zip(missing, bodies, strict=True))
            generations = cache.chunks.put(records, media=media, reader=reader)
            for key, data in records.items():
                found[key] = Piece(data, generations.get(key))
                cache.recent.put(key, found[key])
        return found

    def _read(self, ranges, *, prefetch=False, prepared=None, generations=None):
        check_cancelled()
        try:
            if self.source.closed:
                raise unavailable(self.bundles.role)
            segments = _pieces(self.file, ranges, prepared)
            result = []
            for locations, parts in _batches(self.file.hash_type, segments, prefetch):
                check_cancelled()
                with reading_chunks(self.bundles.cache) as reader:
                    pieces = self._fill(locations, prepared is not None, reader)
                for key, part in parts:
                    piece = pieces[key]
                    if generations is not None and reader.db and piece.generation:
                        generations[key] = piece.generation
                    result.append(piece.body[part.offset : part.offset + part.length])
            if not prefetch:
                data = b"".join(result)
                if self.source.closed or len(data) != ranges[0][1]:
                    raise unavailable(self.bundles.role)
                return data
        except ManifestError as exc:
            raise unavailable(self.bundles.role) from exc
        finally:
            check_cancelled()

    def read_at(self, offset, length):
        return self._read([(offset, length)])

    def read(self):
        return self.read_at(0, self.size)

    def media(self, plans, *, prefetch=False, generations=None):
        """只消费目标文件已经规划的原件。预读不改变后续各位置的错误边界。"""
        ranges = [(p.span.start, p.span.length) for p in plans]
        if prefetch and sum(length for _, length in ranges) > _BATCH:
            return None
        return self._read(
            ranges, prefetch=prefetch, prepared=plans, generations=generations
        )

    def prefetch(self, ranges):
        if sum(length for _, length in ranges) <= _BATCH:
            self._read(ranges, prefetch=True)


@contextmanager
def open_file(file):
    with file.open() as source:
        yield _Window(file, source)


class VersionFiles:
    """让现有版本解析器经由同一个窗口读取 PE 尾部或 macOS 属性表。"""

    def __init__(self, manifest):
        self.files = manifest.files
        self.manifest_id = manifest.manifest_id

    def open(self, name):
        return open_file(self.files[name])
