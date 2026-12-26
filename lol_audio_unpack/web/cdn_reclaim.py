"""只在当前目标内积累已提交的覆盖证据，分片回收不触碰原件或媒体库索引。"""

from collections import OrderedDict
from dataclasses import dataclass
from functools import cache

from ..app.library import Objects, versions
from .cdn_files import _key
from .cdn_index import read_object
from .manifest_sessions import check_cancelled, release_chunks


@dataclass(frozen=True, slots=True)
class _Portion:
    start: int
    end: int
    padding: int
    locator: bytes
    size: int
    digest: str


def _covered(portions, body):
    """按并集推进。空隙两侧必须都是已提交的相邻原件，且目录证明对齐、实际字节全零。"""
    cursor = padding = 0
    for part in sorted(portions, key=lambda p: p.start):
        if part.start > cursor and (
            part.start != cursor + padding or any(body[cursor : part.start])
        ):
            return False
        if part.end > cursor:
            cursor, padding = part.end, part.padding
    return cursor == len(body)


class Coverage:
    """只考虑仍驻留热缓存的同一世代。跨容器、旧片和用途不明的片保留。"""

    def __init__(self, media, objects):
        self.media = media
        self.objects = objects
        self.cache = media.cache
        self.library = self.cache.library_generation
        self.pending = OrderedDict()
        self.confirmed = []

    def committed(self, records):
        """同一分片在不同文件或不同逻辑位置出现时，分别证明，不能拼出完整覆盖。"""
        for read, digest in records:
            if not read.generations:
                continue
            plan, span = read.plan, read.plan.span
            for part in plan.parts:
                key = _key(plan.file.hash_type, part.chunk)
                token = read.generations.get(key)
                if not isinstance(token, bytes) or len(token) != 16:
                    continue
                start = span.start + part.output - part.offset
                origin = key, token, plan.file, span.container, start
                portions = self.pending.setdefault(origin, set())
                padding = (
                    span.padding if part.output + part.length == span.length else 0
                )
                portions.add(
                    _Portion(
                        part.offset,
                        part.offset + part.length,
                        padding,
                        plan.key,
                        span.length,
                        digest,
                    )
                )
                self.pending.move_to_end(origin)
                # 不跨任务积累，异常碎片化的容器回到普通预算。
                if len(portions) > 4096:
                    self.pending.pop(origin)
                if len(self.pending) > 256:
                    self.pending.popitem(last=False)

    def _complete(self):
        for origin, portions in list(self.pending.items()):
            key, token, *_ = origin
            piece = self.cache.recent.get(key)
            if not piece or piece.generation != token:
                self.pending.pop(origin)
            elif _covered(portions, piece.body):
                self.pending.pop(origin)
                yield key, token, portions

    def _verified(self, ready, matches):
        """只重验即将失去分片副本的原件。跨片、重复位置共用一次结果。"""
        try:
            versions(self.objects.root.parent)
            objects = Objects(self.objects.root)
        except OSError, ValueError:
            return {}

        @cache
        def available(digest, size):
            check_cancelled()
            return read_object(objects, digest, size) is not None

        return {
            key: token
            for key, token, parts in ready
            if all(
                matches.get(p.locator) == p.digest and available(p.digest, p.size)
                for p in parts
            )
        }

    def finish_group(self):
        """上一批已消费才能释放。只查拟回收的记录，发布失败或索引已变就放弃。"""
        if self.library is not self.cache.library_generation:
            self.pending.clear()
            self.confirmed.clear()
            return
        if self.confirmed:
            self.media.backfill(self.confirmed)
            self.confirmed.clear()
        ready = list(self._complete())
        if not ready:
            return
        matches = self.cache.index.lookup(
            {(p.locator, p.size) for _, _, parts in ready for p in parts}
        )
        release = self._verified(ready, matches)
        if release and self.library is self.cache.library_generation:
            release_chunks(self.cache, release)
