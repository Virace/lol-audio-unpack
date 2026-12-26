"""按用户选择发现本地来源，保留声明范围内的全部媒体位置。"""

import json
from collections.abc import Collection

from ..messages import current_language, error, error_fields
from .catalog import Catalog, is_special_alias
from .events import EventIndex, declarations
from .game_files import GamePath
from .hero_media import HeroMedia, grouped_media
from .labels import label
from .ownership import (
    describe_owners,
    inspect_skins,
    read_units,
    skin_path,
)
from .resources import ChoiceRequired, find_media, record_issue, recovery_error
from .search import search


def game_versions(game, client):
    if isinstance(game, GamePath):
        # 版本已在检测时核实。常规查找和位置复核不再发起元数据请求。
        return game.tree.builds.copy()
    versions = {}
    for kind in ("code", "content"):
        metadata = game / f"{kind}-metadata.json"
        if client.track(metadata):
            versions[kind] = json.loads(metadata.read_text("utf-8-sig"))["version"]
    return versions


def audio_locale(
    requested: str | None, available: Collection[str], *, required: bool = False
) -> str | None:
    """按实际包名选择音频。无语言包的通用资源可单独读取，工作台要求有包。"""
    if requested is not None:
        if requested not in available:
            raise error(
                "audio_locale_unavailable",
                requested=requested,
                available=sorted(available),
            )
        return requested
    if len(available) == 1:
        return next(iter(available))
    if available:
        raise ChoiceRequired(
            "locale", "audio_locale_required", available=sorted(available)
        )
    if required:
        raise error("audio_packs_missing")
    return None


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
                catalog = Catalog.for_source(
                    client, options.client.resolve(), options.locale
                )
                hero = catalog.find(name)
            name = hero["prime_alias"]
    base = folder / f"{name}.wad.client"
    if not base.is_file():
        raise error("game_archive_missing", FileNotFoundError, archive=base.name)
    # Windows 可以用不同大小写打开同一文件，来源键使用磁盘中的拼写。
    base = next(folder.glob(base.name), base)
    languages = {
        p.name.split(".")[1]: p
        for p in folder.glob(f"{name}.*.wad.client")
        if len(p.name.split(".")) == 4
    }
    locale = audio_locale(options.locale, languages)
    result.update(locale=locale, versions=game_versions(game, client))
    client.add(base)
    if locale:
        client.add(languages[locale])
        if options.champion:
            client.voice_pack = locale, languages[locale]
    if options.map:
        names = ["Common.wad.client"]
        if locale:
            names.append(f"Common.{locale}.wad.client")
        for filename in names:
            if client.track(folder / filename):
                client.add(folder / filename)
    return path


def query(options, client, result, catalog=None, *, event_indexes=None):
    """返回位置和事件关系。需要核对预加载时可收集同次查询的事件索引。"""
    if not options.lobby:
        return _query(options, client, result, catalog, event_indexes)
    from .lobby import append_lobby

    catalog = catalog or Catalog.for_source(
        client, options.client.resolve(), options.locale
    )
    client.stamps.update(catalog.archives.stamps)
    hero = catalog.find(options.champion)
    options.champion = hero["alias"]
    result.update(champion=hero, metadata_locale=catalog.language)
    if options.category == "Lobby":
        discover(options, client, result)
        result.update(sources=[], categories=["Lobby"])
        if options.all_skins or any(options.skin_ids):
            skins = catalog.skins(hero)
            if missing := set(options.skin_ids).difference(skins):
                raise error("skin_unavailable", skins=sorted(missing))
        if options.all_skins or len(options.skin_ids) > 1:
            result["skin_ids"] = (
                list(skins) if options.all_skins else list(options.skin_ids)
            )
        locations, relations = {}, ()
    else:
        locations, relations = _query(options, client, result, catalog, event_indexes)
    append_lobby(options, client, result, hero, locations)
    return locations, relations


def _query(options, client, result, catalog, event_indexes):
    if options.champions is not None:
        catalog = Catalog.for_source(client, options.client.resolve(), options.locale)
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
        catalog = catalog or Catalog.for_source(
            client, options.client.resolve(), options.locale
        )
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
    references = None
    if options.ownership or grouped:
        numbers = list(skins) if options.all_skins else options.skin_ids
        groups, references = inspect_skins(
            client, options.champion, skins, numbers, result
        )
        units = [unit for _, group in groups for unit in group]
        if grouped:
            result["skin_ids"] = numbers
            result["declaration_groups"] = len(groups)
            pool = HeroMedia(options, client, result, references)
            output = grouped_media(pool, groups, event_indexes)
            paths = {
                p
                for u in units
                if not options.category or u.category == options.category
                for p in u.bank_path
            }
            paths.update(s["path"] for s in result["sources"])
            describe_owners(client, references, paths, result)
            return output
    else:
        result["bin"], units = read_units(client, path)
    if not units:
        raise error("bin_audio_missing")
    index = EventIndex(client, units)
    if event_indexes is not None:
        event_indexes.append(index)
    result["categories"] = list(dict.fromkeys(unit.category for unit in units))
    if options.category:
        units = [unit for unit in units if unit.category == options.category]
        if not units:
            raise error("category_unavailable", requested=options.category)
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

    pool = HeroMedia(options, client, result, references) if options.champion else None
    locations, relations, banks = _resolve_media(
        options, client, units, index, result, pool
    )
    if options.ownership:
        banks.update(dict.fromkeys(s["path"] for s in result["sources"]))
        describe_owners(client, references, banks, result)
    if not locations:
        raise error("declared_media_missing")
    return locations, relations


def _resolve_media(options, client, units, index, result, pool):
    """精确事件保留动作顺序，整批枚举按媒体编号排序。归属核对包含补查的事件库。"""
    allowed = None
    if options.event:
        banks, allowed, resolution = index.lookup(units, options.event, result)
    else:
        banks = dict.fromkeys(path for unit in units for path in unit.bank_path)
        if pool is not None:
            locations, relations = pool.enumerate(banks, [(None, index, units)])
            return locations, relations, banks

    locations = {number: [] for number in allowed or ()}
    result["sources"] = []
    find_media(client, banks, locations, allowed, result)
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
        except OSError, EOFError, ValueError:
            record_issue(
                result, error("companion_bank_unverified", event=options.event)
            )
            evidence = []
        if evidence:
            row["companions"] = result["companions"] = evidence
            extra = sorted(
                set().union(*(allowed[n] for n in missing)).difference(banks)
            )
            find_media(client, extra, locations, allowed, result)
            banks.update(dict.fromkeys(extra))
        # 精确事件只保存部分候选时，也要保留查找阶段已知的缺口。
        absent = sorted(n for n, clips in locations.items() if not clips)
        if absent and pool is not None:
            pool.locations = locations
            try:
                absent = pool.supplement(index, None, absent, allowed)
            except (OSError, EOFError, ValueError) as exc:
                record_issue(result, exc)
        if absent:
            row["missing_media"] = absent
        relations = [(row, allowed)]
    else:
        relations = index.relations(units, locations)
    return (locations if allowed else dict(sorted(locations.items()))), relations, banks


def display_location(location: dict) -> dict:
    """只转换返回给用户的说明，不改动原件登记、来源与命名所用的位置。"""
    if issue := location.get("recovery_issue"):
        details = error_fields(recovery_error(issue))
        details["reason"] = details.pop("error")
        return dict(location, recovery_issue={**issue, **details})
    if location.get("lobby"):
        return dict(location, title=label(location["lobby"], current_language()))
    return location


def describe(locations, result):
    result["candidates"] = [
        {"id": number, "locations": [display_location(clip.location) for clip in clips]}
        for number, clips in locations.items()
    ]
    if any(
        "recovery_issue" in c.location for clips in locations.values() for c in clips
    ):
        result["status"] = "partial"


def select(locations, number, source):
    if number not in locations:
        raise error("media_id_unavailable", media_id=number)
    matches = locations[number]
    if not matches:
        raise error("media_candidate_missing", media_id=number)
    if source:
        matches = [clip for clip in matches if clip.location["source"] == source]
        if not matches:
            raise error(
                "media_source_unavailable",
                media_id=number,
                requested=source,
                available=[clip.location["source"] for clip in locations[number]],
            )
    if len(matches) != 1:
        if source:
            raise error("media_source_duplicate", media_id=number, source=source)
        raise ChoiceRequired(
            "source",
            "media_source_required",
            media_id=number,
            available=[clip.location["source"] for clip in matches],
        )
    return matches[0]
