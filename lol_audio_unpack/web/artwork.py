"""按本机资料声明读取皮肤原画和组队背景。"""

from contextlib import ExitStack
from functools import lru_cache
from pathlib import Path

from ..app.portraits import asset_stamps, map_modes, read_image
from ..lookup.catalog import Catalog
from ..lookup.resources import Client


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
                image = read_image(
                    catalog, assets.get("parties-background"), (".jpg", ".png")
                )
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
            if image := read_image(catalog, skins[0].get(field), ".jpg"):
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
