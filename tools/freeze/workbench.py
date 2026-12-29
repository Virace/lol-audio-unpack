"""工作台脚本及启动器布局校验。Apple Silicon 归集在隔离环境中只加载本文件。"""

import stat
from collections.abc import Callable
from pathlib import Path
from tarfile import TarFile
from zipfile import ZipFile

RECORD = "BUILD.json"
PAGE = Path("lib/lol_audio_unpack/web/dist")
UNIFIED = "unified"
DUAL = "dual"
LAUNCHERS = {"lau", "lau-web", "lau.exe", "lau-web.exe", "lau-web.bat"}
# 让最后一条命令直接返回退出码。%errorlevel% 可能展开为调用者的同名变量。
WINDOWS_SCRIPT = (
    b'@echo off\r\nsetlocal DisableDelayedExpansion\r\n"%~dp0lau.exe" web %*\r\n'
)
POSIX_SCRIPT = b'#!/bin/sh\nexec "$(dirname "$0")/lau" web "$@"\n'
# 多读一个字节识别脚本末尾的额外内容，无需读取整个冻结程序。
HEADER_SIZE = max(len(POSIX_SCRIPT), len(WINDOWS_SCRIPT)) + 1


def write_launcher(target: Path, system: str) -> Path:
    """固定换行，不改变用户的工作目录。转发全部参数和程序退出码。"""
    windows = system == "win-amd64"
    path = target / ("lau-web.bat" if windows else "lau-web")
    with path.open("xb") as stream:
        stream.write(WINDOWS_SCRIPT if windows else POSIX_SCRIPT)
    if not windows:
        path.chmod(0o755)
    return path


def check_launchers(system: str, layout: str, entries: dict[str, bytes]) -> None:
    """核对程序文件头及完整脚本。旧 Unix 程序与新脚本同名，不能只认文件名。"""
    headers = {
        "win-amd64": (b"MZ",),
        "linux-x86_64": (b"\x7fELF",),
        "macos-arm64": (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf"),
    }
    if (
        not isinstance(system, str)
        or system not in headers
        or layout not in (UNIFIED, DUAL)
    ):
        raise ValueError("不支持的便携包平台或启动器布局")
    windows = system == "win-amd64"
    binary = "lau.exe" if windows else "lau"
    web = "lau-web"
    if windows:
        web += ".bat" if layout == UNIFIED else ".exe"
    if entries.keys() != {binary, web}:
        raise ValueError(f"启动器缺失或混用了新旧布局，预期 {binary} 和 {web}")
    if not entries[binary].startswith(headers[system]):
        raise ValueError(f"程序文件头无效 {binary}")
    if layout == DUAL:
        if not entries[web].startswith(headers[system]):
            raise ValueError(f"旧版工作台程序文件头无效 {web}")
    elif entries[web] != (WINDOWS_SCRIPT if windows else POSIX_SCRIPT):
        raise ValueError(f"工作台启动脚本内容不符 {web}")


def _entry(archive, item, *, executable: bool):
    if isinstance(archive, ZipFile):
        if (
            item.filename != item.orig_filename
            or stat.S_IFMT(item.external_attr >> 16) not in (0, stat.S_IFREG)
            or item.external_attr & 0x410
            or not item.file_size
        ):
            raise ValueError(f"包内文件无效 {item.filename}")
        return archive.open(item)
    if not item.isfile() or not item.size or (executable and not item.mode & 0o100):
        raise ValueError(f"包内文件无效 {item.name}")
    return archive.extractfile(item)


def check_archive(
    archive: ZipFile | TarFile,
    root: str,
    *,
    parse: Callable[[bytes], dict],
    allow_legacy: bool,
) -> dict:
    """只读构建记录、脚本和二进制文件头。即使试包也拒绝混入第二套启动器。"""
    windows = isinstance(archive, ZipFile)
    page = (PAGE / "index.html").as_posix()
    files = {}
    for item in archive.infolist() if windows else archive:
        path = item.orig_filename if windows else item.name
        name = path.removeprefix(root + "/")
        launcher = name.casefold() in LAUNCHERS
        if name == path or (name not in (RECORD, page) and not launcher):
            continue
        if name in files:
            raise ValueError(f"包内文件重名 {path}")
        with _entry(archive, item, executable=launcher) as source:
            files[name] = source.read() if name == RECORD else source.read(HEADER_SIZE)
    if RECORD not in files or page not in files:
        raise ValueError("便携包缺少构建记录或工作台页面")
    files.pop(page)
    build = parse(files.pop(RECORD))
    layout = build.get("launcher_layout", DUAL)
    system = build.get("platform")
    if not allow_legacy and layout != UNIFIED:
        raise ValueError("新版发行需要单程序便携包")
    if (system == "win-amd64") != windows:
        raise ValueError("压缩格式与平台不符")
    check_launchers(system, layout, files)
    return build
