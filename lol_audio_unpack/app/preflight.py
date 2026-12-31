"""首次交付前只探测本次所需的目录和卷。文件发布时仍要复核路径和来源。"""

import os
from pathlib import Path
from tempfile import TemporaryFile

from ..messages import error
from . import paths
from .library import directory, versions


def _parent(folder: Path) -> Path:
    current = directory(folder)
    while not current.exists() and current.parent != current:
        current = current.parent
    if not current.is_dir():
        raise error("folder_path_occupied", path=str(current))
    return current


def _writable(folder: Path, parent: Path, code: str) -> None:
    try:
        with TemporaryFile(dir=parent) as probe:
            probe.write(b"\0")
            probe.flush()
    except OSError as exc:
        raise error(code, OSError, path=str(folder)) from exc


def _supports_links(parent: Path) -> bool | None:
    """只查卷的能力，不试建链接。无法取得可靠结果时保留实际创建的机会。"""
    if os.name == "nt":
        import ctypes

        kernel = ctypes.windll.kernel32
        volume = ctypes.create_unicode_buffer(32768)
        flags = ctypes.c_ulong()
        if not kernel.GetVolumePathNameW(str(parent), volume, len(volume)):
            return None
        if not kernel.GetVolumeInformationW(
            volume, None, 0, None, None, ctypes.byref(flags), None, 0
        ):
            return None
        return bool(flags.value & 0x00400000)  # FILE_SUPPORTS_HARD_LINKS
    try:
        limit = os.pathconf(parent, "PC_LINK_MAX")
    except OSError, ValueError:
        return None
    return limit > 1 if limit >= 0 else None


def _link_status(storage: Path, parent: Path) -> str:
    if storage.stat().st_dev != parent.stat().st_dev:
        return "different_volume"
    supported = _supports_links(parent)
    if supported is None:
        return "unknown"
    return "available" if supported else "unsupported"


def hardlink_status(library: Path, output: Path) -> str:
    """预览待选目录或已生效目录。路径尚未创建时按最近已有父目录判断。"""
    return _link_status(_parent(library), _parent(output))


def require_hardlink(status: str) -> None:
    if status == "different_volume":
        raise error("hardlink_volume_mismatch")
    if status == "unsupported":
        raise error("hardlink_unsupported")


def check_output(
    path: Path | None,
    *,
    library: Path | None = None,
    hardlink: bool = False,
    library_write: bool = True,
) -> None:
    """缺少目录时先试写最近的已有父目录。离线交付只需源库可读。"""
    parent = _parent(path) if path is not None else None
    storage = _parent(library) if library is not None else None
    if hardlink:
        if storage is None or parent is None:
            raise error("hardlink_volume_mismatch")
        require_hardlink(_link_status(storage, parent))
    if storage and library_write:
        if library.is_dir() and any(library.iterdir()):
            versions(library)
        _writable(library, storage, "originals_not_writable")
    if parent and (not library_write or parent != storage):
        _writable(path, parent, "export_not_writable")


def prepare_delivery(args, stack) -> None:
    """固定本次任务的原件库，切库与迁移等待写入方释放。探测和查询不占写入锁。"""
    if args.collect:
        stack.enter_context(paths.storage_session(needs_library=False, output=None))
        check_output(None, library=args.collect)
        args.collect.parent.mkdir(parents=True, exist_ok=True)
        return
    if not (args.export or args.wem or args.wav or args.play):
        return
    library = None
    if not args.offline:
        current = stack.enter_context(paths.storage_session(output=args.export))
        library = Path(current["library"])
    elif args.hardlink:
        library = args.client
    check_output(
        args.export,
        library=library,
        hardlink=args.hardlink,
        library_write=not args.offline,
    )
    if args.export:
        args.export.parent.mkdir(parents=True, exist_ok=True)
    for file in (args.wem, args.wav):
        if file is not None:
            if not file.parent.is_dir():
                raise error("export_not_writable", path=str(file.parent))
            check_output(file.parent)
