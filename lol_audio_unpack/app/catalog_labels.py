"""同一次交付和首次入库共用的客户端名称。离线时只读已经保存的范围。"""

from contextlib import ExitStack

from ..lookup.catalog import Catalog
from ..lookup.game_files import GamePath
from ..lookup.resources import Client


def _labels(catalog, options, localized):
    locales = catalog.name_locales if localized else {"source": catalog.locale}
    if not options.champion:
        number = options.map
        result = {
            "map_name": catalog.map_rows.get(number, {}).get("name"),
            "name_locales": locales,
        }
        if localized and number:
            result["map_localized"] = catalog.map_names(number)
            mode = catalog.modes.get(number, {}).get("gameModeName")
            if isinstance(mode, str) and mode and mode != result["map_name"]:
                result["map_mode"] = mode
        return result

    hero = catalog.find(options.champion)
    if not localized:
        result = {
            "hero": hero,
            "name_locales": locales,
            "skin_names": {str(n): s.name for n, s in catalog.skins(hero).items()},
        }
        if alias := hero.get("prime_alias"):
            result["prime"] = catalog.find(alias)
        return result
    data = catalog.localized_details(hero)
    result = {
        "hero": catalog.with_english(hero),
        "skin_names": {str(s["skin"]): s["name"] for s in data["skins"]},
        "skin_localized": {
            str(s["skin"]): s["localized"] for s in data["skins"] if s.get("localized")
        },
        "abilities": data["abilities"],
        "ability_names": data.get("ability_names", {}),
        "name_locales": locales,
    }
    if alias := hero.get("prime_alias"):
        # 经典模式合并目录时也要保留当时核实过的普通英雄名称。
        result["prime"] = catalog.with_english(catalog.find(alias))
    return result


def labels_for(
    options, locale, *, for_library=False, name_language="audio", catalog=None
):
    """保存同版原文和已核实译名。复用调用方提供的目录时由其核实文件身份。"""
    if not options.champion and options.map is None:
        return {}
    if isinstance(options.client, GamePath) and not options.client.tree.has_metadata:
        # GAME 没有本地化资料。直接沿用别名与皮肤序号，避免为命名重新打开 WAD。
        return {"name_locales": {"source": None}}
    localized = for_library or name_language in ("zh", "en")
    try:
        if catalog is not None:
            return _labels(catalog, options, localized)
        with ExitStack() as stack:
            client = Client(stack)
            catalog = Catalog(client, options.client.resolve(), locale)
            result = _labels(catalog, options, localized)
            client.check()
            return result
    except OSError, EOFError, KeyError, ValueError, RuntimeError:
        return {}
