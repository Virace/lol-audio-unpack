"""首次交付前只探测本次所需的目录和卷。文件发布时仍要复核路径和来源。"""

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
    if hardlink and (
        not storage or not parent or storage.stat().st_dev != parent.stat().st_dev
    ):
        raise error("hardlink_volume_mismatch")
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
