"""换目录逐文件迁移自动库。按内容对象搬运，任何一步失败都保留可恢复的进度。"""

import hashlib
import json
import os
import re
import shutil
from pathlib import Path
from uuid import uuid4

from . import paths, portraits
from .delivery import output
from .library import directory, encode, versions


def has_content(root):
    library = Path(root)
    if not (library / "library.json").is_file():
        return False
    versions(library)
    return any(
        p.is_dir()
        for folder in ("objects", "versions")
        for p in (library / folder).glob("*")
    )


def _digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _owned(base, rel):
    if rel.is_absolute() or rel.drive or ".." in rel.parts:
        raise ValueError("迁移记录中的相对路径无效")
    parent = directory(base)
    for part in rel.parts[:-1]:
        parent = directory(parent / part)
    file = parent / rel.name
    if file.is_symlink() or file.is_junction():
        raise ValueError(f"库中不应含有链接 {file}")
    return file


def _files(root):
    # 旧版可直接以库根作为输出目录，只处理程序自己的原件和版本清单。
    for area in ("objects", "versions"):
        folder = directory(root / area)
        if not folder.exists():
            continue
        for parent, dirs, files in folder.walk(on_error=_raise):
            for child in dirs:
                directory(parent / child)
            for name in sorted(files):
                rel = (parent / name).relative_to(root)
                if area == "objects":
                    if (
                        len(rel.parts) != 3
                        or not re.fullmatch(r"[0-9a-f]{64}\.(wem|ogg)", name)
                        or name[:2] != parent.name
                    ):
                        continue
                else:
                    version = rel.parts[1]
                    if name.endswith(("-journal", "-wal", "-shm")):
                        raise ValueError(
                            f"还有未关闭的索引，请关闭其他任务后重试 {name}"
                        )
                    if version.startswith("auto-"):
                        if len(rel.parts) != 3 or name not in {
                            "automatic.json",
                            "media.sqlite3",
                        }:
                            continue
                    elif version.startswith(("v", "snap-")):
                        if not (
                            (len(rel.parts) == 3 and name == "targets.json")
                            or (
                                len(rel.parts) == 4
                                and name in {"selection.json", "collection.json"}
                            )
                        ):
                            continue
                    else:
                        continue
                yield rel
    if icons := portraits.migration_file(root):
        yield icons.relative_to(root)
    yield Path("library.json")


def _raise(error):
    raise error


def _plan(source, dest, settings, progress):
    versions(source)
    if source.resolve().is_relative_to(dest.resolve()) or dest.resolve().is_relative_to(
        source.resolve()
    ):
        raise ValueError("新旧媒体库不能互相包含，请另选输出目录")
    directory(dest, create=True)
    if any(dest.iterdir()):
        raise ValueError("目标已有其他媒体库，请另选目录，原目录未更改")
    plan = dest.parent / f".lau-move-{uuid4().hex}.jsonl"
    count = size = 0
    with output(plan, lambda: None) as stream:
        for rel in _files(source):
            file = _owned(source, rel)
            length = file.stat().st_size
            digest = rel.stem if rel.parts[0] == "objects" else _digest(file)
            stream.write(encode([rel.as_posix(), length, digest]) + b"\n")
            count += 1
            size += length
            if count % 250 == 0:
                progress(message="正在检查文件", total=0, done=count)
        if (
            source.stat().st_dev != dest.stat().st_dev
            and shutil.disk_usage(dest).free < size
        ):
            raise ValueError("目标磁盘空间不足，原目录未更改，请换一个输出目录")
        stream.flush()
        os.fsync(stream.fileno())
    return {
        "source": str(source),
        "destination": str(dest),
        "plan": str(plan),
        "checksum": _digest(plan),
        "total": count,
        "size": size,
        "next": settings,
    }


def _transfer(old, new, length, digest, same_volume):
    # 续传时可能已经发布了新文件，须验证后才能删除原件。
    if new.exists():
        if not new.is_file() or new.stat().st_size != length or _digest(new) != digest:
            raise ValueError(f"目标内容不符，已停止迁移 {new}")
        if old.exists():
            if old.stat().st_size != length or _digest(old) != digest:
                raise ValueError(f"原文件有变化，迁移已停止 {old}")
            old.unlink()
        return
    before = old.stat()
    if before.st_size != length:
        raise ValueError(f"迁移期间文件大小发生变化 {old}")
    if same_volume:
        if _digest(old) != digest:
            raise ValueError(f"原件校验失败 {old}")
        if os.name == "nt":
            old.rename(new)
        else:
            new.hardlink_to(old)
        after = new.stat()
        if not os.path.samestat(before, after) or after.st_size != length:
            raise ValueError(f"移动后的文件身份不符 {new}")
        if os.name == "nt":
            return
    else:
        # 临时文件关闭后再读回校验，写坏的副本不占用正式文件名，重试可以直接继续。
        def verify():
            temp = Path(dst.name)
            if temp.stat().st_size != length or _digest(temp) != digest:
                raise ValueError(f"写入校验失败，已保留原文件 {old}")

        with old.open("rb") as src, output(new, verify) as dst:
            shutil.copyfileobj(src, dst, 1024 * 1024)
            dst.flush()
            os.fsync(dst.fileno())
    after = old.stat()
    if (
        not os.path.samestat(before, after)
        or after.st_size != length
        or after.st_mtime_ns != before.st_mtime_ns
    ):
        raise ValueError(f"原文件有变化，迁移已停止 {old}")
    old.unlink()


def move(config, next_settings, progress):
    job = config.get("moving")
    if not job:
        source = Path(paths.layout(config.get("root", ""))["library"])
        target = paths.validate(next_settings["root"])
        paths.ensure_root(target)
        job = _plan(source, Path(target["library"]), next_settings, progress)
        paths.save({**config, "moving": job})
    source, dest, plan = (Path(job[k]) for k in ("source", "destination", "plan"))
    if plan.is_symlink() or _digest(plan) != job["checksum"]:
        raise ValueError("迁移清单已变化，已停止移动")
    same = source.stat().st_dev == dest.stat().st_dev
    progress(
        message="正在移动" if same else "正在迁移并校验", total=job["total"], done=0
    )
    folders = set()
    with plan.open("rb") as stream:
        for index, line in enumerate(stream, 1):
            name, length, digest = json.loads(line)
            rel = Path(name)
            old, new = _owned(source, rel), _owned(dest, rel)
            new.parent.mkdir(parents=True, exist_ok=True)
            _transfer(old, new, length, digest, same)
            folders.update(parent for parent in rel.parents if parent.parts)
            progress(done=index)
    versions(dest, create=True)
    paths.save(job["next"])
    # 只移除本次生成的断点文件和已空的库子目录，保留导出文件与用户放入的其他内容。
    try:
        plan.unlink()
        for rel in sorted(folders, key=lambda p: -len(p.parts)):
            folder = source / rel
            if (
                folder.is_dir()
                and not folder.is_symlink()
                and not folder.is_junction()
                and not any(folder.iterdir())
            ):
                folder.rmdir()
    except OSError:
        pass
