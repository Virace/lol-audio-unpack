"""工作台和命令行共用目录偏好。留空始终随程序位置，不依赖启动时所在目录。"""

import os
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

from .delivery import output
from .library import directory, encode, read_json, versions


def config_dir():
    """配置随程序保存。显式指定目录时，与旧用户配置完全隔离。"""
    path = Path(os.environ.get("LAU_CONFIG_DIR", default_root().parent / "config"))
    if not path.is_absolute() or ".." in path.parts or path.drive.startswith("\\\\"):
        raise ValueError("LAU_CONFIG_DIR 必须是完整的本机目录")
    resolved = directory(path).resolve()
    if resolved.drive.startswith("\\\\"):
        raise ValueError("配置目录不能指向网络路径")
    if any((p / "library.json").is_file() for p in (resolved, *resolved.parents)):
        raise ValueError("配置目录不能放在媒体库内")
    return resolved


def _check_move(config, folder):
    # 恢复中断的迁移时，库标记可能已被移到目标目录。
    if job := config.get("moving"):
        for key in ("source", "destination"):
            if folder.is_relative_to(Path(job[key]).resolve()):
                raise ValueError("配置目录不能放在待迁移的媒体库内")


def settings(*, adopt=False):
    folder = config_dir()
    path = folder / "v4-output.json"
    if "LAU_CONFIG_DIR" not in os.environ and not path.exists():
        base = os.environ.get("LOCALAPPDATA") or Path.home() / ".config"
        legacy = Path(base) / "LolAudioUnpack" / path.name
        if legacy.exists():
            config = read_json(legacy)
            _check_move(config, folder)
            if not adopt:
                return config
            # 首次启动工作台时接续旧目录偏好，保留原文件，不覆盖另一个窗口的新设置。
            folder.mkdir(parents=True, exist_ok=True)
            try:
                with output(path, lambda: None) as file:
                    file.write(encode(config))
            except FileExistsError:
                pass
    config = read_json(path) if path.exists() else {}
    _check_move(config, folder)
    return config


def save(config):
    path = config_dir() / "v4-output.json"
    _check_move(config, path.parent)
    path.parent.mkdir(parents=True, exist_ok=True)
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


def _configured_root():
    config = settings()
    if config.get("moving"):
        raise ValueError("媒体库迁移尚未完成，请在工作台继续迁移")
    return config.get("root", "")


def layout(root=None):
    if root is None:
        root = _configured_root()
    value = str(root).strip().strip('"')
    root = Path(value) if value else default_root()
    if not root.is_absolute() or ".." in root.parts or root.drive.startswith("\\\\"):
        raise ValueError("请选择完整的本机存储位置")
    if not value and root.drive.upper() == "C:":
        raise ValueError("程序位于 C 盘，请主动选择存储位置")
    library = root if (root / "library.json").is_file() else root / "library"
    if config_dir().is_relative_to(library.resolve()):
        raise ValueError("配置目录不能放在媒体库内，请另选存储位置")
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


def prepare_output(path, *, needs_library=False):
    """离线另存只需目标目录。需登记原件时，在创建任何导出目录前校验存储位置。"""
    root = _configured_root()
    if not needs_library and not root and path != default_root() / "exports":
        return directory(path)
    paths = layout(root)
    if path == Path(paths["output"]):
        ensure_root(paths)
    return directory(path)
