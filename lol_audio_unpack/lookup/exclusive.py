"""在已核实的同一组英雄 WAD 内比对声明范围，不改变原始位置和归属。"""

from collections import defaultdict
from hashlib import sha256

from ..messages import error, known_error_code
from .catalog import Catalog
from .game_files import GamePath
from .ownership import read_units, skin_path
from .resources import EVENT_BANK, media


class MediaIndex:
    """仅在本次查询中复用媒体目录。同位置直接匹配，异位只读同长度候选。"""

    def __init__(self, client):
        self.client = client
        self.banks = {}
        self.clips = {}
        self.digests = {}
        self.unavailable = {}

    def position(self, number, clip):
        loc = clip.location
        if loc.get("recovery_issue") or not loc["bytes"]:
            raise error("media_not_verifiable", media_id=number, path=loc["path"])
        key = loc["wad"], loc["path"].casefold(), number, clip.offset, loc["bytes"]
        self.clips.setdefault(key, clip)
        return key

    def bank(self, path):
        key = path.casefold()
        if key not in self.banks:
            entry = self.client.unique(path)
            stream = self.client.stack.enter_context(entry.open())
            self.banks[key] = {
                self.position(number, clip)
                for number, clip in media(stream, entry.origin, self.client.stack)
            }
        return self.banks[key]

    def positions(self, paths):
        result = set()
        for path in paths:
            if path.lower().endswith((".bnk", ".wpk")) and not EVENT_BANK.fullmatch(
                path
            ):
                result.update(self.bank(path))
        if not result:
            raise error("media_index_missing")
        return result

    def skin(self, alias, number):
        _, units = read_units(self.client, skin_path(alias, number))
        return self.positions(p for unit in units for p in unit.bank_path)

    def classic_difference(self, selected, alias, skins, preferred=()):
        """先看原皮和同序号，已有同位置证据覆盖全部选择时无需遍历后续款式。"""
        ordinary = set()
        for number in dict.fromkeys([0, *preferred, *skins]):
            if number in skins:
                ordinary.update(self.skin(alias, number))
                if selected <= ordinary:
                    return set()
        return self.difference(selected, ordinary)

    def digest(self, key):
        if key in self.unavailable:
            self.client.check_active()
            raise error("unavailable", **self.unavailable[key])
        if key not in self.digests:
            try:
                self.digests[key] = sha256(self.clips[key].read()).digest()
            except ValueError as exc:
                self.client.check_active()
                if known_error_code(exc) == "unavailable":
                    self.unavailable[key] = exc.error_params
                raise
        return self.digests[key]

    def prefetch(self, keys):
        """合并本次必须比对的原件范围。逐件摘要仍用容器读取器核实。"""
        ranges = defaultdict(list)
        for key in keys:
            # 该批包含已知失败项，交由逐件读取保留之前可用的位置及原诊断。
            if key in self.unavailable:
                return
            if key not in self.digests and (span := self.clips[key].span):
                ranges[key[0]].append((span.start, span.length))
        if ranges:
            for path in self.client.files:
                if (
                    isinstance(path, GamePath)
                    and len(group := ranges.get(str(path), ())) > 1
                ):
                    path.prefetch(group)

    def difference(self, selected, reference):
        """只剔除比对范围已经包含的原件，选中范围内的同内容位置各自保留。"""
        extra = selected - reference
        if not extra:
            return extra
        by_length = defaultdict(list)
        for key in reference:
            by_length[key[-1]].append(key)
        return {
            key
            for key in extra
            if not any(
                self.digest(key) == self.digest(other)
                for other in by_length.get(key[-1], ())
            )
        }


def exclusive_pairs(args, client, row, pairs, catalog):
    """经典以普通版所有款式为基准，普通款式只排除原皮和自身主款共用的内容。"""
    if not args.champion or not any("lobby" not in clip.location for _, clip in pairs):
        return pairs
    catalog = catalog or Catalog.for_source(client, args.client.resolve(), args.locale)
    client.stamps.update(catalog.archives.stamps)
    hero = row.get("champion") or catalog.find(args.champion)
    prime = hero.get("prime_alias")
    alias = prime or hero["alias"]
    skins = catalog.skins(catalog.find(alias) if prime else hero)
    index = MediaIndex(client)
    selected = defaultdict(set)
    positions = []
    for number, clip in pairs:
        if "lobby" in clip.location:
            positions.append(None)
            continue
        key = index.position(number, clip)
        positions.append(key)
        if prime:
            selected[None].add(key)
        else:
            for skin in clip.location.get("skins", args.skin_ids):
                selected[skin].add(key)

    if prime:
        keep = index.classic_difference(selected[None], alias, skins, args.skin_ids)
    else:
        keep = selected.pop(0, set())
        parents = {}
        for number, keys in selected.items():
            inherited = set()
            skin = skins[number]
            # GAME 只能核实原皮。不推断主款与炫彩的关系，仍按原件和原皮比较。
            while skin.number:
                skin = skins[skin.parent % 1000 if skin.parent is not None else 0]
                if skin.number not in parents:
                    parents[skin.number] = index.skin(alias, skin.number)
                inherited.update(parents[skin.number])
            keep.update(index.difference(keys, inherited))
    return [
        pair
        for pair, key in zip(pairs, positions, strict=True)
        if key is None or key in keep
    ]
