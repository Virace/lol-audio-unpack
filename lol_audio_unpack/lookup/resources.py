"""请求内的 WAD 和媒体目录。格式库管理区间，宿主管理来源与交付。"""

import io
import os
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass
from functools import partial
from pathlib import Path

from league_tools import BNK, WAD, WPK

from ..messages import describe_error, error, error_fields, message

# 变体可能在角色名后带后缀，例如分别声明的 eventsOLD 和 audioOLD。
EVENT_BANK = re.compile(r"(.+)_events([a-z0-9]*)\.bnk", re.IGNORECASE)


class ChoiceRequired(ValueError):
    """调用方可按缺少的选择继续引导用户，无需解析错误文本。"""

    def __init__(self, field: str, code: str, **params):
        super().__init__(message(code, **params))
        self.field = field
        describe_error(self, code, params)


def record_issue(result: dict, exc: BaseException, field: str = "unresolved") -> None:
    """保留已有的字符串列表，同时提供可按界面语言重绘的原因与参数。"""
    details = error_fields(exc)
    result.setdefault(field, []).append(details["error"])
    result.setdefault(field + "_details", []).append(details)


def identity(stat):
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def check_sources(stamps):
    """核实请求记录的文件身份；独立解码进程只需这些记录，不持有 WAD。"""
    for path, before in stamps.items():
        try:
            now = identity(path.stat())
        except FileNotFoundError:
            now = None
        if now != before:
            raise error("source_changed", RuntimeError)


class Reader(io.BufferedReader):
    """统计格式库向文件请求的字节，不含系统预读。"""

    bytes_read = 0

    def read(self, size=-1):
        data = super().read(size)
        self.bytes_read += len(data)
        return data


@dataclass
class Entry:
    wad: WAD
    record: object
    origin: dict

    def open(self):
        return self.wad.open_entry(self.record)


class Client:
    """一个请求独占各 WAD，先关闭媒体目录，再关闭底层文件。"""

    def __init__(self, stack):
        self.stack = stack
        self.files = {}
        self.stamps = {}
        self.catalog = None
        self.lobby = None

    def track(self, path):
        try:
            stamp = identity(path.stat())
        except FileNotFoundError:
            stamp = None
        self.stamps[path] = stamp
        return stamp is not None

    def add(self, path):
        if not hasattr(WAD, "find_entries"):
            raise error("wad_reader_outdated", RuntimeError)
        reader = self.stack.enter_context(Reader(io.FileIO(path, "r")))
        self.stamps[path] = identity(os.fstat(reader.fileno()))
        self.files[path] = reader, self.stack.enter_context(WAD(reader))

    def check(self):
        check_sources(self.stamps)

    @property
    def bytes_read(self):
        total = sum(reader.bytes_read for reader, _ in self.files.values())
        return total + sum(
            group.bytes_read for group in (self.catalog, self.lobby) if group
        )

    def entries(self, path):
        matches = []
        for file, (_, wad) in self.files.items():
            records = wad.find_entries(path)
            if len(records) > 1:
                raise error("wad_path_collision", archive=file.name, path=path)
            if records:
                matches.append(Entry(wad, records[0], {"wad": str(file), "path": path}))
        if not matches:
            raise error("wad_entry_missing", FileNotFoundError, path=path)
        return matches

    def unique(self, path):
        matches = self.entries(path)
        if len(matches) != 1:
            raise error(
                "wad_entry_ambiguous",
                path=path,
                archives=[Path(m.origin["wad"]).name for m in matches],
            )
        return matches[0]


def recovery_error(issue: dict) -> Exception:
    """格式库的 reason 来自异常正文，只用已核实的结构化信息说明恢复失败。"""
    if (count := issue.get("candidates")) is not None:
        return error(
            "media_recovery_candidates", media_id=issue["media_id"], count=count
        )
    return error("media_recovery_failed", media_id=issue["media_id"])


@dataclass
class Clip:
    location: dict
    load: Callable[[], bytes]
    offset: int = 0

    def read(self):
        if issue := self.location.get("recovery_issue"):
            raise recovery_error(issue)
        data = self.load()
        if not data or len(data) != self.location["bytes"]:
            raise error("media_size_mismatch", EOFError, source=self.location["source"])
        return data


def media(stream, origin, stack, wanted=None, *, bulk=False):
    """只保存目录记录和读取回调。一个目录中的记录串行读取。"""
    path = origin["path"]
    blocked = {}
    if path.lower().endswith(".wpk"):
        if bulk:
            # WPK 连续读取可合并相邻片段。BNK 的子窗口每次会复位父游标。
            stream = stack.enter_context(io.BufferedReader(stream, buffer_size=65536))
        index = stack.enter_context(WPK(stream, source=path))
    else:
        if not hasattr(BNK, "recovery_issues"):
            raise error("bnk_reader_outdated", RuntimeError)
        index = stack.enter_context(BNK(stream))
        if index.files and not index.has_data:
            raise error("bnk_data_missing", path=path)
        blocked = {issue.offset: issue for issue in index.recovery_issues}
        if index.restored_crlf:
            origin["restored_crlf"] = index.restored_crlf

    source = f"{Path(origin['wad']).name}/{path}" if origin.get("wad") else path
    for item in index.files:
        if wanted is not None and item.id not in wanted:
            continue
        if isinstance(index, WPK) and item.filename.lower() != f"{item.id}.wem":
            continue
        location = {**origin, "source": source, "bytes": item.length}
        if item.offset in blocked:
            location["recovery_issue"] = asdict(blocked[item.offset])
        yield item.id, Clip(location, partial(index.read_wem, item), item.offset)


def find_media(client, banks, locations, allowed, result, *, bulk=False):
    for path in banks:
        if not path.lower().endswith((".bnk", ".wpk")) or EVENT_BANK.fullmatch(path):
            continue
        try:
            entries = client.entries(path)
        except FileNotFoundError as exc:
            record_issue(result, exc)
            continue
        for entry in entries:
            result["sources"].append(entry.origin)
            stream = client.stack.enter_context(entry.open())
            for number, clip in media(
                stream, entry.origin, client.stack, allowed, bulk=bulk
            ):
                if allowed is None or path in allowed[number]:
                    locations.setdefault(number, []).append(clip)
