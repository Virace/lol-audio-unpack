"""仅按当前英雄资料中的声明读取封面，不依赖大厅界面素材。"""

from contextlib import ExitStack
from functools import lru_cache
from pathlib import Path

from ..lookup.catalog import Catalog
from ..lookup.resources import Client, identity

_PREFIX = "/lol-game-data/assets/"
_LIMIT = 4 * 1024 * 1024


@lru_cache(maxsize=8)
def _cover(root, alias, number, stamps):
    """以默认资料包身份换代，最多缓存 8 张 JPEG，不保留文件句柄。"""
    with ExitStack() as stack:
        client = Client(stack)
        catalog = Catalog(client, root, None)
        if dict(stamps) != client.stamps:
            raise FileNotFoundError("读取封面时资料包已变化")
        hero = catalog.find(alias)
        skin_id = hero["id"] * 1000 + number
        # 炫彩通常没有独立原画，不能据皮肤编号拼路径或借用其他款式。
        skins = [s for s in catalog.details(hero)["skins"] if s["id"] == skin_id]
        if len(skins) != 1:
            raise FileNotFoundError("没有唯一对应的皮肤原画")
        for field in ("uncenteredSplashPath", "splashPath"):
            path = skins[0].get(field)
            if not path or not path.startswith(_PREFIX) or not path.lower().endswith(".jpg"):
                continue
            key = "plugins/rcp-be-lol-game-data/global/default/" + path[len(_PREFIX) :]
            try:
                entry = catalog.archives.unique(key)
            except FileNotFoundError:
                continue
            if entry.record.size > _LIMIT:
                continue
            with entry.open() as stream:
                image = stream.read()
            client.check()
            if image.startswith(b"\xff\xd8\xff"):
                return image
        raise FileNotFoundError("没有可用的皮肤原画")


def cover(scope):
    """只有已确定的单个款式才显示原画，未指定皮肤时取原皮。"""
    alias = scope.get("champion")
    numbers = scope.get("skin_ids", [])
    if (
        scope.get("offline")
        or not scope.get("client")
        or not isinstance(alias, str)
        or not alias
        or not isinstance(numbers, list)
        or len(numbers) > 1
    ):
        raise FileNotFoundError("没有对应的英雄封面")
    number = numbers[0] if numbers else 0
    if type(number) is not int or not 0 <= number < 1000:
        raise FileNotFoundError("皮肤序号无效")
    root = Path(scope["client"])
    stamps = tuple(
        (p, identity(p.stat()))
        for base in (root, root / "LeagueClient")
        for p in sorted(
            (base / "Plugins/rcp-be-lol-game-data").glob("default-assets*.wad")
        )
    )
    try:
        return _cover(root, alias, number, stamps)
    except (KeyError, ValueError) as exc:
        raise FileNotFoundError("本地资料无法唯一确定封面") from exc
