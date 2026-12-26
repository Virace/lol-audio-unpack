"""按当前来源的资料声明读取皮肤原画和组队背景。"""

from contextlib import ExitStack
from dataclasses import dataclass
from functools import lru_cache
from threading import Lock

from ..app.paths import local_path
from ..app.portraits import (
    IMAGE_LIMIT,
    asset_stamps,
    image_reference,
    map_modes,
    read_image,
)
from ..lookup.catalog import Catalog
from ..lookup.game_files import GamePath
from ..lookup.ranges import Reads, Region
from ..lookup.resources import Client
from ..messages import error, known_error_code
from .manifest_sessions import manifest_root

_FIELDS = {
    "centered": "splashPath",
    "loading": "loadScreenPath",
    "tile": "tilePath",
}
_index_lock = Lock()


@dataclass(frozen=True)
class _Image:
    key: str
    signature: bytes
    locations: tuple[Region | str, ...]

    def read(self, stamps):
        with ExitStack() as stack:
            reads = Reads(stack, dict(stamps))
            image = None
            for location in self.locations:
                if isinstance(location, Region):
                    data = reads.read_region(location)
                else:
                    # 压缩条目交给格式库，重开时再次核实同一个包和大小上限。
                    path = reads.paths[location]
                    client = Client(stack)
                    client.add(path)
                    entry = client.unique(self.key)
                    if (
                        client.stamps[path] != reads.stamps[path]
                        or entry.record.size > IMAGE_LIMIT
                    ):
                        raise error("cover_unverified", FileNotFoundError)
                    data = entry.read()
                if not data.startswith(self.signature):
                    raise error("cover_unverified", FileNotFoundError)
                # 同一路径有时在两个资料包中各有一份。完整字节不同就不展示。
                if image is not None and data != image:
                    raise error("skin_artwork_ambiguous", FileNotFoundError)
                image = data
            return image


def _locate(catalog, path):
    """缺项才允许核对经典炫彩的同款。歧义、非法路径或越界均不可回退。"""
    if not (reference := image_reference(path, (".jpg", ".png"))):
        return None
    key, signature = reference
    locations = []
    try:
        for entry in catalog.archives.entries(key):
            # 清单内的身份不能转换成系统路径。读取时再匹配本次请求持有的文件。
            file = entry.origin["wad"]
            record = entry.record
            if not 0 < record.size <= IMAGE_LIMIT:
                return None
            if record.type != 0:
                locations.append(file)
                continue
            # 先让格式库检查未压缩条目的边界，只复用位置，不读未显示的图片。
            if record.size != record.compressed_size:
                return None
            with entry.open():
                locations.append(Region(file, record.offset, record.size, False))
    except ValueError, EOFError:
        return None
    return _Image(key, signature, tuple(locations))


def _linked_chromas(catalog, alias, skins):
    """仅在经典炫彩缺图时核实同款，缺少关联资料不影响其他图片。"""
    try:
        ordinary, rows = catalog.skin_details(catalog.find(alias))
    except FileNotFoundError, ValueError, KeyError:
        return {}
    paths = {
        chroma["id"] % 1000: chroma.get("chromaPath")
        for skin in rows
        for chroma in skin.get("chromas") or ()
    }
    return {
        number: paths.get(skin.linked_skin(ordinary)) for number, skin in skins.items()
    }


def _skin_locations(catalog, hero):
    skins, rows = catalog.skin_details(hero)
    images = {}
    linked = None
    for skin in rows:
        for kind, field in _FIELDS.items():
            try:
                images[skin["id"] % 1000, kind] = _locate(catalog, skin.get(field))
            except FileNotFoundError:
                continue
        for chroma in skin.get("chromas") or ():
            number = chroma["id"] % 1000
            try:
                image = _locate(catalog, chroma.get("chromaPath"))
            except FileNotFoundError:
                # 部分经典模式的旧 PNG 已移除，只用关联 ID 和内容 ID 都匹配的同款炫彩。
                if not hero.get("prime_alias"):
                    continue
                if linked is None:
                    linked = _linked_chromas(catalog, hero["prime_alias"], skins)
                try:
                    image = _locate(catalog, linked.get(number))
                except FileNotFoundError:
                    continue
            for kind in _FIELDS:
                images[number, kind] = image
    return images


def _index(root, alias, stamps):
    """只定位当前英雄的图片，不预读图片正文。"""
    with ExitStack() as stack:
        client = Client(stack)
        catalog = Catalog(client, root, None)
        if dict(stamps) != client.stamps:
            raise error("cover_source_changed", FileNotFoundError)
        hero = catalog.find(alias)
        # 选肤只接受名单中的内部别名，不能把编号或翻译后的显示名当作图片来源。
        if hero["alias"].casefold() != alias.casefold():
            raise error("cover_unverified", FileNotFoundError)
        images = _skin_locations(catalog, hero)
        client.check()
        return images


# 本机目录复用最近八位英雄的图片位置。清单按会话复用分片，全局缓存不持有读取器。
_local_index = lru_cache(maxsize=8)(_index)


def _skin_art(scope, root, alias, number):
    kind = scope["skin_art"]
    if (
        not isinstance(kind, str)
        or kind not in _FIELDS
        or not alias
        or not scope.get("skin_ids")
    ):
        raise error("cover_missing", FileNotFoundError)
    try:
        stamps = asset_stamps(root)
        if isinstance(root, GamePath):
            images = _index(root, alias, stamps)
        else:
            with _index_lock:
                images = _local_index(root, alias, stamps)
        image = images.get((number, kind))
        if image is None:
            raise error("skin_artwork_missing", FileNotFoundError)
        data = image.read(stamps)
        if stamps != asset_stamps(root):
            raise error("cover_source_changed", FileNotFoundError)
        return data
    except (KeyError, ValueError, EOFError, RuntimeError) as exc:
        if known_error_code(exc) == "unavailable":
            raise
        raise error("cover_unverified", FileNotFoundError) from exc


def _cover(root, alias, number, stamps):
    """只按默认资料包中核实的皮肤或地图读取封面。"""
    with ExitStack() as stack:
        client = Client(stack)
        catalog = Catalog(client, root, None)
        if dict(stamps) != client.stamps:
            raise error("cover_source_changed", FileNotFoundError)
        if alias is None:
            assets = map_modes(catalog).get(number, {}).get("assets")
            if isinstance(assets, dict):
                image = read_image(
                    catalog, assets.get("parties-background"), (".jpg", ".png")
                )
                if image:
                    client.check()
                    return image
            raise error("party_background_missing", FileNotFoundError)
        hero = catalog.find(alias)
        skin_id = hero["id"] * 1000 + number
        # 炫彩通常没有独立原画，不能据皮肤编号拼路径或借用其他款式。
        _, rows = catalog.skin_details(hero)
        skins = [s for s in rows if s["id"] == skin_id]
        if len(skins) != 1:
            raise error("skin_artwork_ambiguous", FileNotFoundError)
        for field in ("uncenteredSplashPath", "splashPath"):
            if image := read_image(catalog, skins[0].get(field), ".jpg"):
                client.check()
                return image
        raise error("skin_artwork_missing", FileNotFoundError)


_local_cover = lru_cache(maxsize=8)(_cover)


def cover(scope):
    """单款英雄用原画，编号地图用组队背景。公共资源和离线库不借图。"""
    alias = scope.get("champion")
    numbers = scope.get("skin_ids", [])
    source = manifest_root(scope)
    if (
        scope.get("offline")
        or "library" in scope
        or (source and not source.tree.has_metadata)
        or (
            not source
            and (not isinstance(scope.get("client"), str) or not scope["client"])
        )
        or not isinstance(numbers, list)
    ):
        raise error("cover_missing", FileNotFoundError)
    if scope.get("map") is not None:
        number = scope["map"]
        if alias is not None or numbers or type(number) is not int or number <= 0:
            raise error("map_background_missing", FileNotFoundError)
    elif not isinstance(alias, str) or not alias or len(numbers) > 1:
        raise error("champion_cover_missing", FileNotFoundError)
    else:
        number = numbers[0] if numbers else 0
        if type(number) is not int or not 0 <= number < 1000:
            raise error("cover_skin_invalid", FileNotFoundError)
    try:
        root = source or local_path(scope["client"])
        if "skin_art" in scope:
            return _skin_art(scope, root, alias, number)
        load = _cover if source else _local_cover
        return load(root, alias, number, asset_stamps(root))
    except (KeyError, ValueError) as exc:
        if known_error_code(exc) == "unavailable":
            raise
        raise error("cover_unverified", FileNotFoundError) from exc
