"""用 uv run --locked --group package python -B tools/package_app.py 构建本机便携包。"""

import argparse
import json
import platform
import shutil
import subprocess
import sys
import sysconfig
import tarfile
import tempfile
import tomllib
from importlib.metadata import distribution
from pathlib import Path, PurePosixPath
from zipfile import ZipFile

from cx_Freeze import ConstantsModule, Executable, Freezer
from packaging.version import Version
from setuptools import Distribution

ROOT = Path(__file__).resolve().parents[1]
LAUNCHERS = ROOT / "tools" / "freeze"
PACKAGE = Path("lol_audio_unpack")
WEB = PACKAGE / "web"
PROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]


class PortableConstants(ConstantsModule):
    """保留运行时常量，省去 cx_Freeze 默认写入的构建机名和时间戳。"""

    def create(self, tmp_path, modules):
        path = tmp_path / f"{self.module_name}.py"
        lines = [f"{key} = {value!r}" for key, value in self.values.items()]
        path.write_text("\n".join(lines), encoding="utf-8")
        return path


def filter_metadata(library: Path) -> None:
    """运行时只需发行包元数据。安装记录含本地依赖路径和 uv 缓存信息。"""
    filtered = library.with_suffix(".tmp")
    with ZipFile(library) as original, ZipFile(filtered, "x") as result:
        for entry in original.infolist():
            path = PurePosixPath(entry.filename)
            if path.parent.name.endswith(".dist-info") and path.name != "METADATA":
                continue
            result.writestr(entry, original.read(entry))
    filtered.replace(library)


def archive_package(target: Path) -> Path:
    if sys.platform == "win32":
        return Path(shutil.make_archive(str(target), "zip", target.parent, target.name))

    def portable_mode(info: tarfile.TarInfo) -> tarfile.TarInfo:
        # WSL 挂载的 Windows 卷上，普通文件也可能带有全部执行和写入权限。
        if info.isfile():
            info.mode = 0o755 if info.name in entries else 0o644
        elif info.isdir():
            info.mode = 0o755
        info.uid = info.gid = 0
        info.uname = info.gname = ""
        return info

    entries = {f"{target.name}/{exe}" for exe in ("lau", "lau-web")}
    archive = Path(f"{target}.tar.gz")
    with tarfile.open(archive, "x:gz") as stream:
        stream.add(target, arcname=target.name, filter=portable_mode)
    return archive


def copy_file(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)


def build_workbench(source: Path) -> None:
    """在独立目录安装锁定依赖并生成页面，避免清空开发中的依赖和页面。"""
    npm = shutil.which("npm")
    if not npm:
        raise SystemExit("完整版需要 npm。仅构建命令行可指定 --variant cli")
    for name in ("hero_keywords.json", "search_terms.json"):
        copy_file(ROOT / WEB / name, source / WEB / name)
    for file in (ROOT / PACKAGE / "i18n" / "workbench").glob("*.json"):
        copy_file(file, source / file.relative_to(ROOT))
    frontend = source / "frontend"
    for name in ("src", "public"):
        shutil.copytree(ROOT / "frontend" / name, frontend / name)
    for name in (
        "package.json",
        "package-lock.json",
        "tsconfig.json",
        "index.html",
        "vite.config.js",
    ):
        copy_file(ROOT / "frontend" / name, frontend / name)
    subprocess.run([npm, "ci", "--no-audit", "--no-fund"], cwd=frontend, check=True)
    subprocess.run([npm, "run", "build"], cwd=frontend, check=True)


def copy_licenses(target: Path, frontend: Path | None) -> None:
    copy_file(ROOT / "LICENSE", target / "LICENSE")
    licenses = target / "licenses"
    python = Path(sys.base_prefix) / "LICENSE.txt"
    if not python.is_file():
        python = Path(sysconfig.get_path("stdlib")) / "LICENSE.txt"
    copy_file(python, licenses / "python" / "LICENSE.txt")
    for name in ("league-tools", "pyvgmstream", "xxhash"):
        for file in distribution(name).files or ():
            if len(file.parts) > 2 and file.parts[1] == "licenses":
                copy_file(file.locate(), licenses.joinpath(name, *file.parts[2:]))
    if frontend:
        packages = json.loads((frontend / "package-lock.json").read_bytes())["packages"]
        for name, details in packages.items():
            if not name or details.get("dev"):
                continue
            for file in (frontend / name).glob("*"):
                if file.is_file() and file.name.lower().startswith(
                    ("license", "notice", "copying")
                ):
                    copy_file(
                        file,
                        licenses
                        / "frontend"
                        / file.relative_to(frontend / "node_modules"),
                    )


def freeze(source: Path, target: Path, full: bool, version: str) -> None:
    executables = [Executable(LAUNCHERS / "cli.py", target_name="lau")]
    excludes = ["tkinter", "unittest", "setuptools", "pip"]
    if full:
        executables.append(
            Executable(LAUNCHERS / "workbench.py", target_name="lau-web")
        )
    else:
        excludes.append("lol_audio_unpack.web")
    metadata = Distribution(
        {
            "name": PROJECT["name"],
            "version": version,
            "description": PROJECT["description"],
            "author": PROJECT["authors"][0]["name"],
        }
    ).metadata
    Freezer(
        executables,
        metadata=metadata,
        constants_module=PortableConstants(metadata.version),
        path=[str(source), *sys.path],
        target_dir=target,
        excludes=excludes,
        replace_paths=[("*", "")],
        include_msvcr=sys.platform == "win32",
        silent=1,
    ).freeze()
    if sys.platform == "linux":
        # 只检查解码扩展。使用系统 Vorbis 会让不同机器上的 PCM 再次出现差异。
        (native,) = (target / "lib" / "pyvgmstream").glob("_native*.so")
        dynamic = subprocess.check_output(["readelf", "-d", native])
        if b"libvorbis" in dynamic or b"libogg" in dynamic:
            raise RuntimeError(f"{native} 仍动态链接 Vorbis 或 Ogg")
    filter_metadata(target / "lib" / "library.zip")
    copy_licenses(target, source / "frontend" if full else None)
    for exe in executables:
        subprocess.run(
            [target / exe.target_name, "--help"], stdout=subprocess.DEVNULL, check=True
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--variant", choices=("cli", "full", "both"), default="both")
    parser.add_argument(
        "--release-tag", help="用发版标签设置包名与版本，例如 v4.0.0-pre.1"
    )
    args = parser.parse_args()
    version = PROJECT["version"]
    if args.release_tag:
        version = args.release_tag.removeprefix("v")
        try:
            Version(version)
        except ValueError:
            parser.error(f"无法从标签解析版本 {args.release_tag!r}")
    system = sysconfig.get_platform()
    if sys.platform == "darwin":
        system = f"macos-{platform.machine()}"
    variants = ("cli", "full") if args.variant == "both" else (args.variant,)
    # cx_Freeze 会清空目标目录。只向全新的构建目录写入，成品目录只接收压缩包。
    builds = ROOT / ".temp" / "pack-v4"
    builds.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="build-", dir=builds))
    source = work / "src"
    # cx_Freeze 自动递归复制包数据。只带入代码和本次构建的工作台资源。
    for file in (ROOT / PACKAGE).rglob("*.py"):
        copy_file(file, source / file.relative_to(ROOT))
    # CLI、独立 API 和工作台都需要错误说明、事件标签和技能词。页面构建也从这里导入。
    for folder in ("i18n", "lookup"):
        for file in (ROOT / PACKAGE / folder).glob("*.json"):
            copy_file(file, source / file.relative_to(ROOT))
    output = ROOT / "dist"
    output.mkdir(exist_ok=True)
    for variant in variants:
        # 同时构建时先冻结 CLI，再将工作台专用文案和页面加入暂存目录。
        if variant == "full":
            build_workbench(source)
        name = f"{PROJECT['name']}-{version}-{system}-{variant}"
        target = work / name
        freeze(source, target, variant == "full", version)
        archive = archive_package(target)
        print(archive.replace(output / archive.name), flush=True)


if __name__ == "__main__":
    main()
