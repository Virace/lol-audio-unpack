"""按选中的皮肤查原始事件。列声明不读音频，精确事件只查动作实际引用的编号。"""

from dataclasses import dataclass

from ..failures import stop_reason
from ..messages import error
from .events import EventIndex, declarations
from .hero_media import HeroMedia
from .ownership import describe_owners
from .resources import find_media, selection_issue
from .search import search


def event_row(name, detail):
    """单一声明和跨皮肤查询保留相同的事件记录，供入库和命名使用。"""
    row = {
        "name": name,
        "hash": detail["event_hash"],
        "category": detail["category"],
        "actions": detail["actions"],
        "status": detail["resolution"]["status"],
    }
    if "play_resolution" in detail:
        row["play_status"] = detail["play_resolution"]["status"]
    if "nested_events" in detail:
        row["nested_events"] = detail["nested_events"]
    if "paired_audio" in detail["event_bank"]:
        row["paired_audio"] = detail["event_bank"]["paired_audio"]
    return row


def _listed(options, groups, result, catalog):
    # 仅合并原名、哈希、分类、声明库均相同的条目。同名不同库仍是两个选择。
    matched = {}
    needle = options.events.casefold()
    for numbers, units in groups:
        for declaration in declarations(units):
            if options.category and declaration.category != options.category:
                continue
            if needle in declaration.name.casefold():
                matched.setdefault(declaration, []).extend(numbers)
    rows = [
        dict(declaration.describe(), skins=sorted(numbers))
        for declaration, numbers in matched.items()
    ]
    if options.search:
        hero = result["champion"]
        rows = search(
            rows,
            hero.get("prime_alias", options.champion),
            options.search,
            result,
            catalog.abilities(hero),
        )
    result["events"] = rows
    return {}, ()


@dataclass
class _Match:
    index: EventIndex
    detail: dict
    banks: dict
    allowed: dict
    resolution: object


def matching_events(options, units):
    """精确名称可能在同一款的多个分类中重复，只按显式分类收窄。"""
    return [
        d
        for d in declarations(units)
        if d.name == options.event
        and (not options.category or options.category == d.category)
    ]


def _matches(options, client, groups, result, event_indexes):
    # 相同库的基础图只解析一次。关联库和跨库解析仍属于各自的声明组。
    loaded = {}
    matches = []
    first_error = None
    for numbers, units in groups:
        selected = matching_events(options, units)
        if not selected:
            continue
        index = EventIndex(client, units, loaded)
        if event_indexes is not None:
            event_indexes.append(index)
        for declaration in selected:
            detail = {"skins": numbers}
            try:
                # 部分解析也可能给出编号。其范围尚未核实，不能加入其他声明的候选。
                resolved = index.resolve_event(
                    declaration, detail, require_complete=True
                )
            except (OSError, EOFError, ValueError) as exc:
                client.check_active()
                first_error = first_error or exc
                selection_issue(
                    result, exc, skins=numbers, category=declaration.category
                )
                continue
            matches.append(_Match(index, detail, *resolved))
    if not matches:
        raise first_error or error("event_not_declared", event=options.event)
    return matches


def _missing(inventory, allowed):
    return {
        number
        for number, banks in allowed.items()
        if not any(clip.location["path"] in banks for clip in inventory.get(number, ()))
    }


def _read_paths(pool, paths):
    # 预先知道所有选中声明的播放编号。首次读取每个目录时一次查齐，随后仅按本组路径过滤。
    extra = dict.fromkeys(p for p in paths if p not in pool.scanned)
    if extra:
        failed = find_media(
            pool.client,
            extra,
            pool.inventory,
            dict.fromkeys(pool.locations, extra),
            pool.result,
            partial=True,
        )
        pool.incomplete_paths.update(failed)
        pool.scanned.update(extra)


def _direct(pool, match):
    """同一位置只交付一次，每条声明的实际归属分别保留。"""
    members = match.detail["skins"]
    for number, paths in match.allowed.items():
        for clip in pool.inventory.get(number, ()):
            if clip.location["path"] not in paths:
                continue
            if "skins" not in clip.location:
                pool.locations[number].append(clip)
                clip.location["skins"] = members
            else:
                clip.location["skins"] = sorted(
                    set(clip.location["skins"]).union(members)
                )
            if origin := pool.sources.pop(clip.location["path"], None):
                pool.result["sources"].append(origin)


def _resolve_match(pool, match):
    name = pool.options.event
    row = event_row(name, match.detail)
    row["skins"] = match.detail["skins"]
    missing = _missing(pool.inventory, match.allowed)
    scope = {"skins": row["skins"], "category": row["category"]}
    verified = True
    try:
        evidence = match.index.companions(match.resolution, missing, match.allowed)
        if evidence:
            match.detail["companions"] = row["companions"] = evidence
            extra = sorted(set().union(*(match.allowed[n] for n in missing)))
            _read_paths(pool, extra)
            missing = _missing(pool.inventory, match.allowed)
    except (OSError, EOFError, ValueError) as exc:
        if stop_reason(exc):
            raise
        pool.client.check_active()
        verified = False
        selection_issue(
            pool.result, error("companion_bank_unverified", event=name), **scope
        )
    _direct(pool, match)
    if verified and missing:
        try:
            missing = pool.supplement(
                match.index,
                row["skins"],
                sorted(missing),
                match.allowed,
                wanted=pool.locations,
            )
        except (OSError, EOFError, ValueError) as exc:
            pool.client.check_active()
            selection_issue(pool.result, exc, **scope)
    if missing:
        row["missing_media"] = sorted(missing)
        match.detail["missing_media"] = row["missing_media"]
        pool.result["status"] = "partial"
    return row, match.allowed


def _exact(options, client, groups, references, result, event_indexes):
    matches = _matches(options, client, groups, result, event_indexes)
    pool = HeroMedia(options, client, result, references, groups=groups)
    result["sources"] = []
    pool.locations = {n: [] for match in matches for n in match.allowed}
    _read_paths(pool, (path for match in matches for path in match.banks))
    relations = [_resolve_match(pool, match) for match in matches]
    result["event_matches"] = [match.detail for match in matches]
    if not any(pool.locations.values()):
        raise error("declared_media_missing")
    return pool.locations, relations


def grouped_events(options, client, groups, references, result, catalog, event_indexes):
    units = [unit for _, group in groups for unit in group]
    result["categories"] = list(dict.fromkeys(u.category for u in units))
    if options.category and options.category not in result["categories"]:
        raise error("category_unavailable", requested=options.category)
    if options.events is not None:
        output = _listed(options, groups, result, catalog)
    else:
        output = _exact(options, client, groups, references, result, event_indexes)
    if options.ownership:
        paths = {
            p
            for u in units
            if not options.category or u.category == options.category
            for p in u.bank_path
        }
        paths.update(s["path"] for s in result.get("sources", ()))
        describe_owners(client, references, paths, result)
    return output
