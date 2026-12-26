"""便携包写入边界。客户端、清单和只读离线来源不受写入位置限制。"""

import os
import sys
from functools import cache
from pathlib import Path

from ..messages import error


@cache
def _protected():
    """系统卷按文件系统身份识别，用户目录还要覆盖另挂的个人卷。"""
    homes = {Path.home()}
    if sys.platform == "win32":
        import ctypes
        from uuid import UUID

        buffer = ctypes.create_unicode_buffer(32768)
        size = ctypes.windll.kernel32.GetWindowsDirectoryW(buffer, len(buffer))
        if not 0 < size < len(buffer):
            raise ctypes.WinError()
        system = [Path(buffer.value)]
        # 配置文件、桌面、文档、应用数据和媒体目录可单独重定向。DONT_VERIFY 只取路径。
        for folder in (0x28, 0x10, 0x05, 0x1A, 0x1C, 0x0D, 0x0E, 0x27):
            if (
                ctypes.windll.shell32.SHGetFolderPathW(
                    None, folder | 0x4000, None, 0, buffer
                )
                == 0
            ):
                homes.add(Path(buffer.value))
        # 下载目录没有对应的 CSIDL，使用 FOLDERID_Downloads。
        downloads = UUID("374de290-123f-4565-9164-39c4925e467b")
        value = ctypes.c_wchar_p()
        try:
            if (
                ctypes.windll.shell32.SHGetKnownFolderPath(
                    downloads.bytes_le, 0x4000, None, ctypes.byref(value)
                )
                == 0
            ):
                homes.add(Path(value.value))
        finally:
            ctypes.windll.ole32.CoTaskMemFree(value)
    else:
        import pwd

        homes.add(Path(pwd.getpwuid(os.getuid()).pw_dir))
        system = [Path("/")]
        # macOS 把可写的系统数据放在配对的 Data 卷上。
        data = Path("/System/Volumes/Data")
        if sys.platform == "darwin" and data.is_dir():
            system.append(data)
    return {p.stat().st_dev for p in system}, homes | {p.resolve() for p in homes}


def check_destination(path: Path) -> None:
    """新目录沿用最近已有父目录的卷，解析中间的符号链接和 Windows 联接。"""
    if not getattr(sys, "frozen", False):
        return
    devices, homes = _protected()
    resolved = Path(os.path.realpath(path, strict=os.path.ALLOW_MISSING))
    absolute = path.absolute()
    if any(resolved.is_relative_to(p) or absolute.is_relative_to(p) for p in homes):
        raise error("storage_location_required")
    while True:
        try:
            device = resolved.stat().st_dev
            break
        except FileNotFoundError:
            if resolved == resolved.parent:
                raise
            resolved = resolved.parent
    if device in devices:
        raise error("storage_location_required")


def connect(*args, **kwargs):
    """便携包的 SQLite 排序和临时表不落到系统临时目录。"""
    import sqlite3

    db = sqlite3.connect(*args, **kwargs)
    if getattr(sys, "frozen", False):
        db.execute("PRAGMA temp_store=MEMORY")
    return db
