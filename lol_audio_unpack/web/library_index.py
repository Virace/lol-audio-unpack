"""在单个自动保存版本的只读快照内筛选位置、解析事件和还原试听信息。"""

import json
import re
import sqlite3
from array import array
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from heapq import merge
from itertools import batched, chain, islice
from pathlib import Path

from ..app import automatic
from ..app.layout import media_kind, patch_version
from ..app.library import encode, fingerprint
from ..lookup.labels import classify
from ..lookup.resources import identity
from .cache import Recent
from .interactions import CHAMPION_GROUPS, MAP_GROUPS
from .sources import build_label, edition_label, hero_entry, map_label

# 限制单次查询的参数个数和待解析的事件正文，避免全选时把整库关系留在内存。
BATCH_SIZE = 256
_HERO_WORDS = json.loads(Path(__file__).with_name("hero_keywords.json").read_bytes())
_HERO_ALIASES = json.loads(Path(__file__).with_name("search_terms.json").read_bytes())[
    "heroes"
]
MEDIA_TYPES = {"VO": "语音", "SFX": "音效", "MUS": "音乐", "other": "其他"}
INDEX_ERRORS = (OSError, ValueError, KeyError, TypeError, AttributeError, sqlite3.Error)
# 翻页和切换对象只复用关键词命中的行号。保留至多 8 MiB，索引或目标变化即失效。
_hits = Recent(
    8,
    bytes_limit=8 * 1024 * 1024,
    weight=lambda hits: sum(ids.itemsize * len(ids) for ids in hits.values()),
)
_saved_skins = Recent(256)


@lru_cache(maxsize=4096)
def _label(name, category, alias):
    hint = classify(name, category, alias)
    groups = CHAMPION_GROUPS if alias else MAP_GROUPS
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


@dataclass(slots=True)
class Record:
    """rowid 仅在同一版索引未变时有效，导出始终使用目标名、编号和原始路径。"""

    rowid: int
    name: str
    item: dict
    asset_origin: str | None


def _event_pairs(rows):
    seen = set()
    for raw in rows:
        event = json.loads(raw)
        pair = event["name"], event["category"]
        if pair not in seen:
            seen.add(pair)
            yield pair


def _target_entry(scope, builds):
    if scope["map"] is not None:
        return {
            "id": f"map:{scope['map']}",
            "group": "map",
            "number": scope["map"],
            "name": map_label(scope["map"], scope.get("map_name")),
        }
    if hero := scope.get("hero"):
        return hero_entry(hero, builds)
    return {"id": scope["champion"], "name": scope["champion"], "group": "champion"}


class Edition:
    def __init__(self, folder, stack):
        self.id = folder.name
        info, self.db = stack.enter_context(automatic.open_index(folder))
        self.info = info
        self.path = folder
        builds = info["versions"]
        self.locale = info["locale"] or "通用"
        self.client = info["client"]
        build = build_label(builds)
        self.order = tuple(map(int, re.findall(r"\d+", build)))
        self.label = " · ".join((edition_label(builds), build, self.locale))
        # 短版本仅用于筛选，同一地区和语言内的各次修订仍独立读取。
        self.patch = None
        if re.fullmatch(r"\d+\.\d+(?:\.\d+)*", build):
            self.patch = " · ".join(
                (edition_label(builds), patch_version(build), self.locale)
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
            entry = _target_entry(scope, builds)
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

    def event_rows(self, ids):
        """按批次预取关联，保留原索引的事件顺序，供同分时稳定选出首选事件。"""
        links = defaultdict(list)
        ids = tuple(ids)
        if ids:
            params = ",".join("?" for _ in ids)
            for rowid, raw in self.db.execute(
                "SELECT media.rowid, links.event FROM media "
                "JOIN links USING(name,number,source) "
                f"WHERE media.rowid IN ({params}) ORDER BY media.rowid, links.event",
                ids,
            ):
                links[rowid].append(raw)
        return links

    def _match_events(self, name, pending, rows):
        for event, category in _event_pairs(rows):
            _, tag, _, words = _label(event, category, self.aliases[name])
            if self.tag and tag != self.tag:
                continue
            pending = [term for term in pending if term not in words]
            if not pending:
                return True
        return False

    def _match_batch(self, rows):
        # 先排除类型和皮肤不符的位置。只有媒体本身解释不了的词才需要查事件。
        candidates = {}
        pending = {}
        for name, number, raw, rowid in rows:
            terms = self.terms[name]
            if not terms and not self.kind and not self.tag and not self.skins:
                candidates[rowid] = name
                continue
            item = json.loads(raw)
            kind = media_kind(item)
            if self.kind and kind != self.kind:
                continue
            if self.skins and self.skins.isdisjoint(item.get("skins", ())):
                continue
            candidates[rowid] = name
            if not terms and not self.tag:
                continue
            text = " ".join(
                [
                    str(number),
                    item["source"],
                    item.get("title", ""),
                    kind,
                    MEDIA_TYPES[kind],
                    *_skins(self.scopes[name], item),
                ]
            ).casefold()
            missing = [term for term in terms if term not in text]
            if missing or (self.tag and not (self.tag == "大厅" and item.get("lobby"))):
                pending[rowid] = missing
        links = self.event_rows(pending)
        for rowid, name in candidates.items():
            if rowid not in pending or self._match_events(
                name, pending[rowid], links[rowid]
            ):
                yield name, rowid

    def filter(self, query, names, members):
        search, kind, tag, skins = query.search, query.kind, query.tag, query.skins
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
            skins,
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
            for batch in batched(rows, BATCH_SIZE):
                for name, rowid in self._match_batch(batch):
                    found[name].append(rowid)
            self.hits = dict(found)
            _hits.put(key, self.hits)
        return {name: len(ids) for name, ids in self.hits.items()}

    def _records(self, targets, recent, offset, limit):
        sql = "SELECT rowid,name,number,source,item,origin FROM media"
        if self.hits is not None:
            rows = [self.hits[n] for n in sorted(targets or self.hits)]
            ids = merge(*rows, reverse=True) if recent else chain.from_iterable(rows)
            stop = None if limit is None else offset + limit
            for batch in batched(islice(ids, offset, stop), BATCH_SIZE):
                params = ",".join("?" for _ in batch)
                result = self.db.execute(f"{sql} WHERE rowid IN ({params})", batch)
                # IN 不保证结果顺序，恢复筛选时的排列后再切页或合并多个版本。
                by_id = {row[0]: row for row in result}
                for rowid in batch:
                    yield by_id[rowid]
            return
        where = (
            " WHERE name IN (" + ",".join("?" for _ in targets) + ")" if targets else ""
        )
        params = (*targets, -1 if limit is None else limit, offset)
        # 新位置顺序追加，补充同一位置的归属不改变 rowid。旧记录只能还原各库内的顺序。
        order = "rowid DESC" if recent else "name,number,source"
        yield from self.db.execute(
            f"{sql}{where} ORDER BY {order} LIMIT ? OFFSET ?", params
        )

    def rows(self, targets, recent, offset, warnings, *, limit=None):
        try:
            records = self._records(targets, recent, offset, limit)
            for rowid, name, number, source, raw, asset in records:
                item = json.loads(raw)
                if (
                    item["id"] != number
                    or item["source"] != source
                    or name not in self.scopes
                ):
                    raise ValueError("媒体库索引与原件位置不符")
                if type(item.get("saved_at", 0)) is not int:
                    raise ValueError("入库时间无效")
                yield self, Record(rowid, name, item, asset)
        except INDEX_ERRORS as exc:
            warnings.append(f"{self.label} 未能完整读取，{exc}")

    def scope(self, name):
        meta = self.scopes[name]
        scope = {"library": self.id, "client": self.client, "locale": self.locale}
        if meta["map"] is not None:
            scope["map"] = meta["map"]
        else:
            scope["champion"] = meta.get("hero", {}).get("alias") or meta["champion"]
        return scope

    def events(self, name, links):
        events = list(_event_pairs(links))
        # 同一位置可以对应多个事件。导出建议名和列表优先显示实际命中的那个。
        terms = self.terms.get(name, ())
        if (terms or self.tag) and len(events) > 1:

            def score(event):
                _, tag, _, words = _label(*event, self.aliases[name])
                return tag == self.tag, sum(word in words for word in terms)

            events.sort(key=score, reverse=True)
        return events

    def track(self, record, links):
        name, item = record.name, record.item
        meta = self.scopes[name]
        number, source = item["id"], item["source"]
        skins = _skins(meta, item)
        skin = "、".join(skins) if len(skins) < 3 else f"{skins[0]}等 {len(skins)} 款"
        owner = " · ".join(filter(None, [self.labels[name], skin]))
        events = [
            {"name": event, "category": category}
            for event, category in self.events(name, links)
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
            "title": item.get("title") or MEDIA_TYPES[kind],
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
            asset = record.asset_origin
            if not asset:
                return track
        else:
            asset = None
        track["origin"] = automatic.saved_origin(
            self.info, self.identities[name], asset
        )
        return track
