"""工作台和命令行共用目录偏好。留空始终随程序位置，不依赖启动时所在目录。"""

import os
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

from .library import directory, encode, read_json, versions


def _config():
    base = os.environ.get("LOCALAPPDATA") or Path.home() / ".config"
    return Path(base) / "LolAudioUnpack" / "v4-output.json"


def settings():
    path = _config()
    return read_json(path) if path.exists() else {}


def save(config):
    path = _config()
    directory(path.parent).mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete_on_close=False) as file:
        file.write(encode(config))
        file.flush()
        os.fsync(file.fileno())
        file.close()
        Path(file.name).replace(path)


def default_root():
    base = (
        Path(sys.executable).resolve().parent
        if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parents[2]
    )
    return base / "output"


def layout(root=None):
    if root is None:
        config = settings()
        if config.get("moving"):
            raise ValueError("媒体库迁移尚未完成，请在工作台继续迁移")
        root = config.get("root", "")
    value = str(root).strip().strip('"')
    root = Path(value) if value else default_root()
    if not root.is_absolute() or ".." in root.parts or root.drive.startswith("\\\\"):
        raise ValueError("请选择完整的本机输出目录")
    if not value and root.drive.upper() == "C:":
        raise ValueError("程序位于 C 盘，请主动选择输出目录")
    library = root if (root / "library.json").is_file() else root / "library"
    return {"root": str(root), "library": str(library), "output": str(root / "exports")}


def validate(value):
    paths = layout(value)
    for folder in paths.values():
        path = directory(Path(folder))
        if path.exists() and not path.is_dir():
            raise ValueError(f"目录位置已被文件占用 {path}")
    library = Path(paths["library"])
    if library.exists() and any(library.iterdir()):
        versions(library)
    return paths


def ensure_root(paths):
    root = directory(Path(paths["root"]))
    root.mkdir(parents=True, exist_ok=True)
    return root


def prepare_output(path):
    paths = layout()
    if path == Path(paths["output"]):
        ensure_root(paths)
    return directory(path)
