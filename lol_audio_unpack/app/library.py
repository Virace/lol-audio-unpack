"""本地媒体库布局。内容全库共享，版本和每个目标的清单独立发布。"""

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

from ..lookup.catalog import is_special_alias
from .delivery import output


def encode(value):
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode()


def fingerprint(data):
    return hashlib.sha256(data).hexdigest()


def directory(path, *, create=False):
    if path.is_symlink() or path.is_junction():
        raise ValueError(f"媒体库目录不能是链接 {path}")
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
        raise FileExistsError(f"已有内容与本次不符，拒绝覆盖 {path}")
    return False


def read_json(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"缺少普通清单文件 {path}")
    return json.loads(path.read_bytes())


MARKER = b'{"format":"lol-audio-unpack","version":1}'


def versions(root, *, create=False):
    directory(root, create=create)
    marker = root / "library.json"
    if create and not marker.exists():
        if any(root.iterdir()):
            raise ValueError(f"非空目录缺少本地媒体库标记，请另选目录 {root}")
        store(marker, MARKER, lambda: None)
    if marker.is_symlink() or not marker.is_file() or marker.read_bytes() != MARKER:
        raise ValueError(f"无法识别本地媒体库 {root}")
    return directory(root / "versions", create=create)


def target_dir(version, name, *, create=False):
    if not (
        name.isalnum() or is_special_alias(name) or re.fullmatch(r"map-[0-9]+", name)
    ):
        raise ValueError(f"无效的媒体库目标 {name}")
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
            raise ValueError("新增快照须与首次入库范围一致")
        name = f"snap-{snapshot}"
    else:
        match = re.match(r"[0-9]+(?:\.[0-9]+)*", builds.get("code", ""))
        build = match[0][:32] if match else "local"
        locale = plan.get("locale") or "auto"
        if not re.fullmatch("[a-zA-Z0-9_]+", locale):
            raise ValueError(f"无效的媒体库语言 {locale}")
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
            if len(choices) != 1:
                raise ValueError(
                    f"请指定版本目录 {folder}，可选 {[p.name for p in choices]}"
                )
            path = choices[0]
    elif snapshot:
        raise ValueError("指定 --snapshot 时请提供媒体库根目录")
    elif path.parent.name != "versions":
        raise ValueError(f"请指定媒体库根目录或版本目录 {path}")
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
            raise ValueError(f"指定的对象 {name} 与媒体库目录不符 {path}")
        name = path.name
        path = path.parent
    version, info = resolve_version(path, snapshot)
    names = info["plan"]["targets"]
    matches = [n for n in names if name is None or n.casefold() == name.casefold()]
    if len(matches) != 1:
        raise ValueError(f"请指定目标目录 {version}，可选 {sorted(names)}")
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
            raise ValueError("媒体库清单中的 SHA-256 无效")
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
            raise ValueError(f"媒体库引用了符号链接 {path}")
        return path

    def read(self, item):
        path = self.path(item["sha256"], lobby=bool(item.get("lobby")))
        if self.write and path.is_symlink():
            raise ValueError(f"媒体库引用了符号链接 {path}")
        data = path.read_bytes()
        if len(data) != item["bytes"] or fingerprint(data) != item["sha256"]:
            raise ValueError(f"媒体库文件内容已变化 {path}")
        return data
