"""便携包命名、构建记录和仅替换工作台时的原件核验。"""

import json
import ntpath
import platform
import re
import shutil
import stat
import sys
import sysconfig
import tarfile
import tomllib
from base64 import urlsafe_b64encode
from hashlib import sha256
from importlib import import_module
from importlib.machinery import EXTENSION_SUFFIXES
from importlib.metadata import distribution, version
from pathlib import Path
from zipfile import ZipFile

from freeze.workbench import (
    DUAL,
    HEADER_SIZE,
    LAUNCHERS,
    PAGE,
    RECORD,
    UNIFIED,
    check_archive,
    check_launchers,
)
from workbench_package import ROOT, Bundle, parse_manifest, require
from workbench_releases import project_version, validate_lock

from lol_audio_unpack.updates import formats
from lol_audio_unpack.updates.formats import (
    PLATFORMS,
    checksum,
    filename,
)

prefix = formats.prefix

SEMANTICS = "lol-audio-event-semantics"
PACKAGES = ("league-tools", SEMANTICS, "pyvgmstream", "riotmanifest", "urllib3")
VERIFY_PACKAGES = ("cryptography", "cffi", "pycparser")
LICENSES = Path("licenses/frontend")


def server_version(tag: str | None) -> str:
    """命令行的版本参数不能代替 Web 版本选择。"""
    if not tag:
        return project_version()
    require(
        re.fullmatch(r"v?[0-9][0-9A-Za-z.+_-]*", tag)
        and not re.search(r"[-+._]web", tag, re.IGNORECASE),
        f"需要 Server 版本标签，收到 {tag!r}",
    )
    return tag.removeprefix("v")


def system_name() -> str:
    if sys.platform == "darwin":
        return f"macos-{platform.machine()}"
    return sysconfig.get_platform()


def expected_files(server: str) -> list[str]:
    return [filename(server, system) for system in PLATFORMS]


def check_names(server: str, names) -> None:
    """拒绝为同一发行混入旧包、另一个 Web 组合或不明平台的压缩包。"""
    require(server != "4.0.0-pre.1", "已发布的 pre.1 保留原件，不再签发或补传")
    expected = set(expected_files(server))
    for name in names:
        if name.endswith((".zip", ".tar.gz")):
            require(name in expected, f"计划外的便携包 {name}")


def _frozen_digest(directory: Path) -> str:
    """覆盖程序、CLI、原生扩展、运行时资源和许可。页面与其许可另按前端清单核对。"""
    digest = sha256()
    for file in sorted(directory.rglob("*"), key=lambda p: p.as_posix()):
        relative = file.relative_to(directory)
        if not file.is_file() or _replaceable(relative):
            continue
        digest.update(relative.as_posix().encode() + b"\0")
        digest.update(bytes.fromhex(checksum(file)))
    return digest.hexdigest()


def _replaceable(relative: Path) -> bool:
    return (
        relative == Path(RECORD)
        or relative.is_relative_to(PAGE)
        or relative.is_relative_to(LICENSES)
    )


def _locked_packages() -> dict:
    lock = tomllib.loads((ROOT / "uv.lock").read_text("utf-8"))
    return {entry["name"]: entry for entry in lock["package"]}


def _dependency_source(package: dict, system: str) -> dict:
    """记录 uv 安装时校验的发行文件。源码构建不以本机产生的 wheel 冒充上游发行物。"""
    platform_tag = {
        "win-amd64": r"win_amd64",
        "linux-x86_64": r"manylinux[\w.]+_x86_64",
        "macos-arm64": r"macosx_[\w.]+_arm64",
    }[system]
    matches = [
        wheel
        for wheel in package.get("wheels", ())
        if re.fullmatch(platform_tag + r"\.whl", wheel["url"].rsplit("-", 1)[1])
        or (package["name"] == "urllib3" and wheel["url"].endswith("-py3-none-any.whl"))
    ]
    kind = "wheel"
    if not matches and system == "macos-arm64" and package["name"] == SEMANTICS:
        kind = "sdist"
        if package.get(kind):
            matches = [package[kind]]
    require(
        "registry" in package["source"] and len(matches) == 1,
        f"无法在 uv.lock 中唯一确定 {system} 的 {package['name']} 发行包",
    )
    source = matches[0]
    return {
        "version": package["version"],
        kind: source["url"].rsplit("/", 1)[1],
        "hash": source["hash"],
    }


def macos_needs_rust() -> bool:
    """仅在锁文件要求用源码构建语义库时准备 Rust。"""
    return "sdist" in _dependency_source(_locked_packages()[SEMANTICS], "macos-arm64")


def _check_installation(name: str, record: dict) -> None:
    """核对实际加载的模块与安装清单，避免将同名源码目录或已替换的扩展写入成品。"""
    installed = distribution(name)
    require(
        installed.version == record["version"]
        and installed.read_text("direct_url.json") is None,
        f"{name} 并非锁定的发行包，请运行 uv sync --locked --group package",
    )
    if wheel := record.get("wheel"):
        _, python, abi, platforms = wheel.removesuffix(".whl").rsplit("-", 3)
        tags = (installed.read_text("WHEEL") or "").splitlines()
        require(
            any(f"Tag: {python}-{abi}-{tag}" in tags for tag in platforms.split(".")),
            f"{name} 的已安装 wheel 与目标平台不符",
        )
    module = name.replace("-", "_")
    if name == "urllib3":
        loaded = import_module(module)
        expected = {f"{module}/__init__.py"}
    else:
        loaded = import_module(f"{module}._native")
        expected = {f"{module}/_native{suffix}" for suffix in EXTENSION_SUFFIXES}
    path = Path(loaded.__file__).resolve()
    entry = next((f for f in installed.files or () if f.as_posix() in expected), None)
    require(
        entry is not None
        and entry.locate().resolve() == path
        and entry.hash is not None
        and entry.hash.mode == "sha256"
        and entry.hash.value
        == urlsafe_b64encode(sha256(path.read_bytes()).digest()).decode().rstrip("="),
        f"{name} 实际加载的模块与安装清单不符",
    )


def installed_dependencies() -> dict:
    """冻结前核对本机依赖。只换工作台时直接核对旧包记录。"""
    packages = _locked_packages()
    result = {"python": platform.python_version(), "cx-freeze": version("cx-freeze")}
    for name in VERIFY_PACKAGES:
        require(version(name) == packages[name]["version"], f"验签依赖与锁不符 {name}")
        result[name] = version(name)
    for name in PACKAGES:
        record = _dependency_source(packages[name], system_name())
        _check_installation(name, record)
        result[name] = record
    return result


def check_dependencies(dependencies: dict, system: str) -> None:
    """构建、归集和复用旧包时均按目标平台核对同一份锁。"""
    packages = _locked_packages()
    require(
        isinstance(dependencies, dict)
        and dependencies.get("cx-freeze") == packages["cx-freeze"]["version"]
        and isinstance(dependencies.get("python"), str)
        and dependencies["python"],
        "便携包的 Python 或 cx_Freeze 记录不完整或与锁不符",
    )
    for name in VERIFY_PACKAGES:
        if name in packages:
            require(
                dependencies.get(name) == packages[name]["version"],
                f"验签依赖与锁不符 {name}",
            )
    for name in PACKAGES:
        require(
            dependencies.get(name) == _dependency_source(packages[name], system),
            f"便携包的 {name} 记录不完整或与锁不符",
        )


def _copy_member(parts: tuple, archive, item, target: Path) -> None:
    relative = Path(*parts)
    if _replaceable(relative) and relative != Path(RECORD):
        return
    if (
        isinstance(archive, tarfile.TarFile)
        and relative.as_posix().casefold() in LAUNCHERS
    ):
        # WSL 挂载卷可能把所有落盘文件都标为可执行，先核实归档本身的权限。
        require(item.mode & 0o100, f"原便携包启动器不可执行 {relative}")
    path = target / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    source = (
        archive.open(item)
        if isinstance(archive, ZipFile)
        else archive.extractfile(item)
    )
    with source, path.open("xb") as output:
        shutil.copyfileobj(source, output)
    if isinstance(archive, tarfile.TarFile):
        path.chmod(0o755 if item.mode & 0o111 else 0o644)


def _restore(archive, target: Path, root: str) -> dict:
    """只复制同一顶层目录下的普通文件。不执行来自旧包的程序，不覆盖已有文件。"""
    seen = set()
    items = archive.infolist() if isinstance(archive, ZipFile) else archive
    for item in items:
        if isinstance(archive, ZipFile):
            if item.is_dir():
                continue
            name = item.orig_filename
            regular = (
                name == item.filename
                and stat.S_IFMT(item.external_attr >> 16) in (0, stat.S_IFREG)
                and not item.external_attr & 0x410
            )
        else:
            if item.isdir():
                continue
            name, regular = item.name, item.isfile()
        parts = name.split("/")
        require(
            regular
            and len(parts) > 1
            and parts[0] == root
            and not ntpath.isreserved(name)
            and not set(parts) & {"", ".", ".."}
            and "\\" not in name
            and ":" not in name
            and name.casefold() not in seen,
            f"原便携包文件无效或重名 {name!r}",
        )
        seen.add(name.casefold())
        _copy_member(tuple(parts[1:]), archive, item, target)
    return parse_manifest((target / RECORD).read_bytes())


def _check_directory(target: Path, system: str, layout: str) -> None:
    entries = {}
    for path in target.iterdir():
        if path.name.casefold() in LAUNCHERS:
            require(
                path.is_file()
                and not path.is_symlink()
                and (system == "win-amd64" or path.stat().st_mode & 0o100),
                f"启动文件无效 {path.name}",
            )
            with path.open("rb") as stream:
                entries[path.name] = stream.read(HEADER_SIZE)
    check_launchers(system, layout, entries)


def reuse_server(archive: Path, target: Path, bundle: Bundle) -> dict:
    """仅换页面时直接复用原冻结文件，校验原 Server 的提交、有效源码、锁和成品字节。"""
    suffix = ".zip" if sys.platform == "win32" else ".tar.gz"
    require(archive.name.endswith(suffix), "仅更新工作台需要本平台的原压缩包")
    system = system_name()
    server = bundle.record["server"]
    target.mkdir()
    root = archive.name.removesuffix(suffix)
    with (
        ZipFile(archive) if suffix == ".zip" else tarfile.open(archive, "r:gz")
    ) as source:
        previous = _restore(source, target, root)
    lock = previous.get("workbench")
    validate_lock(lock, server)
    check_dependencies(previous.get("dependencies"), system)
    require(
        previous.get("schema") == 1
        and previous.get("platform") == system
        and previous.get("server") == server
        and previous.get("web") == lock["web"]
        and "previous" not in previous
        and archive.name == filename(server, system),
        "原包与构建记录不匹配",
    )
    require(lock["web"] != bundle.web, "新旧工作台版本相同")
    _check_directory(target, system, previous.get("launcher_layout", DUAL))
    require(
        previous.get("server_payload_sha256") == _frozen_digest(target),
        "原包中的程序、业务资源或依赖已变化",
    )
    return previous


def describe_build(
    target: Path,
    bundle: Bundle,
    dependencies: dict,
    previous: dict | None,
    archive: Path | None,
) -> None:
    """归档前核对新页面与许可，记录确实内置的组件。"""
    validate_lock(bundle.record, bundle.record["server"])
    for name, data in bundle.files.items():
        kind, relative = name.split("/", 1)
        path = target / (PAGE if kind == "dist" else LICENSES) / relative
        require(path.read_bytes() == data, f"成品工作台文件不符 {name}")
    frozen = _frozen_digest(target)
    layout = previous.get("launcher_layout", DUAL) if previous else UNIFIED
    if not previous:
        _check_directory(target, system_name(), layout)
    record = {
        "schema": 1,
        "launcher_layout": layout,
        "platform": system_name(),
        "server": bundle.record["server"],
        "web": bundle.web,
        "workbench": bundle.record,
        "server_payload_sha256": frozen,
        "dependencies": dependencies,
    }
    check_dependencies(record["dependencies"], record["platform"])
    if previous and archive:
        require(previous["server_payload_sha256"] == frozen, "冻结程序发生变化")
        record["previous"] = {
            "web": previous["web"],
            "file": archive.name,
            "sha256": checksum(archive),
        }
    (target / RECORD).write_text(
        json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def read_build(path: Path, *, allow_legacy: bool = False) -> dict:
    """新归集和签验只接收单程序包。仅换页面时按原布局核验旧版双程序。"""
    windows = path.name.endswith(".zip")
    root = path.name.removesuffix(".zip" if windows else ".tar.gz")
    with ZipFile(path) if windows else tarfile.open(path, "r:gz") as archive:
        return check_archive(
            archive, root, parse=parse_manifest, allow_legacy=allow_legacy
        )
