"""工作台和命令行共用目录偏好。留空始终随程序位置，不依赖启动时所在目录。"""

import os
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

from ..messages import error
from .library import directory, encode, read_json, versions
from .portable import check_destination


def local_path(value: str | Path) -> Path:
    """工作台只接受服务所在系统的完整本机路径，不能相对服务启动目录解析。"""
    path = Path(value)
    if not path.is_absolute() or ".." in path.parts or path.drive.startswith("\\\\"):
        raise error("local_path_required")
    return path


def client_root(path: Path, *, require_layout=True) -> Path:
    """只在用户给出的入口附近寻找已知布局，不向上遍历或跨安装目录猜测。"""
    root = path.absolute()
    child = {"game": "Game", "leagueclient": "LeagueClient"}.get(root.name.casefold())
    bundle = root.suffix.lower() == ".app"
    if not require_layout and not child and not bundle:
        # CLI 与 API 可只查询名单，普通根目录仍按实际请求检查所需文件。
        return path
    candidates = [root]
    if child and root.is_dir():
        expected = root.parent / child
        if expected.is_dir() and root.samefile(expected):
            candidates.append(root.parent)
    elif bundle:
        candidates.append(root / "Contents/LoL")
    matches = [p for p in candidates if (p / "Game/DATA/FINAL").is_dir()]
    if len(matches) != 1:
        raise error("client_layout_invalid")
    return matches[0]


def same_directory(left: Path, right: Path) -> bool:
    """已有目录按文件系统身份比较，尚未创建的目录沿用本机路径语义。"""
    try:
        return left.samefile(right)
    except FileNotFoundError:
        return left.resolve() == right.resolve()


def config_dir():
    """配置随程序保存。只接受显式指定的其他本机目录。"""
    path = Path(os.environ.get("LAU_CONFIG_DIR", default_root().parent / "config"))
    if not path.is_absolute() or ".." in path.parts or path.drive.startswith("\\\\"):
        raise error("config_path_invalid")
    check_destination(path)
    resolved = directory(path).resolve()
    if resolved.drive.startswith("\\\\"):
        raise error("config_network_path")
    if any((p / "library.json").is_file() for p in (resolved, *resolved.parents)):
        raise error("config_inside_library")
    return resolved


def _check_writable(folder: Path):
    """预检最近的已有父目录。实际创建或写入时仍以系统的结果为准。"""
    while not folder.exists() and folder.parent != folder:
        folder = folder.parent
    if not folder.is_dir():
        raise error("local_folder_invalid", path=str(folder))
    if not os.access(folder, os.W_OK | os.X_OK):
        raise error("local_folder_read_only", PermissionError, path=str(folder))


def ensure_config(folder: Path):
    try:
        _check_writable(folder)
        folder.mkdir(parents=True, exist_ok=True)
    except PermissionError as exc:
        raise error("config_not_writable", PermissionError, path=str(folder)) from exc


def _check_move(config, folder):
    # 恢复中断的迁移时，库标记可能已被移到目标目录。
    if job := config.get("moving"):
        for key in ("source", "destination"):
            if folder.is_relative_to(Path(job[key]).resolve()):
                raise error("config_inside_migration")


def _settings(folder):
    path = folder / "v4-output.json"
    config = read_json(path) if path.exists() else {}
    _check_move(config, folder)
    return config


def settings():
    return _settings(config_dir())


def save(config):
    path = config_dir() / "v4-output.json"
    _check_move(config, path.parent)
    ensure_config(path.parent)
    with NamedTemporaryFile(dir=path.parent, delete_on_close=False) as file:
        file.write(encode(config))
        file.flush()
        os.fsync(file.fileno())
        file.close()
        Path(file.name).replace(path)


def default_root():
    if getattr(sys, "frozen", False):
        base = Path(sys.executable).resolve().parent
    else:
        base = Path(__file__).resolve().parents[2]
    if sys.platform == "darwin" and base.parts[-2:] == ("Contents", "MacOS"):
        base = base.parents[2]
    return base / "output"


def cache_dir(*, development=False, create=False):
    """缓存随程序定位，切换库、指定配置目录或尚未完成首次设置都不改变位置。"""
    root = default_root().parent / "cache"
    folders = [root, root / "dev"] if development else [root]
    target = folders[-1]
    check_destination(target)
    resolved = root.resolve()
    # 用户可直接打开库根。只在不与受保护的目录重叠时启用可回收存储。
    # 这一次打开缓存只解析一次配置目录，下一次打开仍重新核对设置。
    settings_path = config_dir()
    configured = _configured_root(_settings(settings_path))
    storage = _layout(configured, settings_path)
    for path in (
        settings_path,
        Path(storage["library"]).resolve(),
        Path(storage["output"]).resolve(),
    ):
        if path.is_relative_to(resolved) or resolved.is_relative_to(path):
            raise error("local_folder_invalid", path=str(target))
    for folder in folders:
        directory(folder, create=create)
        if (folder / "library.json").is_file():
            raise error("local_folder_invalid", path=str(folder))
    return target


def _configured_root(config):
    if config.get("moving"):
        raise error("library_migration_incomplete")
    return config.get("root", "")


def layout(root=None):
    if root is None:
        root = _configured_root(settings())
    return _layout(root)


def _layout(root, folder=None):
    value = str(root).strip().strip('"')
    root = local_path(value or default_root())
    check_destination(root)
    library = root if (root / "library.json").is_file() else root / "library"
    if library != root:
        check_destination(library)
    check_destination(root / "exports")
    if (folder or config_dir()).is_relative_to(library.resolve()):
        raise error("storage_contains_config")
    return {"root": str(root), "library": str(library), "output": str(root / "exports")}


def validate(value, *, writable=False):
    paths = layout(value)
    for folder in paths.values():
        path = directory(Path(folder))
        if path.exists() and not path.is_dir():
            raise error("folder_path_occupied", path=str(path))
        if writable:
            _check_writable(path)
    library = Path(paths["library"])
    if library.exists() and any(library.iterdir()):
        versions(library)
    return paths


def ensure_root(paths):
    root = directory(Path(paths["root"]))
    try:
        root.mkdir(parents=True, exist_ok=True)
    except PermissionError as exc:
        raise error("storage_not_writable", PermissionError, path=str(root)) from exc
    return root


def prepare_output(path, *, needs_library=False):
    """离线另存只需目标目录。需登记原件时，在创建任何导出目录前校验存储位置。"""
    check_destination(path)
    root = _configured_root(settings())
    if not needs_library:
        configured = Path(root) if root else default_root()
        if path != configured / "exports":
            return directory(path)
    paths = layout(root)
    if path == Path(paths["output"]):
        ensure_root(paths)
    return directory(path)
