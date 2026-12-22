"""从已入库的目标快照恢复检索词和展示名称，不读取游戏目录。"""

from collections import defaultdict

from .sources import hero_entry, map_entry


def target_entry(scope, builds):
    if scope["map"] is not None:
        return map_entry(
            scope["map"],
            scope.get("map_name"),
            scope.get("map_mode"),
            scope.get("map_localized"),
        )
    if hero := scope.get("hero"):
        return hero_entry(hero, builds, scope.get("name_locales", {}).get("source"))
    return {"id": scope["champion"], "name": scope["champion"], "group": "champion"}


def skin_name(scope, number, language=None):
    if number == 0:
        return "原皮肤"
    key = str(number)
    if language:
        names = scope.get("skin_localized", {}).get(key, {})
        if text := names.get(language):
            return text["name"]
    return scope.get("skin_names", {}).get(key) or f"皮肤 {number}"


def _skins(scope, item, language=None):
    if item.get("lobby"):
        return ["大厅"]
    return [skin_name(scope, n, language) for n in item.get("skins", ())]


def _owner(name, skins):
    skin = "、".join(skins) if len(skins) < 3 else f"{skins[0]}等 {len(skins)} 款"
    return " · ".join(filter(None, [name, skin]))


def skin_words(scope, item):
    yield from _skins(scope, item)
    localized = scope.get("skin_localized", {})
    for n in item.get("skins", ()):
        for row in localized.get(str(n), {}).values():
            yield row["name"]


def ability_words(scope):
    words = defaultdict(set)
    for names in (scope.get("abilities", {}), *scope.get("ability_names", {}).values()):
        for slot, name in names.items():
            if name:
                words[slot].add(name.casefold())
    return {slot: " ".join(names) for slot, names in words.items()}


def annotate_names(track, entry, meta, item, facts):
    # 每条位置使用其所在版本的名称。合并目录里的同名英雄不能替它补资料。
    name = entry["name"]
    owner = _owner(name, _skins(meta, item))
    track.update(object=name, owner=owner, context=f"{track['version']} · {owner}")
    if locales := meta.get("name_locales"):
        track["name_locales"] = locales
    localized = {}
    for lang, row in entry.get("localized", {}).items():
        name = row["name"] + (" · 经典" if entry.get("special") else "")
        values = {"name": name, "owner": _owner(name, _skins(meta, item, lang))}
        if facts:
            abilities = meta.get("ability_names", {}).get(lang, {})
            if ability := abilities.get(facts.tag):
                values["event"] = facts.caption(track["category"], ability)
        localized[lang] = values
    if localized:
        track["localized"] = localized
