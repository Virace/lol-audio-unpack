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


def _names(catalog, builds, tokens):
    heroes = {row["alias"].casefold(): row for row in catalog.heroes} if catalog else {}
    skins, lines = {}, None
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
                    display = hero_entry(heroes[key], builds)
                    yield (
                        token,
                        {
                            "kind": "champion",
                            "name": display["name"],
                            "title": display["title"],
                        },
                    )
            continue
        display = hero_entry(hero, builds)
        info = {"kind": "champion", "name": display["name"], "title": display["title"]}
        if number is not None:
            # 只读原名点到的英雄详情。缺失或历史编号保留原名，不套用当前原皮。
            if alias not in skins:
                try:
                    skins[alias] = {s["id"]: s for s in catalog.details(hero)["skins"]}
                except ValueError, KeyError, OSError, EOFError:
                    skins[alias] = {}
            skin = skins[alias].get(hero["id"] * 1000 + int(number))
            if not skin:
                continue
            if lines is None:
                try:
                    lines = {s["id"]: s["name"] for s in catalog.read("skinlines")}
                except ValueError, KeyError, OSError, EOFError:
                    lines = {}
            info.update(
                kind="specific_skin",
                name=skin["name"],
                hero=display["name"],
                number=int(number),
                series=[
                    lines[l["id"]]
                    for l in skin.get("skinLines") or ()
                    if l.get("id") in lines
                ],
            )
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
