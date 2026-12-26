"""英雄与地图小图按资料包批读。游戏界面和自动入库共用同一份 PNG。"""

import sqlite3
from contextlib import ExitStack, closing
from functools import lru_cache
from threading import Lock

from ..lookup.catalog import Catalog
from ..lookup.game_files import GamePath
from ..lookup.name_tables import map_modes
from ..lookup.resources import Client, identity
from ..messages import error
from . import diagnostics
from .library import encode, fingerprint, versions
from .portable import connect

_PREFIX = "lol-game-data/assets/"
IMAGE_LIMIT = 4 * 1024 * 1024
_PNG = b"\x89PNG\r\n\x1a\n"
_INDEX = "portraits.sqlite3"
_cache_lock = Lock()


def asset_stamps(root):
    return tuple(
        (p, p.stamp() if isinstance(p, GamePath) else identity(p.stat()))
        for base in (root, root / "LeagueClient")
        for p in sorted(
            (base / "Plugins/rcp-be-lol-game-data").glob("default-assets*.wad")
        )
    )


def image_reference(path, extensions):
    """只识别资料声明的本地游戏图片，返回 WAD 内部键和对应的文件签名。"""
    if not isinstance(path, str):
        return None
    path = path.removeprefix("/")
    if not path.startswith(_PREFIX) or not path.lower().endswith(extensions):
        return None
    key = "plugins/rcp-be-lol-game-data/global/default/" + path[len(_PREFIX) :]
    signature = _PNG if path.lower().endswith(".png") else b"\xff\xd8\xff"
    return key, signature


def read_image(catalog, path, extensions):
    if not (reference := image_reference(path, extensions)):
        return None
    key, signature = reference
    try:
        entry = catalog.archives.unique(key)
    except FileNotFoundError:
        return None
    if entry.record.size > IMAGE_LIMIT:
        return None
    image = entry.read()
    return image if image.startswith(signature) else None


@lru_cache(maxsize=1)
def map_icons(root, stamps):
    """一次读取两态 PNG，复用当前资料包的一份图标集。"""
    icons = {}
    with ExitStack() as stack:
        client = Client(stack)
        catalog = Catalog(client, root, None)
        if dict(stamps) != client.stamps:
            raise error("icon_assets_changed", FileNotFoundError)
        for number, mode in map_modes(catalog).items():
            assets = mode.get("assets")
            if not number or not isinstance(assets, dict):
                continue
            for state in ("default", "active"):
                try:
                    image = read_image(
                        catalog, assets.get(f"game-select-icon-{state}"), ".png"
                    )
                except ValueError:
                    continue
                if image:
                    icons[number, state] = image
        client.check()
    return icons


_portrait_lock = Lock()


@lru_cache(maxsize=1)
def _portraits(root, stamps):
    """头像按资料包批读。仅留一份 PNG 集合，切换来源或资料包变化即换代。"""
    images = {}
    with ExitStack() as stack:
        client = Client(stack)
        catalog = Catalog(client, root, None)
        if dict(stamps) != client.stamps:
            raise error("portrait_assets_changed", FileNotFoundError)
        for hero in catalog.search(""):
            path = f"{_PREFIX}v1/champion-icons/{hero['id']}.png"
            if image := read_image(catalog, path, ".png"):
                images[hero["alias"].casefold()] = image
        client.check()
    return images


def live(client, alias, number, state):
    if isinstance(client, GamePath):
        # CDN 头像由可见行触发。不能为一张图批读全部英雄或写入本机目录的图标缓存。
        with ExitStack() as stack:
            catalog = Catalog(Client(stack), client, None)
            if number is not None:
                mode = catalog.modes.get(number, {})
                path = (mode.get("assets") or {}).get(f"game-select-icon-{state}")
            else:
                hero = catalog.find(alias)
                if hero["alias"].casefold() != alias:
                    return None
                path = catalog.by_id[hero["id"]].get("squarePortraitPath")
            return read_image(catalog, path, ".png")
    with _portrait_lock:
        stamps = asset_stamps(client)
        if not stamps:
            return None
        if number is not None:
            return map_icons(client, stamps).get((number, state))
        return _portraits(client, stamps).get(alias)


def _connect(path, mode):
    if path.is_symlink() or path.is_junction():
        raise error("icon_cache_link")
    return connect(f"{path.as_uri()}?mode={mode}", uri=True)


def _stamp(db):
    row = db.execute("SELECT data FROM lau_portraits WHERE name=''").fetchone()
    return row and row[0]


@lru_cache(maxsize=1)
def _cached_stamp(path, file_id):
    # 批量处理各对象时复用已核对的标记。换库、重建或更新文件后重新查库。
    with closing(_connect(path, "ro")) as db:
        return _stamp(db)


def migration_file(root):
    """仅迁移已写入本工具标记的缓存，不动用户同名文件。"""
    path = root / _INDEX
    if path.is_file() and not path.is_symlink():
        try:
            with closing(_connect(path, "ro")) as db:
                if _stamp(db):
                    return path
        except sqlite3.Error:
            return None


def saved(root, alias, number, state):
    """只用当前媒体库的图标，旧库和缺图情况留给界面的文字占位。"""
    key = f"map:{number}:{state}" if number is not None else alias
    try:
        path = root / _INDEX
        if not path.is_file():
            return None
        versions(root)
        with closing(_connect(path, "ro")) as db:
            row = db.execute(
                "SELECT data FROM lau_portraits WHERE name=? AND length(data)<=?",
                (key, IMAGE_LIMIT),
            ).fetchone()
            if row and isinstance(row[0], bytes) and row[0].startswith(_PNG):
                return row[0]
    except OSError, ValueError, sqlite3.Error:
        return None


def _icons(client, stamps):
    # 两次批读之间让出锁，优先响应已经有头像的列表请求。
    with _portrait_lock:
        icons = dict(_portraits(client, stamps))
    with _portrait_lock:
        icons.update(
            (f"map:{number}:{state}", data)
            for (number, state), data in map_icons(client, stamps).items()
        )
    return icons


def _sync(root, client, stamps):
    # 版本共用一套展示图。空键记录最近补齐的资料包，缺失条目不覆盖原图。
    path = root / _INDEX
    stamp = fingerprint(encode([(p.name, s) for p, s in stamps]))
    if path.exists() and _cached_stamp(path, identity(path.stat())) == stamp:
        return
    versions(root)
    icons = _icons(client, stamps)
    if not icons or stamps != asset_stamps(client):
        return
    with closing(_connect(path, "rwc")) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE IF NOT EXISTS lau_portraits(name TEXT PRIMARY KEY,data BLOB)"
        )
        db.executemany(
            "INSERT INTO lau_portraits VALUES(?,?) ON CONFLICT(name) "
            "DO UPDATE SET data=excluded.data WHERE data!=excluded.data",
            [*icons.items(), ("", stamp)],
        )


def cache(root, client):
    """已有库在打开客户端时后台补齐，新库在首次保存原件时补齐。"""
    try:
        stamps = asset_stamps(client)
        if not stamps:
            return
        if not (root / "library.json").is_file():
            # 尚未入库时仅在内存中准备当前游戏列表会用到的图，不创建任何库文件。
            _icons(client, stamps)
            return
        with _cache_lock:
            _sync(root, client, stamps)
    except Exception as exc:  # noqa: BLE001  可重建的图标不能阻止音频入库。
        diagnostics.background("portrait-cache", diagnostics.request_id(), exc)
