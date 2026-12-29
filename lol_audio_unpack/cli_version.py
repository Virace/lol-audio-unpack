"""只读本机的构建和安装记录。帮助不启动服务、不运行 Git，也不读用户偏好。"""

import json
import re
import sys
from functools import cache
from pathlib import Path


@cache
def version() -> str:
    if getattr(sys, "frozen", False):
        from BUILD_CONSTANTS import LAU_SERVER_VERSION

        return LAU_SERVER_VERSION
    import tomllib

    # 保留预览版标签拼写，不能用安装元数据规范化后的版本代替。
    project = Path(__file__).resolve().parents[1] / "pyproject.toml"
    return tomllib.loads(project.read_text("utf-8"))["project"]["version"]


def _revision(value):
    if isinstance(value, str) and re.fullmatch("[0-9a-fA-F]{7,64}", value):
        return f" ({value[:7]})"
    return ""


def _workbench():
    if getattr(sys, "frozen", False):
        root = Path(sys.executable).resolve().parent
        record = json.loads((root / "BUILD.json").read_bytes())["workbench"]
    else:
        root = Path(__file__).resolve().parents[1] / ".cache/workbench"
        slot = json.loads((root / "state.json").read_bytes())["current"]
        if not isinstance(slot, str) or not re.fullmatch(r"[\w-]+", slot):
            return None
        record = json.loads((root / slot / "workbench-lock.json").read_bytes())
    manifest = record["manifest"]
    return manifest["web"] + _revision(manifest.get("commit"))


def header(text):
    revision = ""
    if getattr(sys, "frozen", False):
        import BUILD_CONSTANTS

        revision = _revision(getattr(BUILD_CONSTANTS, "LAU_SERVER_REVISION", None))
    web = text("未安装", "not installed")
    folder = Path(__file__).resolve().parent / "web/dist"
    if (
        not (folder.is_symlink() or folder.is_junction())
        and (folder / "index.html").is_file()
    ):
        unavailable = text("版本未知", "version unknown")
        try:
            web = _workbench() or unavailable
        except OSError, ValueError, KeyError, TypeError, AttributeError:
            web = unavailable
    return f"Lol Audio Unpack {version()}{revision} · Workbench {web}"
