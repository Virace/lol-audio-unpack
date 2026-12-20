"""本机工作台的桌面操作，是否可用由服务所在的平台决定。"""

import os
import subprocess
import sys
from pathlib import Path
from threading import Lock

from ..app import diagnostics
from ..app.paths import local_path
from ..messages import error, message

_dialog = Lock()
_MAC_PICK = """
on run argv
    try
        set dialogPrompt to item 2 of argv
        if (item 1 of argv) is "client" then
            return POSIX path of (choose folder with prompt dialogPrompt with showing package contents)
        end if
        return POSIX path of (choose folder with prompt dialogPrompt)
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
        raise error("picker_kind_invalid")
    if not available():
        raise error("picker_not_supported")
    if not _dialog.acquire(blocking=False):
        raise error("picker_busy", diagnostics.Conflict)
    try:
        if sys.platform == "win32":
            from .windows_dialog import choose

            value = choose()
        else:
            prompt = message(
                "picker_client_title" if kind == "client" else "picker_folder_title"
            )
            result = subprocess.run(
                ["/usr/bin/osascript", "-e", _MAC_PICK, kind, prompt],
                capture_output=True,
                check=True,
            )
            value = result.stdout.decode("utf-8").removesuffix("\n")
        return str(local_path(value)) if value else ""
    except (OSError, subprocess.CalledProcessError, UnicodeError) as exc:
        raise error("picker_unavailable", RuntimeError) from exc
    finally:
        _dialog.release()


def show(folder: str, name: str | None = None) -> bool:
    """只定位目录内的已交付音频，文件不在时仍可查看目录。"""
    if not available():
        raise error("folder_open_not_supported")
    path = local_path(folder).resolve(strict=True)
    if not path.is_dir():
        raise error("local_folder_required")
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
            raise error("finder_open_failed", RuntimeError) from exc
    elif reveal:
        os.startfile(
            Path(os.environ["SystemRoot"]) / "explorer.exe",
            arguments=f'/select,"{path / name}"',
        )
    else:
        os.startfile(path)
    return True
