"""按本版皮肤声明判断浏览时可以合并的款式，不改变交付范围。"""

import re
from contextlib import ExitStack

from ..app.layout import media_kind
from ..lookup.ownership import read_units, signature, skin_path
from ..lookup.resources import EVENT_BANK, media


def _independent(client, skins, declarations):
    """查实际媒体目录，排除事件库、空 BNK 和重复声明。"""
    claims = {}
    for number, (banks, _) in declarations.items():
        for _, path in banks:
            if path.lower().endswith((".bnk", ".wpk")) and not EVENT_BANK.fullmatch(
                path
            ):
                claims.setdefault(path, set()).add(number)
    kinds = {n: set() for n in declarations}
    unknown = set()
    for path, numbers in claims.items():
        if 0 in numbers or re.search(r"(?:/Base/|_Base_)", path, re.IGNORECASE):
            continue
        match = re.search(r"(?:/|_)Skin(\d+)(?:/|_)", path, re.IGNORECASE)
        if match:
            owner = int(match[1])
            if owner not in numbers:
                continue
        elif len(numbers) == 1:
            owner = next(iter(numbers))
        else:
            roots = [n for n in numbers if skins[n].depth == 1]
            if len(roots) != 1:
                unknown.update(numbers)
                continue
            owner = roots[0]
        try:
            for entry in client.entries(path):
                with ExitStack() as stack:
                    stream = stack.enter_context(entry.open())
                    clips = media(stream, dict(entry.origin), stack)
                    if any(
                        not c.location.get("recovery_issue") and c.location["bytes"]
                        for _, c in clips
                    ):
                        kinds[owner].add(media_kind(entry.origin))
        except OSError, EOFError, ValueError:
            unknown.add(owner)
    return {n: sorted(values) for n, values in kinds.items() if n not in unknown}


def _units(client, alias, number):
    try:
        return read_units(client, skin_path(alias, number))[1]
    except ValueError, OSError, EOFError:
        # 未核实的款式保留原入口，不能因缺少声明就当作复用。
        return []


def _declarations(units):
    # 重复或拆分的声明不增加位置。保留事件对应的容器集合，防止串到同名事件。
    banks, events = set(), set()
    for category, paths, rows in signature(units):
        banks.update((category, p) for p in paths)
        events.update((category, frozenset(paths), name, key) for name, key in rows)
    return frozenset(banks), frozenset(events)


def shared_skins(client, alias, skins):
    """炫彩没有新增声明时收起。独立主款即使与其他主款相同也保留名称。"""
    declarations = {}
    for number in skins:
        units = _units(client, alias, number)
        if units:
            declarations[number] = _declarations(units)
    shared, overlap = {}, {}
    independent = _independent(client, skins, declarations)
    for skin in sorted(skins.values(), key=lambda s: (s.depth, s.number)):
        if skin.parent is None or skin.number not in declarations:
            continue
        parent = skin.parent % 1000
        banks, events = key = declarations[skin.number]
        if not banks or parent not in declarations:
            continue
        if independent.get(skin.number) == [] and (
            key == declarations[parent]
            or (
                parent
                and banks <= declarations[parent][0]
                and events <= declarations[parent][1]
            )
        ):
            shared[skin.number] = parent
        elif parent:
            common = banks & declarations[parent][0]
            if common:
                overlap[skin.number] = {
                    "parent": parent,
                    "paths": sorted({p for _, p in common}),
                    "events": sorted(
                        (c, n, h) for c, _, n, h in events & declarations[parent][1]
                    ),
                }
    return {"shared": shared, "independent": independent, "overlap": overlap}


def ordinary_paths(client, catalog, args, alias, locations):
    """经典和普通英雄使用同一组 WAD。在这组包内按容器路径核对，不能只看 ID。"""
    skins = catalog.skins(catalog.find(alias))
    wanted = {
        clip.location["path"].casefold()
        for clips in locations.values()
        for clip in clips
    }
    shared = set()
    for number in dict.fromkeys([0, *args.skin_ids, *skins]):
        if number not in skins:
            continue
        for unit in _units(client, alias, number):
            shared.update(
                p.casefold() for p in unit.bank_path if p.casefold() in wanted
            )
        if shared == wanted:
            break
    return shared
