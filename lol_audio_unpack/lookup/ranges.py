"""复用本次查询已验证的未压缩条目。只缓存位置，不跨请求借用文件或解析器。"""

import os
from collections import defaultdict
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from league_tools import BNK, EntryWindow

from ..messages import error, known_error_code
from .game_files import GamePath
from .resources import Clip, identity


@dataclass(frozen=True, slots=True)
class Region:
    file: Path | str
    start: int
    length: int
    bank: bool


def positions(client, locations):
    """只取当前声明中可唯一定位的原始区间。压缩、恢复和大厅仍走原有格式入口。"""
    regions = {}
    result = {}
    for number, clips in locations.items():
        for clip in clips:
            loc = clip.location
            if loc.get("lobby") or "restored_crlf" in loc or "recovery_issue" in loc:
                continue
            path = loc["path"]
            if path not in regions:
                regions[path] = {
                    entry.origin["wad"]: Region(
                        entry.origin["wad"],
                        entry.record.offset,
                        entry.record.size,
                        path.lower().endswith(".bnk"),
                    )
                    for entry in client.entries(path)
                    if entry.record.type == 0
                    and entry.record.size == entry.record.compressed_size
                }
            region = regions[path].get(loc["wad"])
            if region is None:
                continue
            key = number, loc["source"]
            # 同容器同号的位置无法凭请求中的二元组消歧，不能复用任一位置。
            result[key] = (
                None if key in result else (region, loc, clip.offset, clip.span)
            )
    return result


def prefetch_media(client, pairs):
    """只合并本批确实缺失的原件。未压缩 WPK 的媒体偏移相对于整个条目。"""
    locations = defaultdict(list)
    for number, clip in pairs:
        if clip.read_prefix is not None:
            locations[number].append(clip)
    if not locations:
        return
    files = {str(path): path for path in client.files if isinstance(path, GamePath)}
    requests = defaultdict(list)
    for address in positions(client, locations).values():
        if not address:
            continue
        region, loc, offset, _ = address
        length = loc["bytes"]
        if (
            region.file in files
            and not region.bank
            and 0 <= offset < offset + length <= region.length
        ):
            requests[files[region.file]].append((region.start + offset, length))
    for path, ranges in requests.items():
        if len(ranges) > 1:
            try:
                path.prefetch(ranges)
            except ValueError as exc:
                # 传输层已记住本次失败的片。逐位置交付时只让需要这些片的项失败。
                if known_error_code(exc) != "unavailable":
                    raise


class Reads:
    """一批请求内每个 WAD 只打开一次。使用独立文件描述符，不预读相邻的音频。"""

    def __init__(self, stack, stamps):
        self.stack = stack
        self.stamps = stamps
        # 缓存位置只保存稳定标识。读取时必须重新从本次已核验的来源取得窗口。
        self.paths = {str(path): path for path in stamps}
        self.files = {}
        self.banks = {}

    def clip(self, address, number):
        region, loc, offset, span = address
        load = partial(self._load, region, number, offset, loc["bytes"])
        return Clip(loc, load, offset, span=span)

    def read_region(self, region: Region) -> bytes:
        """整条读取已核实位置的原始字节，按本次请求的文件身份重新打开。"""
        return self._read(region, 0, region.length)

    def _read(self, region, offset, length):
        if offset < 0 or length < 0 or offset + length > region.length:
            raise error("wad_media_out_of_range")
        path = self.paths.get(str(region.file))
        if path is None or self.stamps[path] is None:
            raise error("source_changed")
        file = self.files.get(path)
        if file is None:
            if isinstance(path, GamePath):
                file = path.open_window(self.stack)
            else:
                file = self.stack.enter_context(path.open("rb", buffering=0))
                if identity(os.fstat(file.fileno())) != self.stamps[path]:
                    raise error("source_changed")
            self.files[path] = file
        file.seek(region.start + offset)
        data = file.read(length)
        if len(data) != length:
            raise error("media_truncated", EOFError)
        return data

    def _load(self, region, number, offset, length):
        if not region.bank:
            # WPK 目录给出的偏移相对于整个条目。
            return self._read(region, offset, length)
        # BNK 的偏移只相对于 DATA，不推测段头长度或依赖库的内部字段。
        bank = self.banks.get(region)
        if bank is None:
            window = EntryWindow(region.length, partial(self._read, region))
            bank = self.stack.enter_context(BNK(window))
            self.banks[region] = bank
        return bank.read_wem(number)
