"""按实际取用的位置增量保留原件。内容池与固定版本共享，动态索引不参与版本核对。"""

import json
import sqlite3
from collections import defaultdict
from contextlib import ExitStack, closing
from pathlib import Path
from threading import Lock

from ..lookup.catalog import Catalog
from ..lookup.resources import Client
from .collection import link_events, record_of, scope_of, target_name
from .library import Objects, directory, encode, fingerprint, read_json, store, versions
from .paths import ensure_root, layout

_INDEX = "media.sqlite3"
_initialize = Lock()


def is_automatic(folder):
    return folder.parent.name == "versions" and folder.name.startswith("auto-")


def _connect(folder, *, write=False):
    path = directory(folder) / _INDEX
    if path.is_symlink():
        raise ValueError(f"媒体库索引不能是链接 {path}")
    mode = "rwc" if write else "ro"
    return sqlite3.connect(f"{path.as_uri()}?mode={mode}", uri=True, timeout=15)


def _header(folder):
    versions(folder.parents[1])
    return read_json(directory(folder) / "automatic.json")


def summary(folder):
    info = _header(folder)
    if not (folder / _INDEX).is_file():
        return None
    with closing(_connect(folder)) as db:
        targets = {
            n: json.loads(s)
            for n, s in db.execute("SELECT name, scope FROM targets WHERE revision>0")
        }
    if not targets:
        return None
    return {**info, "targets": targets}


def _target(db, name):
    rows = db.execute(
        "SELECT name,scope,revision,prime FROM targets WHERE revision>0 AND (? IS NULL OR name=? COLLATE NOCASE)",
        (name, name),
    ).fetchall()
    if len(rows) != 1:
        raise ValueError("请指定已自动保存的英雄或地图")
    return rows[0]


def revision(folder, name):
    with closing(_connect(folder)) as db:
        target, scope, revision, prime = _target(db, name)
        return fingerprint(
            encode([_header(folder), target, json.loads(scope), revision, prime])
        )


def _events(rows):
    # 分次选过一款和多款时，先还原各皮肤实际保存的位置，再合并结果相同的声明。
    groups = {}
    for number, source, body in rows:
        event = json.loads(body)
        skins = event.pop("skins", [None])
        targets = groups.setdefault(encode(event), defaultdict(set))
        for skin in skins:
            targets[skin].add((number, source))
    for body, targets in groups.items():
        identical = defaultdict(list)
        for skin, pairs in targets.items():
            identical[tuple(sorted(pairs))].append(skin)
        for pairs, skins in identical.items():
            event = dict(json.loads(body), targets=list(pairs))
            if skins != [None]:
                event["skins"] = sorted(skins)
            yield event


def manifest(folder, name):
    info = _header(folder)
    items = []
    with closing(_connect(folder)) as db:
        db.execute("BEGIN")
        name, scope, _, prime = _target(db, name)
        for raw in db.execute(
            "SELECT item FROM media WHERE name=? ORDER BY number, source", (name,)
        ):
            item = json.loads(raw[0])
            item.pop("indexed", None)
            items.append(item)
        events = list(
            _events(
                db.execute(
                    "SELECT number,source,event FROM links WHERE name=? ORDER BY number,source",
                    (name,),
                )
            )
        )
    saved = json.loads(scope)
    if saved.get("lobby"):
        # 大厅属于英雄，在已有的对局皮肤中都可访问，不能用试听时的默认编号凭空增加原皮。
        skins = sorted({n for i in items if not i.get("lobby") for n in i["skins"]})
        saved.pop("skins", None)
        if skins:
            saved["skins"] = skins
        for item in items:
            if item.get("lobby"):
                item.pop("skins", None)
                if skins:
                    item["skins"] = skins
    if names := saved.get("skin_names"):
        saved["skin_names"] = {
            str(n): names[str(n)] for n in saved.get("skins", ()) if str(n) in names
        }
    return {
        "format": 3,
        "versions": info["versions"],
        "scope": saved,
        "prime_alias": prime,
        "items": items,
        "events": events,
    }


def _union(scope, other):
    if "skins" in other:
        scope["skins"] = sorted(set(scope.get("skins", ())).union(other["skins"]))
    if other.get("lobby") and "id" not in scope:
        scope["lobby"] = True


def labels_for(options, locale):
    """仅首次记录目标时从同一客户端取展示名。缺少名单仍能按内部名和编号使用。"""
    if not options.champion and options.map is None:
        return {}
    try:
        with ExitStack() as stack:
            client = Client(stack)
            catalog = Catalog(client, options.client.resolve(), locale)
            if options.champion:
                hero = catalog.find(options.champion)
                labels = {
                    "hero": hero,
                    "skin_names": {
                        str(n): s.name for n, s in catalog.skins(hero).items()
                    },
                }
            else:
                labels = {
                    "map_name": next(
                        (
                            m["name"]
                            for m in catalog.read("maps")
                            if m["id"] == options.map
                        ),
                        None,
                    )
                }
            client.check()
            return labels
    except OSError, EOFError, KeyError, ValueError, RuntimeError:
        return {}


class Originals:
    """每个目标一次打开。原件先独占发布，短事务再登记位置及其可离线查询的事件。"""

    def __init__(self, options, client, result, pairs, relations):
        self.client = client
        self.stats = result["originals"] = {"added": 0, "reused": 0}
        scope = scope_of(options, result)
        self.name = target_name(scope).lower()
        self.prime = result.get("champion", {}).get("prime_alias")
        self.skins = list(options.skin_ids) if options.champion else []
        scope.update(skin=None, ids=[], category=None, event=None, source=None)
        for key in ("all_skins", "skins", "lobby"):
            scope.pop(key, None)
        self.full = not (options.category or options.event)
        self.pairs, self.relations = pairs, relations
        self.links = None
        self.pending = []
        paths = layout()
        ensure_root(paths)
        root = Path(paths["library"])
        with _initialize:
            base = versions(root, create=True)
        self.objects = Objects(root / "objects", write=True)
        source = options.client.resolve()
        info = {
            "versions": result["versions"],
            "locale": result["locale"],
            "client": str(source),
        }
        # 同版热修复也可能换掉某个 WAD。保留旧索引，绝不按相同 ID 猜测原件。
        game = source / "Game"
        stamps = {
            str(p): s
            for p, s in client.stamps.items()
            if p.is_relative_to(game) or p == source
        }
        identity = fingerprint(encode(stamps))
        key = fingerprint(encode(info))[:24]
        for suffix in ("", "-" + identity[:24]):
            folder = directory(base / ("auto-" + key + suffix), create=True)
            store(folder / "automatic.json", encode(info), client.check)
            db = client.stack.enter_context(closing(_connect(folder, write=True)))
            with db:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS targets(name TEXT PRIMARY KEY, scope BLOB, origin TEXT, revision INTEGER, prime TEXT)"
                )
                db.execute(
                    "CREATE TABLE IF NOT EXISTS media(name TEXT, number INTEGER, source TEXT, item BLOB, origin TEXT, PRIMARY KEY(name,number,source))"
                )
                db.execute(
                    "CREATE TABLE IF NOT EXISTS links(name TEXT, number INTEGER, source TEXT, event BLOB, PRIMARY KEY(name,number,source,event)) WITHOUT ROWID"
                )
                if not db.execute(
                    "SELECT 1 FROM targets WHERE name=?", (self.name,)
                ).fetchone():
                    scope.update(labels_for(options, result["locale"]))
                    db.execute(
                        "INSERT OR IGNORE INTO targets VALUES (?,?,?,0,?)",
                        (self.name, encode(scope), identity, self.prime),
                    )
                origin = db.execute(
                    "SELECT origin FROM targets WHERE name=?", (self.name,)
                ).fetchone()[0]
            if origin == identity:
                self.db = db
                self.stats["version"] = str(folder)
                break
        else:
            raise ValueError("无法确认自动媒体库的来源版本")
        self.inputs = {
            p.name.casefold(): fingerprint(encode(s)) for p, s in client.stamps.items()
        }
        client.stack.callback(self.flush)

    def read(self, number, clip):
        item = record_of(number, clip)
        if "recovery_issue" in item:
            return clip.read()
        if item.get("lobby"):
            item.pop("skins", None)
        elif self.skins:
            item.setdefault("skins", self.skins)
        # 完整范围已核实的皮肤无需为相同位置再次遍历事件图。限定事件的查询不能作为完整记录。
        members = set(item.get("skins", [-1]))
        item["indexed"] = sorted(members) if self.full or item.get("lobby") else []
        source = item["source"]
        origin = self.inputs.get(item.get("wad", item["path"]).casefold())
        key = (self.name, number, source)
        row = self.db.execute(
            "SELECT item,origin FROM media WHERE name=? AND number=? AND source=?", key
        ).fetchone()
        data = None
        if row:
            old = json.loads(row[0])
            if origin != row[1] or item["bytes"] != old["bytes"]:
                raise ValueError("媒体库记录的物理来源已变化，请核对客户端版本")
            try:
                data = self.objects.read(old)
            except FileNotFoundError:
                pass
            else:
                item["sha256"] = old["sha256"]
                self.stats["reused"] += 1
                if members.issubset(old.get("indexed", ())):
                    return data
        if data is None:
            data = clip.read()
            item["sha256"] = fingerprint(data)
            self.client.check()
            path = self.objects.path(item["sha256"], lobby=bool(item.get("lobby")))
            if path.is_symlink():
                raise ValueError(f"媒体库原件不能是链接 {path}")
            created = store(path, data, self.client.check)
            self.stats["added" if created else "reused"] += 1
        if self.links is None:
            links = defaultdict(list)
            for event in link_events(self.relations, self.pairs):
                targets = event.pop("targets")
                if not targets:
                    continue
                if self.skins:
                    event.setdefault("skins", self.skins)
                body = encode(event)
                for pair in targets:
                    links[pair].append(body)
            self.links = links
        self.pending.append((key, item, origin, self.links[number, source]))
        if len(self.pending) >= 128 or len(self.pairs) == 1:
            self.flush()
        return data

    def flush(self):
        if not self.pending:
            return
        db = self.db
        self.client.check()
        with db:
            db.execute("BEGIN IMMEDIATE")
            scope = json.loads(
                db.execute(
                    "SELECT scope FROM targets WHERE name=?", (self.name,)
                ).fetchone()[0]
            )
            before = db.total_changes
            for key, item, origin, events in self.pending:
                row = db.execute(
                    "SELECT item FROM media WHERE name=? AND number=? AND source=?", key
                ).fetchone()
                if row:
                    old = json.loads(row[0])
                    if old["sha256"] != item["sha256"]:
                        raise ValueError("相同来源的原件内容不一致，已保留旧记录")
                    _union(item, old)
                    item["indexed"] = sorted(
                        set(item["indexed"]).union(old.get("indexed", ()))
                    )
                if not row or row[0] != encode(item):
                    db.execute(
                        "INSERT OR REPLACE INTO media VALUES (?,?,?,?,?)",
                        (*key, encode(item), origin),
                    )
                db.executemany(
                    "INSERT OR IGNORE INTO links VALUES (?,?,?,?)",
                    ((*key, body) for body in events),
                )
                _union(scope, item)
            if before != db.total_changes:
                db.execute(
                    "UPDATE targets SET scope=?, revision=revision+1 WHERE name=?",
                    (encode(scope), self.name),
                )
        self.pending.clear()
