"""按本机资料声明读取皮肤原画、地图默认模式图标和组队背景。"""

from contextlib import ExitStack
from functools import lru_cache
from pathlib import Path

from ..lookup.catalog import Catalog
from ..lookup.resources import Client, identity

_PREFIX = "lol-game-data/assets/"
_LIMIT = 4 * 1024 * 1024
_PNG = b"\x89PNG\r\n\x1a\n"


def asset_stamps(root):
    return tuple(
        (p, identity(p.stat()))
        for base in (root, root / "LeagueClient")
        for p in sorted(
            (base / "Plugins/rcp-be-lol-game-data").glob("default-assets*.wad")
        )
    )


def map_modes(catalog):
    """同一地图可供多种模式使用，只采用唯一标为默认的那一项。"""
    try:
        groups = catalog.read("map-assets/map-assets")
    except FileNotFoundError, ValueError:
        return {}
    if not isinstance(groups, dict):
        return {}
    modes = {}
    for key, rows in groups.items():
        if not key.isdecimal() or not isinstance(rows, list):
            continue
        defaults = [r for r in rows if isinstance(r, dict) and r.get("isDefault") is True]
        if len(defaults) == 1:
            modes[int(key)] = defaults[0]
    return modes


def _image(catalog, path, extensions):
    if not isinstance(path, str):
        return None
    path = path.removeprefix("/")
    if not path.startswith(_PREFIX) or not path.lower().endswith(extensions):
        return None
    key = "plugins/rcp-be-lol-game-data/global/default/" + path[len(_PREFIX) :]
    try:
        entry = catalog.archives.unique(key)
    except FileNotFoundError:
        return None
    if entry.record.size > _LIMIT:
        return None
    with entry.open() as stream:
        image = stream.read()
    signature = _PNG if path.lower().endswith(".png") else b"\xff\xd8\xff"
    return image if image.startswith(signature) else None


@lru_cache(maxsize=1)
def map_icons(root, stamps):
    """首次显示地图时读取两态 PNG，复用当前资料包的一份图标集。"""
    icons = {}
    with ExitStack() as stack:
        client = Client(stack)
        catalog = Catalog(client, root, None)
        if dict(stamps) != client.stamps:
            raise FileNotFoundError("读取图标时资料包已变化")
        for number, mode in map_modes(catalog).items():
            assets = mode.get("assets")
            if not number or not isinstance(assets, dict):
                continue
            for state in ("default", "active"):
                try:
                    image = _image(catalog, assets.get(f"game-select-icon-{state}"), ".png")
                except ValueError:
                    continue
                if image:
                    icons[number, state] = image
        client.check()
    return icons


@lru_cache(maxsize=8)
def _cover(root, alias, number, stamps):
    """以默认资料包身份换代，最多缓存 8 张封面，不保留文件句柄。"""
    with ExitStack() as stack:
        client = Client(stack)
        catalog = Catalog(client, root, None)
        if dict(stamps) != client.stamps:
            raise FileNotFoundError("读取封面时资料包已变化")
        if alias is None:
            assets = map_modes(catalog).get(number, {}).get("assets")
            if isinstance(assets, dict):
                image = _image(catalog, assets.get("parties-background"), (".jpg", ".png"))
                if image:
                    client.check()
                    return image
            raise FileNotFoundError("没有可用的组队背景")
        hero = catalog.find(alias)
        skin_id = hero["id"] * 1000 + number
        # 炫彩通常没有独立原画，不能据皮肤编号拼路径或借用其他款式。
        skins = [s for s in catalog.details(hero)["skins"] if s["id"] == skin_id]
        if len(skins) != 1:
            raise FileNotFoundError("没有唯一对应的皮肤原画")
        for field in ("uncenteredSplashPath", "splashPath"):
            if image := _image(catalog, skins[0].get(field), ".jpg"):
                client.check()
                return image
        raise FileNotFoundError("没有可用的皮肤原画")


def cover(scope):
    """单款英雄用原画，编号地图用组队背景。公共资源和离线库不借图。"""
    alias = scope.get("champion")
    numbers = scope.get("skin_ids", [])
    if scope.get("offline") or not scope.get("client") or not isinstance(numbers, list):
        raise FileNotFoundError("没有对应的封面")
    if scope.get("map") is not None:
        number = scope["map"]
        if alias is not None or numbers or type(number) is not int or number <= 0:
            raise FileNotFoundError("没有对应的地图背景")
    elif not isinstance(alias, str) or not alias or len(numbers) > 1:
        raise FileNotFoundError("没有对应的英雄封面")
    else:
        number = numbers[0] if numbers else 0
        if type(number) is not int or not 0 <= number < 1000:
            raise FileNotFoundError("皮肤序号无效")
    root = Path(scope["client"])
    try:
        return _cover(root, alias, number, asset_stamps(root))
    except (KeyError, ValueError) as exc:
        raise FileNotFoundError("本地资料无法唯一确定封面") from exc
