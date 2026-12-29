"""请求内的 WAD 和媒体目录。格式库管理区间，宿主管理来源与交付。"""

import re
import stat
from collections.abc import Callable
from dataclasses import asdict, dataclass
from functools import partial
from pathlib import Path

from league_tools import BNK, WAD, WPK, FormatError

from ..failures import stop_reason
from ..messages import describe_error, error, error_fields, known_error_code, message
from .game_files import GamePath
from .media_span import MediaSpan, alignment_gaps, media_span, payload_start

# 变体可能在角色名后带后缀，例如分别声明的 eventsOLD 和 audioOLD。
EVENT_BANK = re.compile(r"(.+)_events([a-z0-9]*)\.bnk", re.IGNORECASE)
ARCHIVE_ERRORS = frozenset(
    {"game_archive_missing", "game_archive_empty", "game_archive_invalid"}
)


def audio_container(path):
    return path.lower().endswith((".bnk", ".wpk")) and not EVENT_BANK.fullmatch(path)


class ChoiceRequired(ValueError):
    """调用方可按缺少的选择继续引导用户，无需解析错误文本。"""

    def __init__(self, field: str, code: str, **params):
        super().__init__(message(code, **params))
        self.field = field
        describe_error(self, code, params)


def record_issue(result: dict, exc: BaseException, field: str = "unresolved") -> None:
    """保留已有的字符串列表，同时提供可按界面语言重绘的原因与参数。"""
    if stop_reason(exc):
        raise exc
    details = error_fields(exc)
    result.setdefault(field, []).append(details["error"])
    result.setdefault(field + "_details", []).append(details)


def selection_issue(result: dict, exc: BaseException, **scope) -> None:
    """记录不妨碍其他选择的缺项。预检和实际查找遇到同一项时只报一次。"""
    if stop_reason(exc):
        raise exc
    details = error_fields(exc)
    issues = result.setdefault("issues", [])
    for issue in issues:
        if (
            issue["error_code"] == details["error_code"]
            and issue.get("error_params") == details["error_params"]
            and all(issue.get(key, value) == value for key, value in scope.items())
        ):
            issue.update(scope)
            break
    else:
        issues.append(dict(details, **scope))
    result["status"] = "partial"


def check_archive(path) -> None:
    """预检只查本机文件属性或清单声明大小，不打开 WAD 或下载文件头。"""
    if isinstance(path, GamePath):
        entry = path.tree.files.get(path.path)
        size = entry.size if entry else None
    else:
        try:
            info = path.stat()
            size = info.st_size if stat.S_ISREG(info.st_mode) else None
        except FileNotFoundError:
            size = None
    if size is None:
        raise error("game_archive_missing", FileNotFoundError, archive=path.name)
    if not size:
        raise error("game_archive_empty", archive=path.name)


def open_archive(client, path) -> None:
    """只在实际读取时解析包头，不把单条媒体错误归因于整个包。"""
    try:
        client.add(path)
    except FormatError as exc:
        check_archive(path)
        raise error("game_archive_invalid", archive=path.name) from exc
    except FileNotFoundError as exc:
        raise error(
            "game_archive_missing", FileNotFoundError, archive=path.name
        ) from exc


def remember_archive_error(client, path, exc, failures):
    """同批共用资料包故障。单条读取失败不能记为整包不可用。"""
    client.check_active()
    if stop_reason(exc):
        raise exc
    code = known_error_code(exc)
    if code not in ARCHIVE_ERRORS:
        return False
    if path not in client.stamps:
        client.track(path)
    failures[path] = code
    return True


def identity(stat):
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def _stamp(path):
    if isinstance(path, GamePath):
        return path.stamp()
    try:
        return identity(path.stat())
    except FileNotFoundError:
        return None


def check_sources(stamps):
    """核实请求记录的文件身份；独立解码进程只需这些记录，不持有 WAD。"""
    for path, before in stamps.items():
        if _stamp(path) != before:
            raise error("source_changed", RuntimeError)


@dataclass
class Entry:
    wad: WAD
    record: object
    origin: dict

    def open(self):
        return self.wad.open_entry(self.record)

    def read(self) -> bytes:
        """整条读取并校验所有分块。媒体目录和局部试听仍用 open。"""
        return self.wad.read_entry(self.record)


class Client:
    """一个请求独占各 WAD，先关闭媒体目录，再关闭底层文件。"""

    def __init__(self, stack):
        self.stack = stack
        self.files = {}
        self._borrowed = set()
        self.voice_pack = None
        self.windows = []
        self.media_bytes = 0
        self.retry_media = False
        self.stamps = {}
        self.catalog = None
        self.lobby = None

    def track(self, path):
        stamp = _stamp(path)
        self.stamps[path] = stamp
        return stamp is not None

    def add(self, path):
        if isinstance(path, GamePath):
            window = path.open_window(self.stack)
            self.files[path] = self.stack.enter_context(WAD(window, name=path.name))
            self.windows.append(window)
            self.track(path)
            return
        wad = self.stack.enter_context(WAD(path))
        # 从实际打开的句柄取身份，后续仍按路径复核，能识别同名替换。
        self.stamps[path] = tuple(wad.file_identity)
        self.files[path] = wad

    def borrow(self, owner, path):
        """同次查询借用已打开的资料包。关闭句柄和统计读取量仍由持有方负责。"""
        self.files[path] = owner.files[path]
        self.stamps[path] = owner.stamps[path]
        self._borrowed.add(path)

    def check(self):
        check_sources(self.stamps)

    def check_active(self):
        """清单窗口的读取失败可能来自请求中断，继续下一项之前核实一次。"""
        for path in self.files:
            if isinstance(path, GamePath) and path.tree.check_cancelled:
                path.tree.check_cancelled()
                return

    @property
    def bytes_read(self):
        # 格式库只统计本机文件。区间窗口计逻辑读取量，网络传输量由清单另计。
        total = self.media_bytes + sum(
            wad.requested_bytes or 0
            for path, wad in self.files.items()
            if path not in self._borrowed
        )
        total += sum(window.requested_bytes for window in self.windows)
        return total + sum(
            group.bytes_read for group in (self.catalog, self.lobby) if group
        )

    def entries(self, path):
        matches = []
        for file, wad in self.files.items():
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

    def voice_path(self, path):
        """仅在已选英雄的配音包内核实 VO 声明，不切换语言包。"""
        locale, package = self.voice_pack
        # 10.11 简中包沿用配音目录，16.24 简中包则与 BIN 一样使用 en_US。
        prefix = "assets/sounds/wwise2016/vo/"
        key = path.lower()
        if (
            locale.lower() == "en_us"
            or not key.startswith(prefix + "en_us/")
            or not key.endswith((".bnk", ".wpk"))
        ):
            return path
        actual = path[: len(prefix)] + locale + path[len(prefix + "en_us") :]
        wad = self.files[package]
        if not wad.find_entries(actual):
            return path
        for file, archive in self.files.items():
            if archive.find_entries(path):
                raise error(
                    "wad_entry_ambiguous",
                    path=path,
                    archives=[f"{file.name}/{path}", f"{package.name}/{actual}"],
                )
        # 替换后的路径也必须能在当前查询中唯一定位，不能借用主包中的同名条目。
        self.unique(actual)
        return actual

    def prefetch(self, names, *, headers=False):
        """只合并已选 WAD 条目的区间。缺项或歧义仍由逐条读取处理。"""
        if not self.windows:
            return
        names = tuple(names)
        if len(names) < 2:
            return
        for path, wad in self.files.items():
            if not isinstance(path, GamePath):
                continue
            ranges = []
            for name in names:
                matches = wad.find_entries(name)
                if len(matches) != 1:
                    continue
                entry = matches[0]
                if entry.offset >= wad.header_size and entry.compressed_size:
                    # 容器的目录长度尚未知，只准备必读的首字节所在片。
                    ranges.append(
                        (entry.offset, 1 if headers else entry.compressed_size)
                    )
            if len(ranges) > 1:
                path.prefetch(ranges)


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
    # 仅未压缩 WPK 允许用 limit 按目录位置读取前缀，不触发整条解压。
    read_prefix: Callable[..., bytes] | None = None
    # 位置身份仍用容器的原始 offset。span 只用于当前已核实的清单文件。
    span: MediaSpan | None = None

    def read(self):
        if issue := self.location.get("recovery_issue"):
            raise recovery_error(issue)
        data = self.load()
        if not data or len(data) != self.location["bytes"]:
            raise error("media_size_mismatch", EOFError, source=self.location["source"])
        return self.span.checked(data, current=True) if self.span else data


def media(stream, origin, stack, wanted=None, *, uncompressed=False, entry=None):
    """只保存目录记录和读取回调。一个目录中的记录串行读取。"""
    path = origin["path"]
    blocked = {}
    is_wpk = path.lower().endswith(".wpk")
    if is_wpk:
        # 保留原始条目窗口，让格式库直接从本地 WAD 解析目录。
        index = stack.enter_context(WPK(stream, source=path))
    else:
        index = stack.enter_context(BNK(stream))
        if index.files and not index.has_data:
            raise error("bnk_data_missing", path=path)
        blocked = {issue.offset: issue for issue in index.recovery_issues}
        if index.restored_crlf:
            origin["restored_crlf"] = index.restored_crlf

    base = payload_start(stream, index, entry)
    gaps = alignment_gaps(index, entry, base) if base is not None else {}
    source = f"{Path(origin['wad']).name}/{path}" if origin.get("wad") else path
    # 精确事件只展开候选记录。保留同号记录在各自目录中的原序。
    records = (
        index.files
        if wanted is None
        else (item for number in wanted for item in index.find_media(number))
    )
    for item in records:
        if is_wpk and item.filename.lower() != f"{item.id}.wem":
            continue
        location = {**origin, "source": source, "bytes": item.length}
        if item.offset in blocked:
            location["recovery_issue"] = asdict(blocked[item.offset])
        load = partial(index.read_wem, item)
        prefix = load if is_wpk and uncompressed else None
        span = media_span(index, entry, base, item, gaps) if base is not None else None
        yield item.id, Clip(location, load, item.offset, read_prefix=prefix, span=span)


def _container(client, entry, locations, allowed, mapped):
    stream = client.stack.enter_context(entry.open())
    for number, clip in media(
        stream,
        entry.origin,
        client.stack,
        allowed,
        uncompressed=entry.record.type == 0,
        entry=entry.record if entry.origin["wad"] in mapped else None,
    ):
        if allowed is None or entry.origin["path"] in allowed[number]:
            locations.setdefault(number, []).append(clip)


def find_media(client, banks, locations, allowed, result, *, partial=False):
    """按容器隔离目录故障。返回未能完整读取的路径，补查不得据此推断唯一来源。"""
    mapped = {str(p) for p in client.files if isinstance(p, GamePath) and p.tree.media}
    failed = set()
    for path in banks:
        if not audio_container(path):
            continue
        try:
            entries = client.entries(path)
        except (OSError, EOFError, ValueError) as exc:
            if not partial:
                if not isinstance(exc, FileNotFoundError):
                    raise
                record_issue(result, exc)
                continue
            client.check_active()
            if isinstance(exc, FormatError):
                exc = error("media_container_invalid", path=path)
            selection_issue(result, exc, path=path)
            failed.add(path)
            continue
        for entry in entries:
            result["sources"].append(entry.origin)
            try:
                _container(client, entry, locations, allowed, mapped)
            except (OSError, EOFError, ValueError) as exc:
                if not partial or stop_reason(exc):
                    raise
                client.check_active()
                if isinstance(exc, FormatError):
                    exc = error("media_container_invalid", path=path)
                selection_issue(
                    result, exc, path=path, archive=Path(entry.origin["wad"]).name
                )
                failed.add(path)
    return failed
