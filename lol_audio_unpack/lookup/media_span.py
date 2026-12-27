"""只给未压缩、未改写、可唯一定位的媒体记录提供 WAD 内的直接读取范围。"""

from collections.abc import Callable
from dataclasses import dataclass, field
from hashlib import sha256
from struct import Struct

from league_tools import WPK

from ..messages import error

_HEADER = Struct("<4sI")


@dataclass(frozen=True, slots=True)
class MediaSpan:
    start: int
    length: int
    container: int
    padding: int = 0
    # 仅本次来源的补查候选带独立核实的原件摘要，不写入目录响应或持久索引。
    expected: str | None = None
    recheck: Callable | None = field(default=None, compare=False, repr=False)

    def checked(self, data, *, current=False):
        if self.expected and sha256(data).hexdigest() != self.expected:
            # 只为当前来源重新查找。试听缓冲和旧登记冲突都不能换成另一份字节。
            if current and self.recheck:
                return self.recheck(self)
            raise error("source_changed" if current else "original_source_changed")
        return data


def _data_section(stream, size, count):
    """DIDX 的偏移从 DATA 正文起算。仅接受可独立确认的连续三段布局。"""
    cursor = stream.tell()
    position = 0
    try:
        for tag in (b"BKHD", b"DIDX", b"DATA"):
            if position + _HEADER.size > size:
                return None
            stream.seek(position)
            raw = stream.read(_HEADER.size)
            if len(raw) != _HEADER.size:
                return None
            name, length = _HEADER.unpack(raw)
            if name != tag or (tag == b"DIDX" and length != count * 12):
                return None
            position += _HEADER.size + length
        if position == size:
            return position - length
    finally:
        stream.seek(cursor)
    return None


def payload_start(stream, index, entry):
    """复用格式库已解析的记录。特殊布局继续由原读取器处理。"""
    if entry is None or entry.type != 0 or entry.compressed_size != entry.size:
        return None
    if isinstance(index, WPK):
        return 0 if index.complete else None
    if index.restored_crlf or index.recovery_issues or not index.has_data:
        return None
    return _data_section(stream, entry.size, len(index.files))


def alignment_gaps(index, entry, base):
    """仅相邻且不重叠的目录项可以证明其间没有别的载荷。实际零字节另行核对。"""
    files = index.files
    if not files:
        return {}
    limit = entry.size - base
    alignment = 16
    boundary = 0
    if isinstance(index, WPK):
        if (
            index.version != 1
            or index.file_count != len(files)
            or len(index.offsets) != len(files)
        ):
            return {}
        # WPK v1 的偏移表指向各自的描述符。所有描述符必须位于第一份原件之前。
        boundary = 12 + len(files) * 4
        for offset, item in zip(index.offsets, files, strict=True):
            if offset < boundary:
                return {}
            boundary = offset + 12 + len(item.filename.encode("utf-16-le"))
        alignment = 8
    gaps = {}
    previous = None
    for item in sorted(files, key=lambda item: item.offset):
        end = item.offset + item.length
        if not boundary <= item.offset < end <= limit:
            return {}
        if previous is not None and item.offset == boundary + (-boundary % alignment):
            gaps[previous.offset] = item.offset - boundary
        previous = item
        boundary = end
    return gaps


def media_span(index, entry, base, item, gaps):
    if len(index.find_media(item.id)) != 1:
        return None
    start = base + item.offset
    if base <= start < start + item.length <= entry.size:
        return MediaSpan(
            entry.offset + start, item.length, entry.offset, gaps.get(item.offset, 0)
        )
    return None
