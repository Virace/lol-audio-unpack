"""按英雄核实所有皮肤声明，共用物理位置，分别保留每组声明的事件范围。"""

from collections import defaultdict

from league_tools import BIN

from ..messages import error
from .events import EventIndex
from .resources import find_media, record_issue


def skin_path(alias, number):
    return f"data/characters/{alias.lower()}/skins/skin{number}.bin"


def read_units(client, path):
    entry = client.unique(path)
    with entry.open() as stream:
        return entry.origin, parse_units(stream, path)


def parse_units(source, path):
    """已读取的皮肤声明可直接解析，避免再次打开和解压同一份 BIN。"""
    groups = BIN(source, source=path).data
    return [unit for group in groups for unit in group.bank_units]


def signature(units):
    return tuple(
        (u.category, tuple(u.bank_path), tuple((e.string, e.hash) for e in u.events))
        for u in units
    )


def inspect_skins(client, alias, skins, numbers, result):
    """先读完整声明，再限定本次需要打开的容器。相同声明只留一份图输入。"""
    selected = set(numbers)
    if missing := selected.difference(skins):
        raise error("skin_unavailable", skins=sorted(missing))
    references = defaultdict(list)
    groups = {}
    bins = {}
    for number, skin in skins.items():
        origin, units = read_units(client, skin_path(alias, number))
        if not units:
            raise error("skin_audio_missing", skin_id=skin.id)
        for unit in units:
            for path in unit.bank_path:
                references[path.lower()].append(
                    (skin.depth, skin.id, unit.category, path)
                )
        if number in selected:
            bins[number] = origin
            members, _ = groups.setdefault(signature(units), ([], units))
            members.append(number)

    result["ownership"] = {"checked": len(skins), "containers": []}
    result["bins"] = bins
    if len(bins) == 1:
        result["bin"] = next(iter(bins.values()))
    return list(groups.values()), references


def describe_owners(client, references, paths, result):
    containers = result["ownership"]["containers"]
    for path in sorted(set(paths)):
        claims = references[path.lower()]
        _, owner, category, _ = min(claims)
        try:
            entries = client.entries(path)
        except FileNotFoundError as exc:
            record_issue(result, exc, "ownership_issues")
            result["status"] = "partial"
            continue
        for entry in entries:
            containers.append(
                {
                    **entry.origin,
                    "hash": f"{entry.record.path_hash:016x}",
                    "owner": owner,
                    "category": category,
                    "declared_by": sorted({row[1] for row in claims}),
                }
            )


def grouped_media(options, client, result, groups):
    """目录只扫描一次。跨库查询严格留在各自皮肤的声明集合中。"""
    paths = defaultdict(set)
    scopes = []
    for numbers, units in groups:
        filtered = [
            u for u in units if not options.category or u.category == options.category
        ]
        if not filtered:
            raise error(
                "skin_category_missing", skins=numbers, category=options.category
            )
        for unit in filtered:
            for path in unit.bank_path:
                paths[path].update(numbers)
        scopes.append((numbers, units, filtered))

    locations = {}
    result["sources"] = []
    find_media(
        client,
        paths,
        locations,
        None,
        result,
        bulk=bool(
            (options.collect or options.compare or options.export)
            and not options.select_ids
        ),
    )
    if not locations:
        raise error("declared_media_missing")
    for clips in locations.values():
        for clip in clips:
            clip.location["skins"] = sorted(paths[clip.location["path"]])

    def relations():
        loaded = {}
        for numbers, units, filtered in scopes:
            index = EventIndex(client, units, loaded)
            visible = {}
            for number, clips in locations.items():
                matches = [c for c in clips if numbers[0] in c.location["skins"]]
                if matches:
                    visible[number] = matches
            for row, allowed in index.relations(
                filtered, visible, full=not options.category
            ):
                yield dict(row, skins=numbers), allowed

    return dict(sorted(locations.items())), relations()
