"""请求内的 WAD 和媒体目录。格式库管理区间，宿主管理来源与交付。"""

import io
import os
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass
from functools import partial
from pathlib import Path

from league_tools import BNK, WAD, WPK

# 变体可能在角色名后带后缀，例如分别声明的 eventsOLD 和 audioOLD。
EVENT_BANK = re.compile(r"(.+)_events([a-z0-9]*)\.bnk", re.IGNORECASE)


class ChoiceRequired(ValueError):
    """调用方可按缺少的选择继续引导用户，无需解析错误文本。"""

    def __init__(self, field, message):
        super().__init__(message)
        self.field = field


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
            raise RuntimeError(f"查询期间来源变化，请重新查询 {path}")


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
            raise RuntimeError("需要联调版 league-tools，请按 README 更新本地构建")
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
                raise ValueError(f"{file} 内路径哈希冲突 {path}")
            if records:
                matches.append(Entry(wad, records[0], {"wad": str(file), "path": path}))
        if not matches:
            raise FileNotFoundError(f"所选对象和语言包缺少 {path}")
        return matches

    def unique(self, path):
        matches = self.entries(path)
        if len(matches) != 1:
            raise ValueError(f"来源歧义 {path} {[m.origin['wad'] for m in matches]}")
        return matches[0]


@dataclass
class Clip:
    location: dict
    load: Callable[[], bytes]
    offset: int = 0

    def read(self):
        if issue := self.location.get("recovery_issue"):
            raise ValueError(
                f"媒体 {issue['media_id']} 无法唯一恢复，{issue['reason']}"
            )
        data = self.load()
        if not data or len(data) != self.location["bytes"]:
            raise EOFError(f"WEM 为空或长度不符 {self.location['source']}")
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
            raise RuntimeError(
                "请执行 uv sync --locked --reinstall-package league-tools 更新 BNK 接口"
            )
        index = stack.enter_context(BNK(stream))
        if index.files and not index.has_data:
            raise ValueError(f"BNK 有 DIDX，缺少 DATA {path}")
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
            result.setdefault("unresolved", []).append(str(exc))
            continue
        for entry in entries:
            result["sources"].append(entry.origin)
            stream = client.stack.enter_context(entry.open())
            for number, clip in media(
                stream, entry.origin, client.stack, allowed, bulk=bulk
            ):
                if allowed is None or path in allowed[number]:
                    locations.setdefault(number, []).append(clip)
