"""按本机资料声明读取皮肤原画和组队背景。"""

from contextlib import ExitStack
from functools import lru_cache
from pathlib import Path

from ..app.portraits import asset_stamps, map_modes, read_image
from ..lookup.catalog import Catalog
from ..lookup.resources import Client
from ..messages import error


@lru_cache(maxsize=8)
def _cover(root, alias, number, stamps):
    """以默认资料包身份换代，最多缓存 8 张封面，不保留文件句柄。"""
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
        skins = [s for s in catalog.details(hero)["skins"] if s["id"] == skin_id]
        if len(skins) != 1:
            raise error("skin_artwork_ambiguous", FileNotFoundError)
        for field in ("uncenteredSplashPath", "splashPath"):
            if image := read_image(catalog, skins[0].get(field), ".jpg"):
                client.check()
                return image
        raise error("skin_artwork_missing", FileNotFoundError)


def cover(scope):
    """单款英雄用原画，编号地图用组队背景。公共资源和离线库不借图。"""
    alias = scope.get("champion")
    numbers = scope.get("skin_ids", [])
    if scope.get("offline") or not scope.get("client") or not isinstance(numbers, list):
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
    root = Path(scope["client"])
    try:
        return _cover(root, alias, number, asset_stamps(root))
    except (KeyError, ValueError) as exc:
        raise error("cover_unverified", FileNotFoundError) from exc
