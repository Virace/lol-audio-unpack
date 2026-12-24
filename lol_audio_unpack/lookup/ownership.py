"""按英雄核实所有皮肤声明，共用物理位置，分别保留每组声明的事件范围。"""

from collections import defaultdict

from league_tools import BIN

from ..messages import error
from .game_files import GamePath
from .resources import record_issue


def skin_path(alias, number):
    return f"data/characters/{alias.lower()}/skins/skin{number}.bin"


def skin_entries(archives, alias, *, skip=None):
    """按完整皮肤 ID 末三位查本英雄的 BIN 目录项，枚举时不读正文。"""
    for number in range(1000):
        if number != skip:
            path = skin_path(alias, number)
            if any(wad.find_entries(path) for wad in archives):
                yield number, path


def read_units(client, path):
    entry = client.unique(path)
    return entry.origin, parse_units(entry.read(), path)


def prefetch_skins(client, alias, numbers):
    """只对已确定要读的清单条目合并区间。缺项或歧义由逐条读取按原规则处理。"""
    if len(numbers) < 2:
        return
    for path, wad in client.files.items():
        if not isinstance(path, GamePath):
            continue
        ranges = []
        for number in numbers:
            matches = wad.find_entries(skin_path(alias, number))
            if len(matches) != 1:
                continue
            entry = matches[0]
            if entry.offset >= wad.header_size and entry.compressed_size:
                ranges.append((entry.offset, entry.compressed_size))
        if len(ranges) > 1:
            path.prefetch(ranges)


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
    # 纯 GAME 只有序号，无法证明完整归属。只查选中皮肤，缺媒体时仍可跨皮肤补查。
    owners = all(skin.id is not None for skin in skins.values())
    prefetch_skins(client, alias, skins if owners else selected)
    for number, skin in skins.items():
        if not owners and number not in selected:
            continue
        origin, units = read_units(client, skin_path(alias, number))
        if not units:
            raise error(
                "skin_audio_missing", skin_id=skin.id if skin.id is not None else number
            )
        if owners:
            for unit in units:
                for path in unit.bank_path:
                    references[path.lower()].append(
                        (skin.depth, skin.id, unit.category, path)
                    )
        if number in selected:
            bins[number] = origin
            members, _ = groups.setdefault(signature(units), ([], units))
            members.append(number)

    result["ownership"] = {"checked": len(skins) if owners else 0, "containers": []}
    result["bins"] = bins
    if len(bins) == 1:
        result["bin"] = next(iter(bins.values()))
    return list(groups.values()), references if owners else None


def describe_owners(client, references, paths, result):
    if references is None:
        return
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
