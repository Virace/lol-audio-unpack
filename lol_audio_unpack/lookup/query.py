"""按用户选择发现本地来源，保留声明范围内的全部媒体位置。"""

import json

from .catalog import Catalog, is_special_alias
from .events import EventIndex, declarations
from .ownership import (
    describe_owners,
    grouped_media,
    inspect_skins,
    read_units,
    skin_path,
)
from .resources import ChoiceRequired, find_media
from .search import search


def game_versions(game, client):
    versions = {}
    for kind in ("code", "content"):
        metadata = game / f"{kind}-metadata.json"
        if client.track(metadata):
            versions[kind] = json.loads(metadata.read_text("utf-8-sig"))["version"]
    return versions


def discover(options, client, result):
    game = options.client.resolve() / "Game"
    if options.map is not None:
        folder = game / "DATA/FINAL/Maps/Shipping"
        name = f"Map{options.map}" if options.map else "Common"
        path = f"data/maps/shipping/{name.lower()}/{name.lower()}.bin"
    else:
        folder = game / "DATA/FINAL/Champions"
        name = options.champion
        path = skin_path(name, options.skin)
        if is_special_alias(name):
            # 只借用已核实的物理包。皮肤 BIN、事件范围及交付身份都保留特殊英雄。
            hero = result.get("champion")
            if not hero:
                catalog = Catalog(client, options.client.resolve(), options.locale)
                hero = catalog.find(name)
            name = hero["prime_alias"]
    base = folder / f"{name}.wad.client"
    if not base.is_file():
        raise FileNotFoundError(f"找不到资源 {base}")
    # Windows 可以用不同大小写打开同一文件，来源键使用磁盘中的拼写。
    base = next(folder.glob(base.name), base)
    languages = {
        p.name.split(".")[1]: p
        for p in folder.glob(f"{name}.*.wad.client")
        if len(p.name.split(".")) == 4
    }
    locale = options.locale
    if locale is None and len(languages) == 1:
        locale = next(iter(languages))
    if locale is not None and locale not in languages:
        raise ValueError(f"语言 {locale} 不可用，可选 {sorted(languages)}")
    if not locale and languages:
        raise ChoiceRequired("locale", f"指定语言 {sorted(languages)}")
    result.update(locale=locale, versions=game_versions(game, client))
    client.add(base)
    if locale:
        client.add(languages[locale])
    if options.map:
        names = ["Common.wad.client"]
        if locale:
            names.append(f"Common.{locale}.wad.client")
        for filename in names:
            if client.track(folder / filename):
                client.add(folder / filename)
    return path


def query(options, client, result, catalog=None):
    if not options.lobby:
        return _query(options, client, result, catalog)
    from .lobby import append_lobby

    catalog = catalog or Catalog(client, options.client.resolve(), options.locale)
    client.stamps.update(catalog.archives.stamps)
    hero = catalog.find(options.champion)
    options.champion = hero["alias"]
    result.update(champion=hero, metadata_locale=catalog.language)
    if options.category == "Lobby":
        discover(options, client, result)
        result.update(sources=[], categories=["Lobby"])
        if options.all_skins or any(options.skin_ids):
            skins = catalog.skins(hero)
            if not set(options.skin_ids) <= skins.keys():
                raise ValueError("所选皮肤不在当前英雄名单中")
        if options.all_skins or len(options.skin_ids) > 1:
            result["skin_ids"] = (
                list(skins) if options.all_skins else list(options.skin_ids)
            )
        locations, relations = {}, ()
    else:
        locations, relations = _query(options, client, result, catalog)
    append_lobby(options, client, result, hero, locations)
    return locations, relations


def _query(options, client, result, catalog):
    if options.champions is not None:
        catalog = Catalog(client, options.client.resolve(), options.locale)
        result.update(
            champions=catalog.search(options.champions),
            metadata_locale=catalog.language,
        )
        return {}, ()
    grouped = options.all_skins or len(options.skin_ids) > 1
    if options.champion and (
        options.skins
        or options.ownership
        or grouped
        or options.search
        or is_special_alias(options.champion)
        or not options.champion.isascii()
        or options.champion.isdigit()
    ):
        catalog = catalog or Catalog(client, options.client.resolve(), options.locale)
        client.stamps.update(catalog.archives.stamps)
        hero = catalog.find(options.champion)
        options.champion = hero["alias"]
        result.update(champion=hero, metadata_locale=catalog.language)
        if options.skins or options.ownership or grouped:
            skins = catalog.skins(hero)
            if options.skins:
                result["skins"] = [s.describe() for s in skins.values()]
                return {}, ()

    path = discover(options, client, result)
    if options.ownership or grouped:
        numbers = list(skins) if options.all_skins else options.skin_ids
        groups, references = inspect_skins(
            client, options.champion, skins, numbers, result
        )
        units = [unit for _, group in groups for unit in group]
        if grouped:
            result["skin_ids"] = numbers
            result["declaration_groups"] = len(groups)
            output = grouped_media(options, client, result, groups)
            paths = (
                p
                for u in units
                if not options.category or u.category == options.category
                for p in u.bank_path
            )
            describe_owners(client, references, paths, result)
            return output
    else:
        result["bin"], units = read_units(client, path)
    if not units:
        raise ValueError("BIN 没有可用音频声明")
    index = EventIndex(client, units)
    result["categories"] = list(dict.fromkeys(unit.category for unit in units))
    if options.category:
        units = [unit for unit in units if unit.category == options.category]
        if not units:
            raise ValueError("BIN 未声明该分类，请检查 categories")
    if options.events is not None:
        if options.ownership:
            describe_owners(
                client, references, (p for u in units for p in u.bank_path), result
            )
        result["events"] = [
            d.describe()
            for d in declarations(units)
            if options.events.casefold() in d.name.casefold()
        ]
        if options.search:
            result["events"] = search(
                result["events"],
                hero.get("prime_alias", options.champion),
                options.search,
                result,
                catalog.abilities(hero),
            )
        return {}, ()

    locations, relations, banks = _resolve_media(options, client, units, index, result)
    if options.ownership:
        describe_owners(client, references, banks, result)
    if not locations:
        raise ValueError("声明范围内未找到媒体")
    return locations, relations


def _resolve_media(options, client, units, index, result):
    """精确事件保留动作顺序，整批枚举按媒体编号排序。归属核对包含补查的事件库。"""
    allowed = None
    if options.event:
        banks, allowed, resolution = index.lookup(units, options.event, result)
    else:
        banks = dict.fromkeys(path for unit in units for path in unit.bank_path)

    locations = {number: [] for number in allowed or ()}
    bulk = bool(
        options.media
        and (options.collect or options.compare or options.export)
        and not options.select_ids
    )
    result["sources"] = []
    find_media(client, banks, locations, allowed, result, bulk=bulk)
    if allowed is not None:
        row = {
            "name": options.event,
            "hash": result["event_hash"],
            "category": result["category"],
            "actions": result["actions"],
            "status": result["resolution"]["status"],
        }
        if "play_resolution" in result:
            row["play_status"] = result["play_resolution"]["status"]
        if "nested_events" in result:
            row["nested_events"] = result["nested_events"]
        if "paired_audio" in result["event_bank"]:
            row["paired_audio"] = result["event_bank"]["paired_audio"]
        missing = {n for n, clips in locations.items() if not clips}
        try:
            evidence = index.companions(resolution, missing, allowed)
        except (OSError, EOFError, ValueError) as exc:
            result.setdefault("unresolved", []).append(f"关联事件库未核实 {exc}")
            evidence = []
        if evidence:
            row["companions"] = result["companions"] = evidence
            extra = sorted(
                set().union(*(allowed[n] for n in missing)).difference(banks)
            )
            find_media(client, extra, locations, allowed, result)
            banks.update(dict.fromkeys(extra))
        relations = [(row, allowed)]
    else:
        relations = index.relations(units, locations, full=not options.category)
    return (locations if allowed else dict(sorted(locations.items()))), relations, banks


def describe(locations, result):
    result["candidates"] = [
        {"id": number, "locations": [clip.location for clip in clips]}
        for number, clips in locations.items()
    ]
    if any(
        "recovery_issue" in c.location for clips in locations.values() for c in clips
    ):
        result["status"] = "partial"


def select(locations, number, source):
    if number not in locations:
        raise ValueError("所选媒体不在当前候选内")
    matches = locations[number]
    if source:
        matches = [clip for clip in matches if clip.location["source"] == source]
    if not matches:
        raise ValueError(f"所选候选缺少对应媒体或来源 {number}")
    if len(matches) != 1:
        if source:
            raise ValueError(f"同一容器中有多份媒体 {number}，无法唯一选择")
        raise ChoiceRequired("source", f"所选媒体来源歧义 {number}")
    return matches[0]
