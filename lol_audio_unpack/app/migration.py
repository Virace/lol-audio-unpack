"""换目录逐文件迁移自动库。按内容对象搬运，任何一步失败都保留可恢复的进度。"""

import hashlib
import json
import os
import re
import shutil
from pathlib import Path
from uuid import uuid4

from ..messages import error, message
from . import paths, portraits, preferences
from .delivery import output
from .library import directory, encode, versions
from .publish import publish_exclusive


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
        raise error("migration_path_invalid")
    parent = directory(base)
    for part in rel.parts[:-1]:
        parent = directory(parent / part)
    file = parent / rel.name
    if file.is_symlink() or file.is_junction():
        raise error("migration_link", path=str(file))
    return file


def _files(root):
    # 用户可选库根或存储目录，只迁移程序管理的文件。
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
                        raise error("migration_index_open", name=name)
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


def _raise(exc):
    raise exc


def _plan(source, dest, settings, progress):
    versions(source)
    if source.resolve().is_relative_to(dest.resolve()) or dest.resolve().is_relative_to(
        source.resolve()
    ):
        raise error("migration_nested_folders")
    directory(dest, create=True)
    if any(dest.iterdir()):
        raise error("migration_destination_occupied")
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
                progress(
                    message=message("migration_checking"),
                    message_code="migration_checking",
                    total=0,
                    done=count,
                )
        if (
            source.stat().st_dev != dest.stat().st_dev
            and shutil.disk_usage(dest).free < size
        ):
            raise error("migration_space_required")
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
            raise error("migration_destination_mismatch", path=str(new))
        if old.exists():
            if old.stat().st_size != length or _digest(old) != digest:
                raise error("migration_source_changed", path=str(old))
            old.unlink()
        return
    before = old.stat()
    if before.st_size != length:
        raise error("migration_size_changed", path=str(old))
    if same_volume:
        if _digest(old) != digest:
            raise error("migration_original_invalid", path=str(old))
        moved = publish_exclusive(old, new)
        after = new.stat()
        if not os.path.samestat(before, after) or after.st_size != length:
            raise error("migration_identity_mismatch", path=str(new))
        if moved:
            return
    else:
        # 临时文件关闭后再读回校验，写坏的副本不占用正式文件名，重试可以直接继续。
        def verify():
            temp = Path(dst.name)
            if temp.stat().st_size != length or _digest(temp) != digest:
                raise error("migration_copy_invalid", path=str(old))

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
        raise error("migration_source_changed", path=str(old))
    old.unlink()


def move(config, next_settings, progress):
    with preferences.migration(config) as begin:
        job = config.get("moving")
        if not job:
            source = Path(
                paths.layout(config.get("root", ""), use_output=False)["library"]
            )
            target = paths.validate(next_settings["root"], check_output=False)
            paths.ensure_root(target)
            job = _plan(source, Path(target["library"]), next_settings, progress)
            begin(job)
        source, plan, folders = _resume(job, progress)
    _cleanup(source, plan, folders)


def _resume(job, progress):
    source, dest, plan = (Path(job[k]) for k in ("source", "destination", "plan"))
    # 重挂载后重新检查两个库目录，断点应仍位于目标库旁。
    for path in (source, dest):
        directory(paths.local_path(path))
    if (
        plan.parent != dest.parent
        or plan.is_symlink()
        or _digest(plan) != job["checksum"]
    ):
        raise error("migration_plan_changed")
    same = source.stat().st_dev == dest.stat().st_dev
    phase = "migration_moving" if same else "migration_copying"
    progress(message=message(phase), message_code=phase, total=job["total"], done=0)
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
    return source, plan, folders


def _cleanup(source, plan, folders):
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
