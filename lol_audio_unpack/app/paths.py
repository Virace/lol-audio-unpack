"""工作台和命令行共用目录偏好。留空始终随程序位置，不依赖启动时所在目录。"""

import os
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

from .delivery import output
from .library import directory, encode, read_json, versions


def local_path(value: str | Path) -> Path:
    """工作台只接受服务所在系统的完整本机路径，不能相对服务启动目录解析。"""
    path = Path(value)
    if not path.is_absolute() or ".." in path.parts or path.drive.startswith("\\\\"):
        raise ValueError("请输入完整的本机路径，不要包含上级目录或网络共享")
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
        raise ValueError(
            "请指定唯一包含 Game/DATA/FINAL 的客户端目录，或其 Game 子目录"
        )
    return matches[0]


def same_directory(left: Path, right: Path) -> bool:
    """已有目录按文件系统身份比较，尚未创建的目录沿用本机路径语义。"""
    try:
        return left.samefile(right)
    except FileNotFoundError:
        return left.resolve() == right.resolve()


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


def _check_writable(folder: Path):
    """预检最近的已有父目录。实际创建或写入时仍以系统的结果为准。"""
    while not folder.exists() and folder.parent != folder:
        folder = folder.parent
    if not folder.is_dir():
        raise ValueError(f"不是有效的本机目录 {folder}")
    if not os.access(folder, os.W_OK | os.X_OK):
        raise PermissionError(f"目录不可写，请另选位置 {folder}")


def ensure_config(folder: Path):
    try:
        _check_writable(folder)
        folder.mkdir(parents=True, exist_ok=True)
    except PermissionError as exc:
        raise PermissionError(
            f"配置目录不可写，可用 LAU_CONFIG_DIR 指定可写位置 {folder}"
        ) from exc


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
            ensure_config(folder)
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
    ensure_config(path.parent)
    with NamedTemporaryFile(dir=path.parent, delete_on_close=False) as file:
        file.write(encode(config))
        file.flush()
        os.fsync(file.fileno())
        file.close()
        Path(file.name).replace(path)


def default_root():
    compiled = globals().get("__compiled__")
    if folder := getattr(compiled, "containing_dir", None):
        base = Path(folder).resolve()
    elif getattr(sys, "frozen", False):
        base = Path(sys.executable).resolve().parent
    else:
        base = Path(__file__).resolve().parents[2]
    if sys.platform == "darwin" and base.parts[-2:] == ("Contents", "MacOS"):
        base = base.parents[2]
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
    root = local_path(value or default_root())
    if not value and root.drive.upper() == "C:":
        raise ValueError("程序位于 C 盘，请主动选择存储位置")
    library = root if (root / "library.json").is_file() else root / "library"
    if config_dir().is_relative_to(library.resolve()):
        raise ValueError("配置目录不能放在媒体库内，请另选存储位置")
    return {"root": str(root), "library": str(library), "output": str(root / "exports")}


def validate(value, *, writable=False):
    paths = layout(value)
    for folder in paths.values():
        path = directory(Path(folder))
        if path.exists() and not path.is_dir():
            raise ValueError(f"目录位置已被文件占用 {path}")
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
        raise PermissionError(f"无法创建存储目录，请选择可写位置 {root}") from exc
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
