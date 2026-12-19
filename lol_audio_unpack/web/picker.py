"""本机工作台的桌面操作，是否可用由服务所在的平台决定。"""

import os
import subprocess
import sys
from pathlib import Path
from threading import Lock

from ..app import diagnostics
from ..app.paths import local_path

_dialog = Lock()
_MAC_PICK = """
on run argv
    try
        if (item 1 of argv) is "client" then
            return POSIX path of (choose folder with prompt "选择 League of Legends.app 或游戏目录" with showing package contents)
        end if
        return POSIX path of (choose folder with prompt "选择本地目录")
    on error number -128
        return ""
    end try
end run
"""


def available() -> bool:
    return sys.platform in {"win32", "darwin"}


def pick(kind: str) -> str:
    """只把用户取消映射为空字符串。系统错误允许用户继续手填。"""
    if kind not in ("directory", "client"):
        raise ValueError("选择类型无效")
    if not available():
        raise ValueError("请直接输入或粘贴完整的本机目录")
    if not _dialog.acquire(blocking=False):
        raise diagnostics.Conflict("请先完成已打开的目录选择")
    try:
        if sys.platform == "win32":
            from .windows_dialog import choose

            value = choose()
        else:
            result = subprocess.run(
                ["/usr/bin/osascript", "-e", _MAC_PICK, kind],
                capture_output=True,
                check=True,
            )
            value = result.stdout.decode("utf-8").removesuffix("\n")
        return str(local_path(value)) if value else ""
    except (OSError, subprocess.CalledProcessError, UnicodeError) as exc:
        raise RuntimeError("无法使用系统选择器，请直接粘贴本地路径") from exc
    finally:
        _dialog.release()


def show(folder: str, name: str | None = None) -> bool:
    """只定位目录内的已交付音频，文件不在时仍可查看目录。"""
    if not available():
        raise ValueError("此平台请手动打开目录")
    path = local_path(folder).resolve(strict=True)
    if not path.is_dir():
        raise ValueError("请选择本机目录")
    reveal = (
        name
        and Path(name).name == name
        and Path(name).suffix.lower() in {".wav", ".wem", ".ogg"}
        and (path / name).is_file()
    )
    if sys.platform == "darwin":
        args = ["-R", path / name] if reveal else [path]
        try:
            subprocess.run(["/usr/bin/open", *args], check=True, capture_output=True)
        except (OSError, subprocess.CalledProcessError) as exc:
            raise RuntimeError("无法在 Finder 中打开目录") from exc
    elif reveal:
        os.startfile(
            Path(os.environ["SystemRoot"]) / "explorer.exe",
            arguments=f'/select,"{path / name}"',
        )
    else:
        os.startfile(path)
    return True
