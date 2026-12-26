"""由本次打开的官方 GAME 清单确定原件位置，不跨会话保存文件或访问凭据。"""

from collections import defaultdict
from dataclasses import dataclass
from struct import error as StructError

from riotmanifest import File, ManifestError

from ..lookup.media_span import MediaSpan
from .cdn_index import locator
from .manifest_sessions import check_cancelled


@dataclass(frozen=True, slots=True)
class PlannedMedia:
    file: File
    span: MediaSpan
    parts: tuple
    key: bytes

    def original(self, data):
        """BNK 中可能只有预加载前缀，不能把短片段登记成完整原件。"""
        return (
            len(data) == self.span.length
            and data[:4] == b"RIFF"
            and data[8:12] == b"WAVE"
            and int.from_bytes(data[4:8], "little") + 8 == len(data)
        )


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

    def publish(self, records):
        """此时媒体库写事务已结束。缓存发布失败只损失后续复用机会。"""
        if records:
            check_cancelled()
            self.cache.index.publish(
                [(p.key, p.span.length, digest) for p, digest in records]
            )
