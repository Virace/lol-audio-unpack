"""只给未压缩、未改写、可唯一定位的媒体记录提供 WAD 内的直接读取范围。"""

from dataclasses import dataclass
from struct import Struct

from league_tools import WPK

_HEADER = Struct("<4sI")


@dataclass(frozen=True, slots=True)
class MediaSpan:
    start: int
    length: int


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


def media_span(index, entry, base, item):
    if len(index.find_media(item.id)) != 1:
        return None
    start = base + item.offset
    if base <= start < start + item.length <= entry.size:
        return MediaSpan(entry.offset + start, item.length)
    return None
