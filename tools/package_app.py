"""用 uv run --locked --group package python -B tools/package_app.py 构建本机便携包。"""

import argparse
import os
import shutil
import subprocess
import sys
import sysconfig
import tarfile
import tempfile
import tomllib
from importlib.metadata import distribution
from pathlib import Path, PurePosixPath
from zipfile import BadZipFile, ZipFile

from freeze.workbench import write_launcher
from release_packages import (
    LICENSES,
    PACKAGES,
    PAGE,
    SEMANTICS,
    VERIFY_PACKAGES,
    describe_build,
    filename,
    installed_dependencies,
    reuse_server,
    server_version,
    system_name,
)
from workbench_package import Bundle
from workbench_releases import load_bundle

ROOT = Path(__file__).resolve().parents[1]
ENTRY = ROOT / "tools" / "freeze" / "cli.py"
PACKAGE = Path("lol_audio_unpack")
WEB = PACKAGE / "web"
PROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]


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


def stage_workbench(source: Path, bundle: Bundle) -> None:
    """只读经过检验的工作台成品，不从本机开发中的 dist 补文件。"""
    for file in (ROOT / WEB).glob("*.json"):
        copy_file(file, source / WEB / file.name)
    for file in (ROOT / PACKAGE / "i18n" / "workbench").glob("*.json"):
        copy_file(file, source / file.relative_to(ROOT))
    bundle.extract(source / WEB / "dist", source / LICENSES)


def copy_licenses(target: Path) -> None:
    copy_file(ROOT / "LICENSE", target / "LICENSE")
    licenses = target / "licenses"
    python = Path(sys.base_prefix) / "LICENSE.txt"
    if not python.is_file():
        python = Path(sysconfig.get_path("stdlib")) / "LICENSE.txt"
    copy_file(python, licenses / "python" / "LICENSE.txt")
    for name in PACKAGES + VERIFY_PACKAGES:
        package = distribution(name)
        expected = set(package.metadata.get_all("License-File", ()))
        if name == SEMANTICS:
            expected.update(("LICENSE", "NOTICE", "THIRD_PARTY_NOTICES"))
        elif name == "riotmanifest":
            expected.update(("LICENSE", "THIRD_PARTY_NOTICES.txt"))
        elif name == "urllib3":
            expected.add("LICENSE.txt")
        for file in package.files or ():
            if len(file.parts) > 2 and file.parts[1] == "licenses":
                relative = PurePosixPath(*file.parts[2:])
                copy_file(file.locate(), licenses / name / relative)
                expected.discard(relative.as_posix())
        if expected:
            raise ValueError(f"{name} 缺少许可文件 {sorted(expected)}")


def freeze(source: Path, target: Path, record: dict) -> None:
    # 仅换 Web 时复用已有冻结程序，无须安装编译工具或重新构建原生依赖。
    from cx_Freeze import ConstantsModule, Executable, Freezer
    from setuptools import Distribution

    class PortableConstants(ConstantsModule):
        """保留运行时常量，省去 cx_Freeze 默认写入的构建机名和时间戳。"""

        def create(self, tmp_path, modules):
            path = tmp_path / f"{self.module_name}.py"
            lines = [f"{key} = {value!r}" for key, value in self.values.items()]
            path.write_text("\n".join(lines), encoding="utf-8")
            return path

    version = record["server"]
    revision = (record["server_commit"] or "")[:7]
    executable = Executable(ENTRY, target_name="lau")
    # 只读取受信任的 ASCII 域名和指定区间，不用异步批量下载、节点发现或国际化域名。
    excludes = [
        "tkinter",
        "unittest",
        "setuptools",
        "pip",
        "riotmanifest.downloader",
        "riotmanifest.edge",
        "aiohttp",
        "idna",
    ]
    metadata = Distribution(
        {
            "name": PROJECT["name"],
            "version": version,
            "description": PROJECT["description"],
            "author": PROJECT["authors"][0]["name"],
        }
    ).metadata
    Freezer(
        [executable],
        metadata=metadata,
        constants_module=PortableConstants(
            metadata.version,
            constants=[
                f"LAU_SERVER_VERSION={version!r}",
                f"LAU_SERVER_REVISION={revision!r}",
                "LAU_PACKAGE='full'",
                f"LAU_PLATFORM={system_name()!r}",
            ],
        ),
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
    copy_licenses(target)
    shutil.copytree(source / LICENSES, target / LICENSES)
    write_launcher(target, system_name())


def check_entrypoints(target: Path, record: dict) -> None:
    """从其他目录启动刚冻结的程序。换页时不执行原包提供的任何文件。"""
    windows = sys.platform == "win32"
    program = target / ("lau.exe" if windows else "lau")
    script = target / ("lau-web.bat" if windows else "lau-web")
    env = {
        **os.environ,
        "_LAU_VERIFY_NATIVE": "1",
        "LAU_CONFIG_DIR": str(target.parent / "probe config"),
    }

    def output(*args):
        return subprocess.check_output(args, cwd=target.parent, env=env, timeout=30)

    header = output(program, "--help").partition(b"\n")[0]
    expected = (
        record["server"],
        (record["server_commit"] or "")[:7],
        record["web"],
        (record["manifest"]["commit"] or "")[:7],
    )
    if not all(value.encode("ascii") in header for value in expected):
        raise ValueError("帮助首行与冻结程序及工作台的构建记录不符")
    direct = output(program, "web", "--help")
    if not direct or output(script, "--port", "0", "--headless", "--help") != direct:
        raise ValueError("启动脚本与 lau web 帮助不一致")
    invalid = subprocess.run(
        [script, "--port", "65536"],
        cwd=target.parent,
        env={**env, "ERRORLEVEL": "4"} if windows else env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=15,
        check=False,
    )
    if invalid.returncode != 2:
        raise ValueError("工作台启动脚本未正确返回参数错误码")


def stage_server(source: Path) -> None:
    # cx_Freeze 自动递归复制包数据。只带入代码和本次构建的工作台资源。
    for file in (ROOT / PACKAGE).rglob("*.py"):
        if file.is_relative_to(ROOT / WEB / "dist"):
            continue
        copy_file(file, source / file.relative_to(ROOT))
    # CLI、独立 API 和工作台共用的错误说明、事件标签和技能词。
    for folder in ("i18n", "lookup"):
        for file in (ROOT / PACKAGE / folder).glob("*.json"):
            copy_file(file, source / file.relative_to(ROOT))


def build(args: argparse.Namespace) -> None:
    version = server_version(args.release_tag)
    if not args.web_only:
        from packaging.version import Version

        Version(version)
    system = system_name()
    bundle = load_bundle(args.workbench, version)
    path = args.output / filename(version, system)
    if path.exists():
        raise FileExistsError(f"已有同名便携包，请指定新的 --output 目录 {path}")

    # cx_Freeze 会清空目标目录。只向全新目录写入，成品目录只接收完成的压缩包。
    args.work_dir.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="build lau ", dir=args.work_dir))
    target = work / path.name.removesuffix(".zip").removesuffix(".tar.gz")
    previous = None
    if args.web_only:
        previous = reuse_server(args.web_only, target, bundle)
        dependencies = previous["dependencies"]
        bundle.extract(target / PAGE, target / LICENSES)
    else:
        dependencies = installed_dependencies()
        source = work / "src"
        stage_server(source)
        stage_workbench(source, bundle)
        freeze(source, target, bundle.record)
    describe_build(target, bundle, dependencies, previous, args.web_only)
    if not args.web_only:
        check_entrypoints(target, bundle.record)
    archive = archive_package(target)
    args.output.mkdir(parents=True, exist_ok=True)
    with archive.open("rb") as src, path.open("xb") as dest:
        shutil.copyfileobj(src, dest)
    print(path, flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release-tag", help="Server 发版标签，例如 v4.0.0-pre.2")
    parser.add_argument(
        "--workbench",
        type=Path,
        required=True,
        help="工作台发布清单或锁定记录（静态 ZIP 在旁边）",
    )
    parser.add_argument(
        "--web-only",
        type=Path,
        help="仅更换工作台时提供本平台原压缩包，输出到独立目录试用",
    )
    parser.add_argument(
        "--output", type=Path, default=ROOT / "dist", help="成品输出目录"
    )
    parser.add_argument(
        "--work-dir",
        type=Path,
        default=ROOT / ".temp" / "pack-v4",
        help="构建暂存父目录",
    )
    args = parser.parse_args()
    try:
        build(args)
    except (
        OSError,
        ValueError,
        BadZipFile,
        tarfile.TarError,
        subprocess.SubprocessError,
    ) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
