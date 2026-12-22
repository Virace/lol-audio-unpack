"""准备、核验、安装和回退 LAU 工作台。除 pin 准备公开附件外，全程离线。"""

import argparse
import json
import re
import tempfile
from http.client import HTTPException
from pathlib import Path

from workbench_package import (
    MAX_MANIFEST,
    ROOT,
    WEB,
    Bundle,
    check_page,
    file_table,
    parse_manifest,
    read_bytes,
    require,
    verify_file,
)
from workbench_releases import load_bundle, pin, project_version, validate_lock

CACHE = ROOT / ".cache" / "workbench"
STATE = CACHE / "state.json"
DIST = WEB / "dist"
RECEIPT = "workbench-lock.json"


def _folder(path: Path) -> None:
    require(
        path.is_dir() and path.resolve() == path, f"工作台目录缺失或包含链接 {path}"
    )


def _state() -> dict:
    if not STATE.exists():
        return {}
    _folder(CACHE)
    return parse_manifest(read_bytes(STATE, 4096))


def _slot(name: str) -> Path:
    if isinstance(name, str) and re.fullmatch("legacy-[a-z0-9_]+", name):
        raise ValueError(
            f"旧页面缺少可核验的清单，请手动检查备份 {CACHE / name / 'dist'}"
        )
    require(
        isinstance(name, str) and re.fullmatch("install-[a-z0-9_]+", name),
        "找不到可回退的工作台版本，请用 tools/workbench.py install 安装兼容包",
    )
    directory = CACHE / name
    _folder(directory)
    return directory


def _files(folder: Path):
    _folder(folder)
    for path in folder.iterdir():
        if path.is_dir():
            yield from _files(path)
        else:
            yield path


def _verify(slot: Path, dist: Path) -> dict:
    """核对磁盘上真正生效的页面和配套许可，不依赖原始压缩包仍在本机。"""
    record = parse_manifest(read_bytes(slot / RECEIPT, MAX_MANIFEST))
    manifest = validate_lock(record)
    table = file_table(manifest["static"]["files"])
    files = {}
    for folder in (dist, slot / "licenses"):
        for path in _files(folder):
            name = path.relative_to(folder.parent).as_posix()
            require(name in table, f"安装目录包含未声明的文件 {name}")
            data = read_bytes(path, table[name]["size"])
            verify_file(table[name], data)
            files[name] = data
    require(files.keys() == table.keys(), "安装目录缺少工作台清单中的文件")
    check_page(table, files, record["web"])
    return record


def _current() -> Path | None:
    name = _state().get("current")
    if not name:
        return None
    slot = _slot(name)
    require(
        not (slot / "dist").exists(),
        "上次切换工作台时中断。解除目录占用后请运行 tools/workbench.py rollback 恢复原页面",
    )
    return slot


def verify_installed() -> dict:
    slot = _current()
    require(slot, "缺少工作台安装记录，请先运行 tools/workbench.py install")
    return _verify(slot, DIST)


def _switch(slot: Path, current: Path | None, *, recovering=False) -> None:
    """整目录切换，不向生效版本覆盖文件。保留没有发行清单的旧目录供手动恢复。"""
    _folder(WEB)
    if DIST.exists():
        _folder(DIST)
        if not current:
            current = Path(tempfile.mkdtemp(prefix="legacy-", dir=CACHE))
            print(f"原页面没有清单，将完整保留在 {current / 'dist'}")
        require(not (current / "dist").exists(), "上次安装尚未完成，原页面已保留")
    else:
        current = None
    if not recovering:
        state = {"current": slot.name, "previous": current.name if current else None}
        with tempfile.NamedTemporaryFile("w", dir=CACHE, delete=False) as stream:
            json.dump(state, stream)
    if current:
        DIST.rename(current / "dist")
    try:
        (slot / "dist").rename(DIST)
        if recovering:
            return
        try:
            Path(stream.name).replace(STATE)
        except OSError:
            DIST.rename(slot / "dist")
            raise
    except OSError:
        if current:
            try:
                (current / "dist").rename(DIST)
            except OSError as exc:
                raise OSError(
                    f"切换工作台时目录不可用，旧页面保留在 {current / 'dist'}"
                ) from exc
        raise


def install(bundle: Bundle) -> dict:
    CACHE.parent.mkdir(exist_ok=True)
    _folder(CACHE.parent)
    CACHE.mkdir(exist_ok=True)
    _folder(CACHE)
    current = _current()
    if current and DIST.exists():
        try:
            existing = _verify(current, DIST)
        except ValueError, OSError:
            # 手动编辑或损坏的旧目录也要保留，但不能据此跳过重新安装。
            pass
        else:
            if (
                existing["manifest"] == bundle.record["manifest"]
                and existing["source"] == bundle.record["source"]
            ):
                return existing
    slot = Path(tempfile.mkdtemp(prefix="install-", dir=CACHE))
    bundle.extract(slot / "dist", slot / "licenses")
    (slot / RECEIPT).write_text(
        json.dumps(bundle.record, ensure_ascii=False), encoding="utf-8"
    )
    record = _verify(slot, slot / "dist")
    _switch(slot, current)
    return record


def rollback() -> dict:
    state = _state()
    current = _slot(state.get("current"))
    # 正常安装时，生效版本的 dist 只在服务目录。它仍在缓存说明在切换或写记录前中断。
    if (current / "dist").exists():
        record = _verify(current, current / "dist")
        _switch(current, None, recovering=True)
        return record
    previous = _slot(state.get("previous"))
    record = _verify(previous, previous / "dist")
    _switch(previous, current)
    return record


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    verify = actions.add_parser(
        "verify", help="核对已安装页面或指定发行清单、锁记录及旁边的静态包"
    )
    verify.add_argument("input", type=Path, nargs="?")
    setup = actions.add_parser("install", help="按发行清单或锁记录离线安装工作台")
    setup.add_argument("input", type=Path)
    actions.add_parser("rollback", help="回退到上一个已核验且协议兼容的版本")
    lock = actions.add_parser(
        "pin", help="准备一次构建的输入，已有输出记录则复用原选择"
    )
    options = lock.add_mutually_exclusive_group(required=True)
    options.add_argument("--manifest", type=Path, help="本地清单，静态包放在同一目录")
    options.add_argument(
        "--locked", type=Path, help="只用原记录和对应包，缺失记录即失败"
    )
    options.add_argument(
        "--latest", action="store_true", help="选择最新兼容的公开工作台"
    )
    options.add_argument("--version", help="已发布工作台的版本号，不带 v")
    lock.add_argument(
        "--output", type=Path, required=True, help="输出锁记录文件，静态包缓存在其旁"
    )
    lock.add_argument(
        "--server-version", default=project_version(), help="Server 版本，不带 v"
    )
    lock.add_argument(
        "--allow-prerelease",
        action="store_true",
        help="允许预览版 Server 选择预发布工作台",
    )
    args = parser.parse_args()
    try:
        if args.action == "pin":
            record = pin(
                args.output,
                args.server_version,
                locked=args.locked,
                manifest=args.manifest,
                version=args.version,
                allow_prerelease=args.allow_prerelease,
            )
            print(f"构建记录 {args.output}")
        elif args.action == "install":
            record = install(load_bundle(args.input))
        elif args.action == "rollback":
            record = rollback()
        elif args.input:
            record = load_bundle(args.input).record
        else:
            record = verify_installed()
    except (OSError, ValueError, HTTPException, KeyError) as exc:
        parser.error(str(exc))
    print(f"Web {record['web']} · {record['source']} · SHA-256 {record['sha256']}")
    if args.action in {"rollback", "install"}:
        print("请重新启动 lau-web 后刷新页面")


if __name__ == "__main__":
    main()
