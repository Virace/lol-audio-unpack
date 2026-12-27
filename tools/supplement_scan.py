"""独立读取皮肤声明所用的普通音频包，和产品全选得到的目录逐项对照。"""

import re
from collections import defaultdict
from dataclasses import dataclass, replace
from pathlib import Path
from struct import iter_unpack, unpack

from lol_audio_unpack.lookup.catalog import Catalog
from lol_audio_unpack.lookup.ownership import read_units, skin_entries
from lol_audio_unpack.lookup.query import discover, query
from lol_audio_unpack.lookup.resources import EVENT_BANK

from .media_replay import require


@dataclass
class Inventory:
    hero: dict
    skins: list
    claims: dict
    records: list
    bodies: dict


def _read(stream, start, length, size):
    require(0 <= start <= start + length <= size, "越界", start, length, size)
    stream.seek(start)
    data = stream.read(length)
    require(len(data) == length, "读取不完整", start, length)
    return data


def _bank(stream, size):
    tag, length = unpack("<4sI", _read(stream, 0, 8, size))
    require(tag == b"BKHD" and length >= 4, "不支持的 BNK 头")
    pos = 8 + length
    if pos == size:
        return 0, []
    tag, length = unpack("<4sI", _read(stream, pos, 8, size))
    require(tag == b"DIDX" and length % 12 == 0, "不支持的 BNK 索引")
    rows = list(iter_unpack("<III", _read(stream, pos + 8, length, size)))
    pos += 8 + length
    tag, length = unpack("<4sI", _read(stream, pos, 8, size))
    require(tag == b"DATA" and pos + 8 + length == size, "不支持的 BNK 数据段")
    return pos + 8, rows


def _pack(stream, size):
    tag, version, count = unpack("<4sII", _read(stream, 0, 12, size))
    require(tag == b"r3d2" and version == 1, "不支持的 WPK 版本")
    table = _read(stream, 12, count * 4, size)
    boundary = 12 + len(table)
    rows = []
    for (at,) in iter_unpack("<I", table):
        require(at >= boundary, "WPK 描述符重叠")
        offset, length, chars = unpack("<III", _read(stream, at, 12, size))
        name = _read(stream, at + 12, 2 * chars, size).decode("utf-16-le")
        require(
            re.fullmatch(r"[0-9]+\.wem", name, re.IGNORECASE), "不支持的媒体名", name
        )
        boundary = at + 12 + 2 * chars
        rows.append((int(name[:-4]), offset, length))
    require(all(pos >= boundary for _, pos, _ in rows), "WPK 载荷覆盖目录")
    return 0, rows


def audio(path):
    if EVENT_BANK.fullmatch(path):
        return False
    require(path.lower().endswith((".bnk", ".wpk")), "未知声明", path)
    return True


def source(origin):
    return Path(origin["wad"]).name + "/" + origin["path"]


def needed(doc, local):
    # 只为实际播放引用中跨组的目标出具证据。不依赖目录返回的位置总数。
    targets = {(n, s) for event in doc["events"] for n, s in event["targets"]}
    outside = {
        (t["id"], t["source"]) for t in doc["tracks"] if t["source"] not in local
    }
    require(outside and outside <= targets, "缺少可核实的跨组目标", outside - targets)
    return {n for n, _ in outside}


def enumerate_raw(request, client, doc):
    catalog = Catalog.for_source(client, request.client, request.locale)
    hero = catalog.find(request.champion)
    declared = catalog.skins(hero)
    discover(request, client, {})
    bins = dict(skin_entries(client.files.values(), request.champion))
    require(bins.keys() == declared.keys(), "LCU 与 GAME 皮肤范围不符")
    claims = defaultdict(set)
    for skin, path in bins.items():
        _, units = read_units(client, path)
        require(units, "无声明", skin)
        for unit in units:
            for bank in unit.bank_path:
                claims[source(client.unique(bank).origin)].add(skin)
    ids = needed(doc, {s for s, skins in claims.items() if request.skin in skins})
    records = []
    bodies = {}
    for name in sorted(claims):
        _, path = name.split("/", 1)
        if not audio(path):
            continue
        entry = client.unique(path)
        rec = entry.record
        require(
            rec.type == 0 and rec.size == rec.compressed_size and not rec.duplicate,
            "非独立直读条目",
            name,
        )
        with entry.open() as stream:
            parser = _pack if path.lower().endswith(".wpk") else _bank
            base, rows = parser(stream, rec.size)
            end = base
            for number, offset, length in sorted(rows, key=lambda r: r[1]):
                start = base + offset
                require(
                    end <= start < start + length <= rec.size,
                    "媒体越界或重叠",
                    name,
                    number,
                )
                end = start + length
                records.append((number, name, offset, length))
                if number in ids:
                    require((number, name) not in bodies, "同一来源重号", number, name)
                    bodies[number, name] = (
                        rec.offset + start,
                        _read(stream, start, length, rec.size),
                    )
    return Inventory(hero, sorted(bins), claims, records, bodies)


def enumerate_product(request, client, doc):
    result = {}
    locations, relations = query(
        replace(request, skin_ids=(), all_skins=True), client, result
    )
    # 消费延迟求值的事件图，不能省略产品实际关联阶段。
    for _ in relations:
        pass
    require(
        not result.get("ownership_issues") and not result.get("unresolved"),
        "归属不完整",
    )
    owners = result["ownership"]
    require(owners["checked"] == len(result["skin_ids"]), "未核实全部声明")
    claims = {
        source(row): {n % 1000 for n in row["declared_by"]}
        for row in owners["containers"]
    }
    ids = needed(doc, {s for s, skins in claims.items() if request.skin in skins})
    records = []
    bodies = {}
    for n, clips in locations.items():
        for clip in clips:
            name = clip.location["source"]
            records.append((n, name, clip.offset, clip.location["bytes"]))
            if n in ids:
                require(
                    clip.span and (n, name) not in bodies, "不明确的物理位置", n, name
                )
                bodies[n, name] = (clip.span.start, clip.read())
    return Inventory(
        result["champion"], sorted(result["skin_ids"]), claims, records, bodies
    )
