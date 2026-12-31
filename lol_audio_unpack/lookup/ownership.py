"""按英雄核实所有皮肤声明，共用物理位置，分别保留每组声明的事件范围。"""

from collections import defaultdict

from league_tools import BIN, FormatError

from ..messages import error
from .resources import record_issue, selection_issue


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
    units = parse_units(entry.read(), path)
    # 事件、皮肤归属、位置复核与导出共用同一份已核实的容器路径。
    if client.voice_pack:
        for unit in units:
            unit.bank_path = [client.voice_path(bank) for bank in unit.bank_path]
    return entry.origin, units


def prefetch_skins(client, alias, numbers):
    """只对已确定要读的清单条目合并区间。缺项或歧义由逐条读取按原规则处理。"""
    client.prefetch(skin_path(alias, number) for number in numbers)


def parse_units(source, path):
    """已读取的皮肤声明可直接解析，避免再次打开和解压同一份 BIN。"""
    groups = BIN(source, source=path).data
    return [unit for group in groups for unit in group.bank_units]


def signature(units):
    return tuple(
        (u.category, tuple(u.bank_path), tuple((e.string, e.hash) for e in u.events))
        for u in units
    )


def read_skin(client, alias, skin, *, partial):
    """单款与多款沿用相同的 BIN 错误定位，保留原始音频声明。"""
    number = skin.number
    try:
        origin, units = read_units(client, skin_path(alias, number))
    except FormatError as exc:
        if not partial:
            raise
        raise error("skin_bin_invalid", champion=alias, skin=number) from exc
    if not units:
        raise error(
            "skin_audio_missing", skin_id=skin.id if skin.id is not None else number
        )
    return origin, units


def inspect_skins(
    client, alias, skins, numbers, result, *, partial=False, verify_owners=True
):
    """先读完整声明，再限定本次需要打开的容器。相同声明只留一份图输入。"""
    selected = set(numbers)
    if missing := selected.difference(skins):
        raise error("skin_unavailable", skins=sorted(missing))
    references = defaultdict(list)
    groups = {}
    bins = {}
    # 纯 GAME 只有序号，无法证明完整归属。只查选中皮肤，缺媒体时仍可跨皮肤补查。
    owners = verify_owners and all(skin.id is not None for skin in skins.values())
    first_error = None
    checked = 0
    prefetch_skins(client, alias, skins if owners else selected)
    for number, skin in skins.items():
        if not owners and number not in selected:
            continue
        try:
            origin, units = read_skin(client, alias, skin, partial=partial)
        except (OSError, EOFError, ValueError) as exc:
            if not partial:
                raise
            client.check_active()
            if number in selected:
                first_error = first_error or exc
                selection_issue(result, exc, skins=[number])
            else:
                # 未点选的皮肤只参与归属核对，不能进入失败重试的交付范围。
                record_issue(result, exc, "ownership_issues")
                result["status"] = "partial"
            continue
        if owners:
            checked += 1
            for unit in units:
                for path in unit.bank_path:
                    references[path.lower()].append(
                        (skin.depth, skin.id, unit.category, path)
                    )
        if number in selected:
            bins[number] = origin
            members, _ = groups.setdefault(signature(units), ([], units))
            members.append(number)

    if first_error and not groups:
        raise first_error
    if verify_owners:
        result["ownership"] = {"checked": checked, "containers": []}
    result["bins"] = bins
    if len(bins) == 1:
        result["bin"] = next(iter(bins.values()))
    # 一份声明损坏时仍可交付其他组的直接引用，但不能据不完整名单猜测原始归属。
    complete = owners and checked == len(skins)
    return list(groups.values()), references if complete else None


def describe_owners(client, references, paths, result):
    if references is None:
        return
    containers = result["ownership"]["containers"]
    failed = {issue.get("path") for issue in result.get("issues", ())}
    for path in sorted(set(paths)):
        if path in failed:
            continue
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
