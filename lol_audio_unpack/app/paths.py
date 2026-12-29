"""工作台和命令行共用目录偏好。留空始终随程序位置，不依赖启动时所在目录。"""

import os
import sys
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from ..messages import error
from .library import directory, versions

_session = ContextVar("lau_storage", default=None)


def command_path(value):
    """相对调用目录展开 ..，保留末级链接本身供写入前复核。"""
    return Path(os.path.abspath(value))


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


def audio_locales(game):
    """按基础包与配音包的配对列出语言。枚举选项不打开 WAD。"""
    champions = game / "DATA/FINAL/Champions"
    maps = game / "DATA/FINAL/Maps/Shipping"
    return sorted(
        {
            p.name.split(".")[1]
            for folder in (champions, maps)
            for p in folder.glob("*.??_??.wad.client")
            if p.is_file()
            and folder.joinpath(p.name.split(".")[0] + ".wad.client").is_file()
        }
    )


def client_locales(game):
    """精简客户端可以只有通用包。没有任何可用基础包的目录不能确认为游戏。"""
    locales = audio_locales(game)
    if not locales and not any(
        file.is_file() and file.name.count(".") == 2
        for name in ("Champions", "Maps/Shipping")
        for file in (game / "DATA/FINAL" / name).glob("*.wad.client")
    ):
        raise error("client_audio_missing")
    return locales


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
            if not isinstance(job, dict) or not isinstance(job.get(key), str):
                raise error("settings_file_invalid", file="v4-output.json")
            if folder.is_relative_to(Path(job[key]).resolve()):
                raise error("config_inside_migration")


def _settings(folder, *, keys=None):
    from .preferences import Preferences

    return Preferences(folder, (), keys=keys).storage()


def settings():
    return _settings(config_dir())


def save(config, *, previous=None):
    from .preferences import edit

    with edit() as prefs:
        prefs.save_storage(config, previous)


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
    resolved = root.resolve()
    # 用户可直接打开库根。只在不与受保护的目录重叠时启用可回收存储。
    # 导出期间沿用提交时已锁定的位置。独立打开缓存时再核对当前设置。
    settings_path = config_dir()
    storage = _session.get()
    if storage is None:
        config = _settings(settings_path, keys={"root", "output"})
        storage = _layout(_configured_root(config), settings_path, config.get("output"))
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


def layout(root=None, *, use_output=True):
    """选取保存位置。单独指定的成品目录不会改变库根或迁移范围。"""
    if root is None and use_output and (current := _session.get()) is not None:
        return current.copy()
    config = settings() if root is None or use_output else {}
    output = config.get("output") if use_output else None
    if root is None:
        return _active_layout(_configured_root(config), output)
    return _layout(root, output=output)


def _active_layout(root, output=None):
    """只补建随程序走的默认目录。已选外置位置失联时，等待重连或重新选择。"""
    paths = _layout(root, output=output)
    if root and not Path(paths["root"]).is_dir():
        raise error("previous_storage_missing")
    return paths


def _layout(root, folder=None, output=None):
    value = str(root).strip().strip('"')
    root = local_path(value or default_root())
    library = root if (root / "library.json").is_file() else root / "library"
    if (folder or config_dir()).is_relative_to(library.resolve()):
        raise error("storage_contains_config")
    return {
        "root": str(root),
        "library": str(library),
        "output": str(local_path(output) if output else root / "exports"),
    }


@contextmanager
def storage_session(*, needs_library=True, output=...):
    """一个提交只用一份位置。读锁允许并行另存和偏好更新，阻止同时迁移原件。"""
    from .preference_store import lock

    if (current := _session.get()) is not None:
        yield current.copy()
        return
    folder = config_dir()
    with lock(folder, mode="read"):
        # 省略 output 才取默认目录。单条另存和固定快照显式传 None。
        keys = {"root", "output"} if output is ... else {"root"}
        config = _settings(folder, keys=keys)
        root = _configured_root(config)
        if output is ...:
            output = config.get("output")
        if needs_library:
            current = _active_layout(root, output)
        else:
            # 指定固定快照或独立离线目录时，不要求工作台的原件库在线。
            current = _layout(root, folder, output)
        token = _session.set(current)
        try:
            yield current.copy()
        finally:
            _session.reset(token)


def validate(value, *, writable=False, use_output=True, check_output=True):
    paths = layout(value, use_output=use_output)
    for key, folder in paths.items():
        if key == "output" and not check_output:
            continue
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


def check_output_path(path):
    """配置和实际提交都检查已占用的目录，不为保存偏好创建导出目录。"""
    directory(path)
    if path.exists() and not path.is_dir():
        raise error("folder_path_occupied", path=str(path))
    _check_writable(path)


def prepare_output(path, *, needs_library=False):
    """离线另存只需目标目录。需登记原件时，在创建任何导出目录前校验存储位置。"""
    check_output_path(path)
    current = _session.get()
    if current is None:
        config = settings()
        root = _configured_root(config)
        if not needs_library and path != Path(root or default_root()) / "exports":
            return path
        current = _active_layout(root, config.get("output"))
    if path == Path(current["root"]) / "exports":
        ensure_root(current)
    return path
