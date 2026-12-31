"""由本次打开的官方 GAME 清单确定原件位置，不跨会话保存文件或访问凭据。"""

from collections import defaultdict
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from struct import error as StructError

from riotmanifest import File, ManifestError

from ..app import paths
from ..app.library import Objects, versions
from ..lookup.media_span import MediaSpan
from ..messages import known_error_code
from .cdn_files import _key, open_file
from .cdn_index import locator, read_object
from .cdn_reclaim import Coverage
from .manifest_sessions import check_cancelled, reading_chunks


@dataclass(frozen=True, slots=True)
class PlannedMedia:
    file: File
    span: MediaSpan
    parts: tuple
    key: bytes

    def resident(self):
        """单条只读命中内存中的目录片时，无需再开分片库。可回收的正文仍需读者锁。"""
        if len(self.parts) != 1:
            return None
        part = self.parts[0]
        key = _key(self.file.hash_type, part.chunk)
        cache = self.file.manifest.range_source.cache
        piece = cache.recent.get(key) or cache.local.resident(self.file, key)
        if piece and not piece.generation:
            return piece.body[part.offset : part.offset + part.length]
        return None

    def original(self, data):
        """BNK 中可能只有预加载前缀，不能把短片段登记成完整原件。"""
        return (
            len(data) == self.span.length
            and data[:4] == b"RIFF"
            and data[8:12] == b"WAVE"
            and int.from_bytes(data[4:8], "little") + 8 == len(data)
        )


@dataclass(slots=True)
class MediaRead:
    """数据只随本批读者存在。digest 非空才表示已复核了当前库里的文件。"""

    plan: PlannedMedia
    data: bytes | None = None
    digest: str | None = None
    generations: dict = field(default_factory=dict)
    single_read: bool = False

    def read(self, client):
        check_cancelled()
        if self.data is not None:
            return self.plan.span.checked(self.data)
        data = self.plan.resident() if self.single_read else None
        if data is None:
            with open_file(self.plan.file) as source:
                data = source.media([self.plan], generations=self.generations)
        client.media_bytes += len(data)
        return self.plan.span.checked(data, current=True)


def _prefetch(reads):
    missing = defaultdict(list)
    for read in reads:
        if read.data is None:
            missing[read.plan.file].append(read.plan)
    for file, plans in missing.items():
        if len(plans) < 2:
            continue
        try:
            with open_file(file) as source:
                source.media(plans, prefetch=True)
        except ValueError as exc:
            check_cancelled()
            # 已失败的分片由传输层按任务记住。允许不依赖它们的位置继续交付。
            if known_error_code(exc) != "unavailable":
                raise


def _plan(file, requests):
    ranges = [(span.start, span.length) for _, span in requests]
    plan = file.plan(ranges)
    groups = [[] for _ in requests]
    for part in plan.parts:
        groups[part.request].append(part)
    for (index, span), parts in zip(requests, groups, strict=True):
        parts.sort(key=lambda part: part.output)
        key = locator(plan.hash_type, parts, span.length)
        yield index, PlannedMedia(file, span, tuple(parts), key)


class MediaRanges:
    """只为当前批次中可证明直接读取的位置规划一次。"""

    def __init__(self, choice):
        self.cache = choice.game.manifest.range_source.cache
        root = choice.identity
        self.files = {f"{root}/Game/{file.name}": file for file in choice.game.archives}

    def coverage(self, objects):
        return Coverage(self, objects)

    def plan(self, clips):
        groups = defaultdict(list)
        for index, clip in clips:
            span = clip.span
            if span is None or span.length != clip.location["bytes"]:
                continue
            file = self.files.get(clip.location.get("wad"))
            if file and 0 <= span.start < span.start + span.length <= file.size:
                groups[file].append((index, span))
        planned = {}
        for file, requests in groups.items():
            check_cancelled()
            try:
                planned.update(_plan(file, requests))
            except ManifestError, ValueError, StructError:
                # 辅助规划无法证明位置时，保留原有的独立读取和诊断。
                continue
        return planned

    def _reuse(self, reads, root, submit):
        requests = {(r.plan.key, r.plan.span.length) for r in reads}
        matches = self.cache.index.lookup(requests)
        if not matches:
            return
        for read in reads:
            if (expected := read.plan.span.expected) and matches.get(
                read.plan.key
            ) != expected:
                matches.pop(read.plan.key, None)
        try:
            if root is None:
                root = Path(paths.layout()["library"])
                versions(root)
            objects = Objects(root / "objects")
        except OSError, ValueError:
            return
        # 同一内容可能属于多个原始位置，仍只调度一次全量校验。
        jobs = {}
        for read in reads:
            if digest := matches.get(read.plan.key):
                key = digest, read.plan.span.length
                if key not in jobs:
                    jobs[key] = submit(read_object, objects, *key)
        verified = {key: job() for key, job in jobs.items()}
        check_cancelled()
        for read in reads:
            digest = matches.get(read.plan.key)
            if data := verified.get((digest, read.plan.span.length)):
                read.digest = digest
                read.data = data

    def prepare(self, clips, *, root=None, submit=partial, buffered=None):
        """预读与实际读取共享本批区间。先扣除同一次试听的字节和已核验的原件。"""
        plans = self.plan(clips)
        single_read = root is None and len(plans) == 1
        reads = {
            i: MediaRead(
                plan, buffered.get(i) if buffered else None, single_read=single_read
            )
            for i, plan in plans.items()
        }
        self._reuse([r for r in reads.values() if r.data is None], root, submit)
        _prefetch(reads.values())
        return reads

    def _matches(self, plan, data, absent, reader):
        """旧登记须逐段对照已有的可信完整片，不为补索引调用远程读取器。"""
        if not plan.original(data):
            return False
        for part in plan.parts:
            key = _key(plan.file.hash_type, part.chunk)
            piece = self.cache.recent.get(key)
            if piece is None:
                if key in absent:
                    return False
                piece = self.cache.chunks.get([key], reader=reader).get(key)
                if piece is None or len(piece.body) != part.chunk.size:
                    absent.add(key)
                    return False
                self.cache.recent.put(key, piece)
            chunk = memoryview(piece.body)[part.offset : part.offset + part.length]
            if chunk != memoryview(data)[part.output : part.output + part.length]:
                return False
        return True

    def backfill(self, confirmed):
        """仅复核本次已成功读出的已登记原件。不能单凭编号或摘要推断区间。"""
        plans = self.plan((i, row[0]) for i, row in enumerate(confirmed))
        matches = self.cache.index.lookup(
            {(p.key, p.span.length) for p in plans.values()}
        )
        missing = [
            (p, *confirmed[i][1:]) for i, p in plans.items() if p.key not in matches
        ]
        if missing:
            absent = set()
            with reading_chunks(self.cache) as reader:
                self.publish(
                    [
                        (p, d)
                        for p, d, data in missing
                        if self._matches(p, data, absent, reader)
                    ]
                )

    def publish(self, records):
        """此时媒体库写事务已结束。缓存发布失败只损失后续复用机会。"""
        if records:
            check_cancelled()
            self.cache.index.publish(
                [(p.key, p.span.length, digest) for p, digest in records]
            )
