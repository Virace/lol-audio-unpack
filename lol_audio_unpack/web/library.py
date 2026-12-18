"""按已保存的版本、对象和位置浏览自动库。全程不打开游戏客户端。"""

import json
import re
import sqlite3
from array import array
from collections import Counter, defaultdict
from contextlib import ExitStack, closing
from functools import lru_cache
from heapq import merge
from itertools import chain, islice
from pathlib import Path

from ..app import automatic
from ..app.layout import media_kind, patch_version
from ..app.library import encode, fingerprint, versions
from ..app.paths import layout
from ..lookup.labels import classify
from ..lookup.resources import identity
from .cache import Recent
from .interactions import _CHAMPION_GROUPS, _MAP_GROUPS
from .sources import _build, _edition, _hero, map_label

PAGE = 100
_HERO_WORDS = json.loads(Path(__file__).with_name("hero_keywords.json").read_bytes())
_HERO_ALIASES = json.loads(Path(__file__).with_name("search_terms.json").read_bytes())[
    "heroes"
]
_TYPES = {"VO": "语音", "SFX": "音效", "MUS": "音乐", "other": "其他"}
_ERRORS = (OSError, ValueError, KeyError, TypeError, AttributeError, sqlite3.Error)
# 翻页和切换对象只复用关键词命中的行号。保留至多 8 MiB，索引或目标变化即失效。
_hits = Recent(
    8,
    bytes_limit=8 * 1024 * 1024,
    weight=lambda hits: sum(ids.itemsize * len(ids) for ids in hits.values()),
)
_saved_skins = Recent(256)


def _folders():
    root = Path(layout()["library"])
    if not (root / "library.json").is_file():
        return []
    return sorted(versions(root).glob("auto-*"))


def usage():
    """只统计自动版本引用的原件长度，不计清单、文件系统开销和基线独有原件。"""
    lengths = {}
    warnings = []
    for folder in _folders():
        try:
            with automatic.open_index(folder) as (_, db):
                # 同一内容可能横跨版本和对象。读取索引即可，逐个打开文件留给实际取用。
                for digest, size, lobby in db.execute(
                    "SELECT json_extract(CAST(item AS TEXT),'$.sha256'), "
                    "json_extract(CAST(item AS TEXT),'$.bytes'), "
                    "json_extract(CAST(item AS TEXT),'$.lobby') FROM media"
                ):
                    key = bytes.fromhex(digest) + bytes([bool(lobby)])
                    if len(key) != 33 or not isinstance(size, int) or size <= 0:
                        raise ValueError("原件摘要或大小无效")
                    if lengths.setdefault(key, size) != size:
                        raise ValueError("相同摘要登记的原件大小不一致")
        except _ERRORS as exc:
            warnings.append(f"{folder.name} 未能完整统计，{exc}")
    return {"bytes": sum(lengths.values()), "count": len(lengths), "warnings": warnings}


@lru_cache(maxsize=4096)
def _label(name, category, alias):
    hint = classify(name, category, alias)
    groups = _CHAMPION_GROUPS if alias else _MAP_GROUPS
    group = next((g for g, tags in groups.items() if hint.tag in tags), "其他")
    title = {"P": "被动技能", "R": "R 技能 · 大招", "其他": category}.get(
        hint.tag, hint.tag + " 技能" if hint.tag in ("Q", "W", "E") else hint.tag
    )
    label = " · ".join(filter(None, (title, hint.detail)))
    synonym = {"R": "终极技能", "P": "passive"}.get(hint.tag, "")
    slot = hint.tag + "技能" if hint.tag in ("P", "Q", "W", "E", "R") else ""
    terms = f"{name} {category} {group} {hint.tag} {slot} {label} {synonym}".casefold()
    return group, hint.tag, label, terms


def _skins(scope, item):
    if item.get("lobby"):
        return ["大厅"]
    names = scope.get("skin_names", {})
    return [
        names.get(str(n)) or f"皮肤 {n}" if n else "原皮肤"
        for n in item.get("skins", ())
    ]


class _Edition:
    def __init__(self, folder, stack):
        self.id = folder.name
        info, self.db = stack.enter_context(automatic.open_index(folder))
        self.info = info
        self.path = folder
        builds = info["versions"]
        self.locale = info["locale"] or "通用"
        self.client = info["client"]
        build = _build(builds)
        self.order = tuple(map(int, re.findall(r"\d+", build)))
        self.label = " · ".join((_edition(builds), build, self.locale))
        # 短版本仅用于筛选，同一地区和语言内的各次修订仍独立读取。
        self.patch = None
        if re.fullmatch(r"\d+\.\d+(?:\.\d+)*", build):
            self.patch = " · ".join(
                (_edition(builds), patch_version(build), self.locale)
            )
        self.labels = {}
        self.entries = {}
        self.scopes = {}
        self.aliases = {}
        self.primes = {}
        self.counts = {}
        self.words = {}
        self.revisions = {}
        self.identities = {}
        for name, raw, prime, revision, origin, count in self.db.execute(
            "SELECT name,scope,prime,revision,origin,(SELECT count(*) FROM media WHERE name=t.name) "
            "FROM targets t WHERE revision>0"
        ):
            scope = json.loads(raw)
            hero = scope.get("hero")
            if scope["map"] is not None:
                label = map_label(scope["map"], scope.get("map_name"))
                entry = {
                    "id": f"map:{scope['map']}",
                    "group": "map",
                    "number": scope["map"],
                    "name": label,
                }
            else:
                entry = (
                    _hero(hero, builds)
                    if hero
                    else {
                        "id": scope["champion"],
                        "name": scope["champion"],
                        "group": "champion",
                    }
                )
                label = entry["name"]
            self.entries[name] = entry
            self.labels[name] = label
            self.scopes[name] = scope
            self.aliases[name] = prime or scope["champion"]
            if prime:
                self.primes[name] = prime.casefold()
            # 别名只补充检索词。经典目标优先采用该版本入库时核实的原英雄。
            alias = (self.aliases[name] or "").casefold()
            key = _HERO_WORDS["classic"].get(alias, alias)
            self.counts[name] = count
            self.revisions[name] = revision
            self.identities[name] = origin
            self.words[name] = " ".join(
                [
                    name,
                    label,
                    (hero or {}).get("name", ""),
                    (hero or {}).get("description", ""),
                    _HERO_WORDS["keywords"].get(key, ""),
                    *_HERO_ALIASES.get(key, ()),
                ]
            ).casefold()

    def saved_skins(self, name):
        # 皮肤名表覆盖整个客户端，只列出至少有一份原件的款式。
        key = (
            self.path,
            identity((self.path / "media.sqlite3").stat()),
            name,
            self.revisions[name],
        )
        numbers = _saved_skins.get(key)
        if numbers is None:
            numbers = sorted(
                {
                    n
                    for (raw,) in self.db.execute(
                        "SELECT item FROM media WHERE name=?", (name,)
                    )
                    for n in json.loads(raw).get("skins", ())
                    if type(n) is int
                }
            )
            _saved_skins.put(key, numbers)
        names = self.scopes[name].get("skin_names", {})
        return {n: names.get(str(n)) or f"皮肤 {n}" if n else "原皮肤" for n in numbers}

    def _events(self, name, number, source):
        seen = set()
        for (raw,) in self.db.execute(
            "SELECT event FROM links WHERE name=? AND number=? AND source=?",
            (name, number, source),
        ):
            event = json.loads(raw)
            pair = event["name"], event["category"]
            if pair not in seen:
                seen.add(pair)
                yield pair

    def _matches(self, name, number, raw):
        terms = self.terms[name]
        if not terms and not self.kind and not self.tag and not self.skins:
            return True
        item = json.loads(raw)
        kind = media_kind(item)
        if self.kind and kind != self.kind:
            return False
        if self.skins and self.skins.isdisjoint(item.get("skins", ())):
            return False
        if not terms and not self.tag:
            return True
        text = " ".join(
            [
                str(number),
                item["source"],
                item.get("title", ""),
                kind,
                _TYPES[kind],
                *_skins(self.scopes[name], item),
            ]
        ).casefold()
        pending = [term for term in terms if term not in text]
        if not pending and (not self.tag or (self.tag == "大厅" and item.get("lobby"))):
            return True
        for event, category in self._events(name, number, item["source"]):
            _, tag, _, words = _label(event, category, self.aliases[name])
            if self.tag and tag != self.tag:
                continue
            pending = [term for term in pending if term not in words]
            if not pending:
                return True
        return False

    def filter(self, search, names, kind, tag, skins, members):
        self.hits = None
        self.terms = {}
        self.kind, self.tag, self.skins = kind, tag, set(skins)
        if not (search or kind or tag or skins):
            return self.counts
        # 单独的数字是精确编号。混合检索只识别显式 ID，避免误读皮肤编号。
        media_id = re.fullmatch(r"(\d{1,10})", search) or re.search(
            r"(?<!\S)id[:：]\s*(\d{1,10})(?!\S)", search
        )
        words = search.split()
        if media_id:
            words = (search[: media_id.start()] + search[media_id.end() :]).split()
        self.terms = {
            name: [
                word
                for word in words
                if word not in self.label.casefold() and word not in names[name]
            ]
            for name in self.labels
        }
        key = (
            self.path,
            identity((self.path / "media.sqlite3").stat()),
            tuple((k, rev, tuple(self.terms[k])) for k, rev in self.revisions.items()),
            search,
            kind,
            tag,
            tuple(skins),
            tuple(members),
        )
        self.hits = _hits.get(key)
        if self.hits is None:
            found = defaultdict(lambda: array("q"))
            sql = "SELECT name,number,item,rowid FROM media"
            params = ()
            if members:
                sql += " WHERE name IN (" + ",".join("?" for _ in members) + ")"
                params = tuple(members)
            if media_id:
                sql += (" AND" if members else " WHERE") + " number=?"
                params += (int(media_id[1]),)
            rows = self.db.execute(sql + " ORDER BY rowid DESC", params)
            for name, number, raw, row in rows:
                if self._matches(name, number, raw):
                    found[name].append(row)
            self.hits = dict(found)
            _hits.put(key, self.hits)
        return {name: len(ids) for name, ids in self.hits.items()}

    def _records(self, targets, recent, offset):
        if self.hits is not None:
            rows = [self.hits[n] for n in sorted(targets or self.hits)]
            ids = merge(*rows, reverse=True) if recent else chain.from_iterable(rows)
            for row in islice(ids, offset, None):
                yield self.db.execute(
                    "SELECT name,number,source,item FROM media WHERE rowid=?", (row,)
                ).fetchone()
            return
        where = (
            " WHERE name IN (" + ",".join("?" for _ in targets) + ")" if targets else ""
        )
        params = (*targets, offset)
        # 新位置顺序追加，补充同一位置的归属不改变 rowid。旧记录只能还原各库内的顺序。
        order = "rowid DESC" if recent else "name,number,source"
        yield from self.db.execute(
            f"SELECT name,number,source,item FROM media{where} ORDER BY {order} LIMIT -1 OFFSET ?",
            params,
        )

    def rows(self, targets, recent, offset, warnings):
        try:
            for name, number, source, raw in self._records(targets, recent, offset):
                item = json.loads(raw)
                if (
                    item["id"] != number
                    or item["source"] != source
                    or name not in self.scopes
                ):
                    raise ValueError("媒体库索引与原件位置不符")
                if type(item.get("saved_at", 0)) is not int:
                    raise ValueError("入库时间无效")
                yield self, name, item
        except _ERRORS as exc:
            warnings.append(f"{self.label} 未能完整读取，{exc}")

    def scope(self, name):
        meta = self.scopes[name]
        scope = {"library": self.id, "client": self.client, "locale": self.locale}
        if meta["map"] is not None:
            scope["map"] = meta["map"]
        else:
            scope["champion"] = meta.get("hero", {}).get("alias") or meta["champion"]
        return scope

    def events(self, name, number, source):
        events = list(self._events(name, number, source))
        # 同一位置可以对应多个事件。导出建议名和列表优先显示实际命中的那个。
        terms = self.terms.get(name, ())
        if (terms or self.tag) and len(events) > 1:

            def score(event):
                _, tag, _, words = _label(*event, self.aliases[name])
                return tag == self.tag, sum(word in words for word in terms)

            events.sort(key=score, reverse=True)
        return events

    def track(self, name, item):
        meta = self.scopes[name]
        number, source = item["id"], item["source"]
        skins = _skins(meta, item)
        skin = "、".join(skins) if len(skins) < 3 else f"{skins[0]}等 {len(skins)} 款"
        owner = " · ".join(filter(None, [self.labels[name], skin]))
        events = [
            {"name": event, "category": category}
            for event, category in self.events(name, number, source)
        ]
        kind = media_kind(item)
        track = {
            "key": fingerprint(encode([self.id, name, number, source])),
            "stamp": self.id,
            "scope": self.scope(name),
            "target": name,
            "version": self.label,
            "object": self.labels[name],
            "owner": owner,
            "context": f"{self.label} · {owner}",
            "id": number,
            "source": source,
            "bytes": item["bytes"],
            "saved_at": item.get("saved_at"),
            "events": events,
            "type": kind,
            "title": item.get("title") or _TYPES[kind],
        }
        if events:
            event = events[0]
            group, tag, label, _ = _label(
                event["name"], event["category"], self.aliases[name]
            )
            track.update(
                event=label,
                preferred=event["name"],
                category=event["category"],
                group=group,
                tag=tag,
            )
        if item.get("lobby"):
            track.update(lobby=item["lobby"], asset_id=item["asset_id"], event="大厅")
            (asset,) = self.db.execute(
                "SELECT origin FROM media WHERE name=? AND number=? AND source=?",
                (name, number, source),
            ).fetchone()
            if not asset:
                return track
        else:
            asset = None
        track["origin"] = automatic.saved_origin(
            self.info, self.identities[name], asset
        )
        return track


def _selection(groups):
    """跨页只传递导出所需的准确位置和首选事件，省掉详情与重复路径。"""
    result = []
    for edition, _, members in groups:
        batches = {}
        for _, name, item in edition.rows(members, False, 0, []):
            number, source = item["id"], item["source"]
            if name not in batches:
                batches[name] = {
                    "scope": edition.scope(name),
                    "sources": defaultdict(list),
                }
            events = edition.events(name, number, source)
            batches[name]["sources"][source].append(
                [number, events[0][0] if events else None]
            )
        result.extend(batches.values())
    return result


def unpack_selection(groups):
    """还原批次时保留版本、目标、原始路径和事件名，不凭行号重新猜定位。"""
    items = []
    for scope, source, numbers, events, *stamps in groups:
        if (
            not isinstance(scope, dict)
            or not scope.get("library")
            or not isinstance(source, str)
        ):
            raise ValueError("请选择媒体库中有效的来源")
        stamp = stamps[0] if stamps else scope["library"]
        if len(stamps) > 1 or not isinstance(stamp, str) or not stamp:
            raise ValueError("请选择媒体库中有效的查询凭据")
        for number, index in numbers:
            if type(index) is not int or not 0 <= index < len(events):
                raise ValueError("媒体库所选事件无效")
            items.append(
                {
                    "scope": scope,
                    "stamp": stamp,
                    "source": source,
                    "id": number,
                    "preferred": events[index],
                }
            )
    return items


def browse(data):
    """跨版本按页展开位置，离线试听与导出仍由实际读取路径核对原件。"""
    page = data.get("page", 0)
    selected, target, search, locale = (
        data.get(k, "") for k in ("version", "target", "search", "locale")
    )
    recent = data.get("recent") is True
    grouped = data.get("group_modes") is True
    mode = data.get("mode", "")
    kind, tag, skins = data.get("type", ""), data.get("tag", ""), data.get("skins", [])
    if (
        type(page) is not int
        or page < 0
        or mode not in ("", "ordinary", "classic", "map")
        or not all(
            isinstance(v, str) for v in (selected, target, search, locale, kind, tag)
        )
        or (kind and kind not in _TYPES)
        or not isinstance(skins, list)
        or any(type(n) is not int for n in skins)
    ):
        raise ValueError("请提供有效的媒体库筛选范围和页码")
    warnings, tracks, versions_list, groups = [], [], [], []
    entries, skin_names = {}, {}
    counts, totals = Counter(), Counter()
    with ExitStack() as stack:
        editions = []
        for folder in _folders():
            try:
                editions.append(_Edition(folder, stack))
            except _ERRORS as exc:
                warnings.append(f"{folder.name} 无法打开，{exc}")
        # 同一英雄的不同资料语言可用已保存的中文名检索，展示和取用仍按各自的原版记录。
        aliases = defaultdict(set)
        for edition in editions:
            for name, words in edition.words.items():
                aliases[name].add(words)
        names = {name: " ".join(words) for name, words in aliases.items()}
        duplicates = Counter(e.label for e in editions)
        for e in sorted(editions, key=lambda entry: entry.order, reverse=True):
            if duplicates[e.label] > 1:
                e.label += " · " + e.id[-6:]
            versions_list.append(
                {
                    "id": e.id,
                    "locale": e.locale,
                    "label": e.label,
                    "patch": e.patch,
                    "count": sum(e.counts.values()),
                }
            )
            if (selected and selected not in (e.id, e.patch)) or (
                locale and locale != e.locale
            ):
                continue
            try:
                # 只聚合目录。分页查询仍保留每版入库时的目标，不按别名猜配对。
                candidates = {}
                for name, n in e.counts.items():
                    group = (
                        "map"
                        if e.scopes[name]["map"] is not None
                        else "classic"
                        if name in e.primes
                        else "ordinary"
                    )
                    if mode and group != mode:
                        continue
                    key = e.primes.get(name, name) if grouped else name
                    totals[key] += n
                    if key not in entries or e.locale == "zh_CN":
                        entry = e.entries.get(key) or e.entries[name]
                        entries[key] = {
                            **entry,
                            "name": entry["name"].removesuffix(" · 经典"),
                        }
                    if target == key and group != "map":
                        for number, label in e.saved_skins(name).items():
                            if number not in skin_names or e.locale == "zh_CN":
                                skin_names[number] = label
                    if not target or key == target:
                        candidates[name] = key
                if not candidates:
                    continue
                matched = e.filter(
                    search.strip().casefold(),
                    names,
                    kind,
                    tag,
                    skins,
                    list(candidates) if target or mode else [],
                )
                members = [name for name in candidates if matched.get(name)]
                for name in members:
                    counts[candidates[name]] += matched[name]
                count = sum(matched[name] for name in members)
                if count:
                    groups.append((e, count, members if target or mode else ()))
            except _ERRORS as exc:
                warnings.append(f"{e.label} 无法查询，{exc}")
        total = counts[target] if target else sum(counts.values())
        if data.get("selection") is True:
            selection = _selection(groups)
            if (
                sum(
                    len(ids) for batch in selection for ids in batch["sources"].values()
                )
                != total
            ):
                raise ValueError("读取结果不完整，请刷新媒体库后重选")
            return {"selection": selection, "total": total, "warnings": warnings}
        pages = (total + PAGE - 1) // PAGE
        page = min(page, max(0, pages - 1))
        offset = page * PAGE

        # 只消费一页时游标可能尚有余行，须在连接关闭前释放。
        def stream(edition, members, skip):
            return stack.enter_context(
                closing(edition.rows(members, recent, skip, warnings))
            )

        if recent and len(groups) > 1:
            rows = merge(
                *(stream(e, members, 0) for e, _, members in groups),
                key=lambda row: row[2].get("saved_at", 0),
                reverse=True,
            )
        else:
            streams = []
            for e, count, members in groups:
                if offset < count:
                    streams.append(stream(e, members, offset))
                offset = max(0, offset - count)
            rows = chain.from_iterable(streams)
        for e, name, item in islice(rows, offset, offset + PAGE):
            try:
                tracks.append(e.track(name, item))
            except _ERRORS as exc:
                warnings.append(
                    f"{e.label} 的 {name} 媒体 {item['id']} 无法读取，{exc}"
                )
        targets = [
            {
                "id": name,
                "label": entries[name]["name"],
                "count": count,
                "entry": entries[name],
            }
            for name, count in sorted(
                (totals if data.get("directory") else counts).items()
            )
            if count
        ]
    return {
        "total": total,
        "page": page,
        "pages": pages,
        "tracks": tracks,
        "versions": versions_list,
        "targets": targets,
        "skins": skin_names,
        "warnings": warnings,
    }
