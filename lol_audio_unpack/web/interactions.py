"""将事件名中的对象线索关联到当前客户端名单，不据此推断实际触发条件。"""

import re

from ..lookup.catalog import Catalog
from ..lookup.labels import classify, group_id
from .sources import hero_entry

# 仅解释完整标记，尤其不能把英雄名中的一部分当作系列或阵营。
_GROUPS = {
    "skin_line": (
        "AnimaSquad",
        "Primordian",
        "StarGuardian",
        "Project",
        "KDA",
        "TrueDamage",
        "Heartsteel",
        "HighNoon",
        "Coven",
        "DarkStar",
        "SpiritBlossom",
    ),
    "region": (
        "Void",
        "Targon",
        "Noxus",
        "Demacia",
        "Ionia",
        "Shurima",
        "ShadowIsles",
        "Bilgewater",
        "Zaun",
        "Piltover",
        "Freljord",
        "Ixtal",
        "Yordle",
        "Darkin",
        "Ascended",
        "Vastaya",
    ),
    "monster": (
        "Baron",
        "Dragon",
        "ElderDragon",
        "RiftHerald",
        "Turret",
        "Gromp",
        "RiftScuttler",
    ),
}
_TOKENS = {
    token.casefold(): (kind, "subject_" + token.casefold())
    for kind, group in _GROUPS.items()
    for token in group
}
_TOKENS["herald"] = _TOKENS["riftherald"]
_ALIASES = {"mundo": "drmundo", "wukong": "monkeyking"}


def _related_heroes(token, heroes):
    """仅在已知对象段中拆分完整姓名。遇到多种拆法就放弃，不推断各自角色。"""
    if not heroes or not token.isascii() or not token.isalpha():
        return ()
    # ThreshWithSennaNear 的 With、Near 只用来定界。
    pair = re.fullmatch(r"([A-Za-z]+)With([A-Za-z]+)(?:Near|Far)", token)
    if pair:
        return tuple(k for k in (pair[1].casefold(), pair[2].casefold()) if k in heroes)

    # 只延伸已确认的前缀，每个位置最多保留两种拆法，足以判定歧义。
    text = token.casefold()
    paths = {0: [()]}
    for start in range(len(text)):
        if start not in paths:
            continue
        for key in heroes:
            if not text.startswith(key, start):
                continue
            end = start + len(key)
            stops = [end]
            if text.startswith("or", end) and end + 2 < len(text):
                stops.append(end + 2)
            for stop in stops:
                choices = paths.setdefault(stop, [])
                choices.extend((*p, key) for p in paths[start][: 2 - len(choices)])
    matches = paths.get(len(text), [])
    return matches[0] if len(matches) == 1 else ()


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
    try:
        skins, rows = catalog.skin_details(hero)
        primary = {n: skin for n, skin in skins.items() if skin.depth < 2}
        names = {
            s["id"]: s["localized"] for s in catalog.localized_skins(hero, primary)
        }
        return {s["id"]: (s, names[s["id"]]) for s in rows}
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


def _names(catalog, builds, tokens):
    heroes = {row["alias"].casefold(): row for row in catalog.heroes} if catalog else {}
    skins = {}
    for token in tokens:
        key = token.casefold()
        if key in _TOKENS:
            group, subject = _TOKENS[key]
            yield token, {"kind": group, "name": subject}
            continue
        match = re.fullmatch(r"([a-z0-9]+?)(?:skin([0-9]+))?", key)
        if not match:
            continue
        alias, number = match.groups()
        hero = heroes.get(_ALIASES.get(alias, alias))
        if not hero:
            if number is None:
                for key in dict.fromkeys(_related_heroes(token, heroes)):
                    yield token, _champion(catalog, heroes[key], builds)
            continue
        info = _champion(catalog, hero, builds)
        if number is not None:
            if alias not in skins:
                skins[alias] = _skin_names(catalog, hero)
            if not (match := skins[alias].get(hero["id"] * 1000 + int(number))):
                continue
            skin, names = match
            lines = skin.get("skinLines") or ()
            info = {
                "kind": "specific_skin",
                "number": int(number),
                **_skin_label(catalog, lines, skin["name"], info),
                "localized": {
                    lang: _skin_label(
                        catalog.name_tables[lang],
                        lines,
                        text["name"],
                        info["localized"][lang],
                    )
                    for lang, text in names.items()
                    if lang in info["localized"]
                },
            }
        yield token, info


def annotate(events, champion, args, client, catalog, builds):
    pending = {}
    for event in events:
        hint = classify(event["name"], event["category"], champion)
        event["tag"] = hint.tag
        if hint.tag in ("Q", "W", "E", "R", "P"):
            event["slot"] = hint.tag
        if hint.detail:
            event["detail"] = hint.detail
        if hint.target:
            pending.setdefault(hint.target, []).append(event)
    if pending and catalog is None:
        try:
            catalog = Catalog(client, args.client.resolve(), args.locale)
        except ValueError, KeyError, OSError, EOFError:
            # 精简客户端可能没有名单。动作、原名和音频仍可使用。
            catalog = None
    if pending:
        for token, subject in _names(catalog, builds, pending):
            for event in pending[token]:
                if event["tag"] == "other":
                    if subject["kind"] != "champion":
                        continue
                    event["tag"] = "dialogue"
                event.setdefault("subjects", []).append(subject)
    for event in events:
        event["group"] = group_id(event["tag"], champion)
