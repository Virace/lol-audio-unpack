"""本地媒体库布局。内容全库共享，版本和每个目标的清单独立发布。"""

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

from ..lookup.catalog import is_special_alias
from ..messages import error
from .delivery import output


def encode(value):
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode()


def fingerprint(data):
    return hashlib.sha256(data).hexdigest()


def directory(path, *, create=False):
    if path.is_symlink() or path.is_junction():
        raise error("library_directory_link", path=str(path))
    if create:
        path.mkdir(exist_ok=True)
    return path


def store(path, data, check):
    """独占发布。另一任务先发布了同一对象时，也必须比较完整字节。"""
    if not path.exists():
        try:
            with output(path, check) as file:
                file.write(data)
            return True
        except FileExistsError:
            if not path.exists():
                raise
    if path.is_symlink() or not path.is_file() or path.read_bytes() != data:
        raise error("file_content_conflict", FileExistsError, path=str(path))
    return False


def read_json(path):
    if path.is_symlink() or not path.is_file():
        raise error("manifest_missing", path=str(path))
    return json.loads(path.read_bytes())


MARKER = b'{"format":"lol-audio-unpack","version":1}'


def versions(root, *, create=False):
    directory(root, create=create)
    marker = root / "library.json"
    if create and not marker.exists():
        if any(root.iterdir()):
            raise error("library_marker_missing", path=str(root))
        store(marker, MARKER, lambda: None)
    if marker.is_symlink() or not marker.is_file() or marker.read_bytes() != MARKER:
        raise error("library_not_recognized", path=str(root))
    return directory(root / "versions", create=create)


def target_dir(version, name, *, create=False):
    if not (
        name.isalnum() or is_special_alias(name) or re.fullmatch(r"map-[0-9]+", name)
    ):
        raise error("library_target_invalid", name=name)
    return directory(version / name, create=create)


@dataclass(frozen=True)
class Version:
    folder: Path
    builds: dict
    objects: Objects


def begin_version(root, builds, plan, snapshot, check):
    """构建、语言和选择共同确定可恢复的任务。短名冲突仍用完整计划裁决。"""
    check()
    folder = versions(root, create=not snapshot)
    key = fingerprint(encode(plan))[:16]
    if snapshot:
        if not any(
            read_json(directory(p) / "targets.json")["plan"] == plan
            for p in folder.glob(f"v*-{key}")
        ):
            raise error("snapshot_scope_mismatch")
        name = f"snap-{snapshot}"
    else:
        match = re.match(r"[0-9]+(?:\.[0-9]+)*", builds.get("code", ""))
        build = match[0][:32] if match else "local"
        locale = plan.get("locale") or "auto"
        if not re.fullmatch("[a-zA-Z0-9_]+", locale):
            raise error("library_locale_invalid", locale=locale)
        name = f"v{build}-{locale}-{fingerprint(encode(builds))[:12]}-{key}"
    version = directory(folder / name, create=True)
    store(version / "targets.json", encode({"versions": builds, "plan": plan}), check)
    return Version(version, builds, Objects(root / "objects", write=True))


def resolve_version(path, snapshot):
    """只在库根目录选择版本。多版本时必须明确选择，不推测哪个较新。"""
    path = path.absolute()
    if (path / "library.json").is_file():
        folder = versions(path)
        if snapshot:
            path = folder / f"snap-{snapshot}"
        else:
            choices = sorted(folder.glob("v*"))
            if not choices:
                raise error("library_version_missing_baseline", path=str(folder))
            if len(choices) != 1:
                raise error(
                    "library_version_required",
                    path=str(folder),
                    available=[p.name for p in choices],
                )
            path = choices[0]
    elif snapshot:
        raise error("snapshot_root_required")
    elif path.parent.name != "versions":
        raise error("library_path_invalid", path=str(path))
    else:
        versions(path.parent.parent)
    return directory(path), read_json(path / "targets.json")


def resolve_target(path, snapshot, name=None):
    """允许直接使用入库结果中的 collection 目录，也可从单目标库定位。"""
    path = path.absolute()
    if (
        path.parent.parent.name == "versions"
        and (path.parent / "targets.json").is_file()
    ):
        if name and name.casefold() != path.name.casefold():
            raise error("library_target_mismatch", name=name, path=str(path))
        name = path.name
        path = path.parent
    version, info = resolve_version(path, snapshot)
    names = info["plan"]["targets"]
    matches = [n for n in names if name is None or n.casefold() == name.casefold()]
    if name is not None and not matches:
        raise error("library_target_unavailable", name=name, available=sorted(names))
    if len(matches) != 1:
        raise error(
            "library_target_required", path=str(version), available=sorted(names)
        )
    return target_dir(version, matches[0]), info


class Objects:
    """只缓存本次操作用到的分目录，最多 256 个，不加载全库索引。"""

    def __init__(self, root, *, write=False, flat=False):
        self.root = directory(root, create=write)
        self.shards = {}
        self.write = write
        self.flat = flat

    def path(self, digest, *, lobby=False):
        if not re.fullmatch("[0-9a-f]{64}", digest):
            raise error("manifest_digest_invalid")
        parent = self.root
        if not self.flat:
            prefix = digest[:2]
            parent = self.shards.get(prefix)
            if parent is None:
                # 多个位置可能同时第一次核实同一分目录。只复用检查成功的路径。
                checked = directory(self.root / prefix, create=self.write)
                parent = self.shards.setdefault(prefix, checked)
        path = parent / (digest + (".ogg" if lobby else ".wem"))
        if not self.write and path.is_symlink():
            raise error("library_object_symlink", path=str(path))
        return path

    def read(self, item):
        path = self.path(item["sha256"], lobby=bool(item.get("lobby")))
        if self.write and path.is_symlink():
            raise error("library_object_symlink", path=str(path))
        data = path.read_bytes()
        if len(data) != item["bytes"] or fingerprint(data) != item["sha256"]:
            raise error("library_object_changed", path=str(path))
        return data
