"""将事件名中的对象线索关联到当前客户端名单，不据此推断实际触发条件。"""

from lol_audio_event_semantics import group_id, resolve_targets

from ..lookup.catalog import Catalog
from ..lookup.labels import classify
from .sources import hero_entry


def _champion(catalog, hero, builds):
    display = hero_entry(hero, builds, catalog.locale)
    return {
        "kind": "champion",
        "name": display["name"],
        "title": display["title"],
        "localized": catalog.hero_names(hero),
    }


def _skin_names(catalog, hero):
    # 互动名称仅接受事件原名点到的完整主款编号，不借用原皮或炫彩。
    if "id" not in hero:
        return {}
    try:
        skins, rows = catalog.skin_details(hero)
        by_id = {row["id"]: row for row in rows}
        primary = {n: skin for n, skin in skins.items() if skin.id in by_id}
        return {
            str(s["skin"]): (s["skin"], by_id[s["id"]], s["localized"])
            for s in catalog.localized_skins(hero, primary)
        }
    except ValueError, KeyError, OSError, EOFError:
        return {}


def _skin_label(table, lines, name, hero):
    return {
        "name": name,
        "hero": hero["name"],
        "title": hero.get("title", ""),
        "series": [
            record["name"]
            for line in lines
            if (record := table.lines.get(line["id"])) and record.get("name")
        ],
    }


def _specific_skin(catalog, info, number, skin, names):
    lines = skin.get("skinLines") or ()
    return {
        "kind": "specific_skin",
        "number": number,
        **_skin_label(catalog, lines, skin["name"], info),
        "localized": {
            lang: _skin_label(
                catalog.name_tables[lang], lines, text["name"], info["localized"][lang]
            )
            for lang, text in names.items()
            if lang in info["localized"]
        },
    }


def _names(catalog, builds, tokens):
    """每个完整标记只拆一次。候选中的英雄名沿用本版名单的拼写。"""
    heroes = {row["alias"]: row for row in catalog.heroes} if catalog else {}
    skins = {}
    tokens = list(tokens)
    candidates = resolve_targets(tokens, list(heroes))
    for token, subjects in zip(tokens, candidates, strict=True):
        for subject in subjects:
            kind = subject["kind"]
            if kind in {"skin_line", "region", "monster"}:
                yield token, {"kind": kind, "name": subject["key"]}
                continue
            alias = subject["alias"]
            hero = heroes[alias]
            if kind == "champion":
                yield token, _champion(catalog, hero, builds)
                continue
            if alias not in skins:
                skins[alias] = _skin_names(catalog, hero)
            # 原名中的编号长度不受限。只比较数字串，展示时用名单里核实过的序号。
            number = subject["skin"].lstrip("0") or "0"
            if match := skins[alias].get(number):
                info = _champion(catalog, hero, builds)
                yield token, _specific_skin(catalog, info, *match)


def annotate(events, champion, args, client, catalog, builds):
    pending = {}
    for event in events:
        hint = classify(event["name"], event["category"], champion)
        event["tag"] = hint.tag
        event["group"] = hint.group
        if hint.slot:
            event["slot"] = hint.slot
        if hint.detail:
            event["detail"] = hint.detail
        if hint.target:
            pending.setdefault(hint.target, []).append(event)
    if not pending:
        return
    if catalog is None:
        try:
            catalog = Catalog.for_source(client, args.client.resolve(), args.locale)
        except ValueError, KeyError, OSError, EOFError:
            # 精简客户端可能没有名单。动作、原名和音频仍可使用。
            catalog = None
    for token, subject in _names(catalog, builds, pending):
        for event in pending[token]:
            if event["tag"] == "other":
                if subject["kind"] != "champion":
                    continue
                event["tag"] = "dialogue"
                event["group"] = group_id("dialogue", True)
            event.setdefault("subjects", []).append(subject)
