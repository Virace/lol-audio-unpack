"""按实际取用的位置增量保留原件。内容池与固定版本共享，动态索引不参与版本核对。"""

import json
import re
from collections import defaultdict
from contextlib import closing, contextmanager
from dataclasses import replace
from functools import cache, partial
from pathlib import Path
from threading import Lock
from time import time_ns

from ..lookup.game_files import GamePath
from ..lookup.ranges import prefetch_media
from ..lookup.resources import Clip
from ..messages import error
from . import file_jobs, portraits
from .catalog_labels import labels_for
from .library import (
    Objects,
    directory,
    encode,
    fingerprint,
    read_json,
    store,
    target_choices,
    versions,
)
from .manifest import link_events, record_of, scope_of, target_name
from .paths import ensure_root, layout
from .portable import connect

_INDEX = "media.sqlite3"
_NAME = re.compile(r"auto-[0-9a-f]{24}(?:-[0-9a-f]{24})?")
_initialize = Lock()


def is_automatic(folder):
    return folder.parent.name == "versions" and folder.name.startswith("auto-")


def _connect(folder, *, write=False):
    path = directory(folder) / _INDEX
    if path.is_symlink():
        raise error("library_index_link", path=str(path))
    mode = "rwc" if write else "ro"
    return connect(f"{path.as_uri()}?mode={mode}", uri=True, timeout=15)


def _header(folder):
    versions(folder.parents[1])
    return read_json(directory(folder) / "automatic.json")


@contextmanager
def open_index(folder):
    """只读本版已发布的自动记录，计数和分页共用一次快照。"""
    if not _NAME.fullmatch(folder.name):
        raise error("automatic_version_invalid")
    info = _header(folder)
    if folder.name.split("-")[1] != fingerprint(encode(info))[:24]:
        raise error("automatic_version_mismatch")
    with closing(_connect(folder)) as db:
        db.execute("BEGIN")
        yield info, db


def has_media(folder):
    """选择版本时只检查是否已有提交，不展开其他目标的名称和皮肤。"""
    if not (folder / _INDEX).is_file():
        return False
    with closing(_connect(folder)) as db:
        return (
            db.execute("SELECT 1 FROM targets WHERE revision>0 LIMIT 1").fetchone()
            is not None
        )


def _target(db, name, *, unified=False):
    rows = db.execute(
        "SELECT name,scope,revision,prime FROM targets WHERE revision>0 AND (? IS NULL OR name=? COLLATE NOCASE)",
        (name, name),
    ).fetchall()
    if len(rows) == 1:
        return rows[0]
    params = {}
    if unified:
        # 与读取媒体共用已打开的版本快照，不列尚未发布原件的目标。
        choices = (
            rows
            if name is None
            else db.execute("SELECT name,scope FROM targets WHERE revision>0")
        )
        names = []
        for key, scope, *_ in choices:
            alias = (json.loads(scope).get("hero") or {}).get("alias")
            if isinstance(alias, str) and alias.casefold() == key.casefold():
                key = alias
            names.append(key)
        params["available"] = target_choices(names)
    if name is not None and not rows:
        raise error("automatic_target_unavailable", name=name, **params)
    raise error("automatic_target_required", **params)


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


def manifest(folder, name, *, unified=False):
    items = []
    with open_index(folder) as (info, db):
        name, scope, _, prime = _target(db, name, unified=unified)
        for raw in db.execute(
            "SELECT item FROM media WHERE name=? ORDER BY number, source", (name,)
        ):
            item = json.loads(raw[0])
            item.pop("indexed", None)
            item.pop("saved_at", None)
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
    for field in ("skin_names", "skin_localized"):
        if names := saved.get(field):
            saved[field] = {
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


def _version(options, client, result):
    source = options.client.resolve()
    info = {
        "versions": result["versions"],
        "locale": result["locale"],
    }
    if isinstance(source, GamePath):
        info["manifest"] = source.tree.identity
    else:
        info["client"] = str(source)
    # 同一版本热修复可能替换 WAD，按目标的实际文件身份区分。
    game = source / "Game"
    stamps = {
        str(p): s
        for p, s in client.stamps.items()
        if p.is_relative_to(game) or p == source
    }
    identity = fingerprint(encode(stamps))
    base = "auto-" + fingerprint(encode(info))[:24]
    return info, identity, (base, base + "-" + identity[:24])


def saved_origin(info, identity, asset=None):
    """将客户端、版本和目标输入的已有凭据合并，供跨入口匹配同一位置。"""
    parts = [info, identity]
    if asset:
        parts.append(asset)
    return fingerprint(encode(parts))


def origin_for(options, client, result, *, lobby_source=None):
    """查询游戏目录时只用当前来源证据，不查库。大厅还需核对实际资产包。"""
    info, identity, _ = _version(options, client, result)
    if lobby_source is None:
        return saved_origin(info, identity)
    archive = lobby_source.partition("/")[0].casefold()
    stamps = [
        stamp
        for path, stamp in client.stamps.items()
        if stamp is not None and path.name.casefold() == archive
    ]
    if len(stamps) != 1:
        return None
    return saved_origin(info, identity, fingerprint(encode(stamps[0])))


def saved_version(name):
    """只接受媒体库内的自动版本名，存储位置迁移后按新根目录定位。"""
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        raise error("library_version_invalid")
    folder = directory(versions(Path(layout()["library"])) / name)
    if not (folder / _INDEX).is_file():
        raise error("library_version_missing")
    return folder


def stored(options, pairs, *, client=None, result=None):
    """只查选中的位置。在线复用要求来源未变，离线收藏固定在入库时的版本。"""
    name = options.champion.lower() if options.champion else f"map-{options.map}"
    if options.offline:
        folders = (options.client,)
    else:
        root = Path(layout()["library"])
        if not (root / "library.json").is_file():
            return None, {}
        info, identity, names = _version(options, client, result)
        base = versions(root)
        folders = (directory(base / n) for n in names)
        origins = {
            p.name.casefold(): fingerprint(encode(s)) for p, s in client.stamps.items()
        }
    for folder in folders:
        if not (folder / _INDEX).is_file():
            continue
        if not options.offline and read_json(folder / "automatic.json") != info:
            continue
        with closing(_connect(folder)) as db:
            if (
                not options.offline
                and not db.execute(
                    "SELECT 1 FROM targets WHERE name=? AND origin=?", (name, identity)
                ).fetchone()
            ):
                continue
            objects = Objects(folder.parents[1] / "objects")
            hits = {}
            for number, source in pairs:
                row = db.execute(
                    "SELECT item,origin FROM media WHERE name=? AND number=? AND source=?",
                    (name, number, source),
                ).fetchone()
                if not row:
                    continue
                item = json.loads(row[0])
                if item["id"] != number or item["source"] != source:
                    raise error("library_position_mismatch")
                item.pop("saved_at", None)
                if not options.offline:
                    origin = origins.get(item.get("wad", item["path"]).casefold())
                    if not origin or origin != row[1]:
                        continue
                    members = set(options.skin_ids) or {-1}
                    if not item.get("lobby") and not members.issubset(item["indexed"]):
                        continue
                hits[number, source] = Clip(item, partial(objects.read, item))
            return folder, hits
    return None, {}


def _registration(originals, number, clip):
    """读取和成品复用都核对同一个位置、归属和原件身份。"""
    item = record_of(number, clip)
    if item.get("lobby"):
        item.pop("skins", None)
    elif originals.skins:
        item.setdefault("skins", originals.skins)
    members = set(item.get("skins", [-1]))
    item["indexed"] = sorted(members) if originals.full or item.get("lobby") else []
    key = (originals.name, number, item["source"])
    origin = originals.inputs.get(item.get("wad", item["path"]).casefold())
    row = originals.db.execute(
        "SELECT item,origin FROM media WHERE name=? AND number=? AND source=?", key
    ).fetchone()
    if not row:
        return key, item, origin, None, False
    old = json.loads(row[0])
    if origin != row[1] or item["bytes"] != old["bytes"]:
        raise error("original_source_changed")
    if clip.span and clip.span.expected and old["sha256"] != clip.span.expected:
        raise error("original_source_changed")
    return key, item, origin, old, members.issubset(old["indexed"])


class Originals:
    """每个目标一次打开。原件先独占发布，短事务再登记位置及其可离线查询的事件。"""

    def __init__(self, options, client, result, pairs, relations, *, labels=None):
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
        # 首次保存的图标工作放在原件提交、试听或交付之后，随本次任务一起收尾。
        self.remote = isinstance(options.client, GamePath)
        self.media = options.client.tree.media if self.remote else None
        if not self.remote:
            client.stack.callback(portraits.cache, root, options.client.resolve())
        self.objects = Objects(root / "objects", write=True)
        self.coverage = self.media.coverage(self.objects) if self.media else None
        info, identity, names = _version(options, client, result)
        for version in names:
            folder = directory(base / version, create=True)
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
                lookup = "SELECT origin FROM targets WHERE name=?"
                origin = db.execute(lookup, (self.name,)).fetchone()
                if origin is None:
                    # 导出规划已经核实名单时复用同一快照，已有记录不替换。
                    if labels is None:
                        labels = labels_for(options, result["locale"], for_library=True)
                    scope.update(labels)
                    db.execute(
                        "INSERT OR IGNORE INTO targets VALUES (?,?,?,0,?)",
                        (self.name, encode(scope), identity, self.prime),
                    )
                    # 另一请求可能抢先登记同一目标，按实际写入者的来源核对。
                    origin = db.execute(lookup, (self.name,)).fetchone()
            if origin[0] == identity:
                self.db = db
                self.stats["version"] = str(folder)
                break
        else:
            raise error("automatic_source_unknown")
        self.inputs = {
            p.name.casefold(): fingerprint(encode(s)) for p, s in client.stamps.items()
        }
        if self.coverage:
            client.stack.callback(self.coverage.finish_group)
        client.stack.callback(self.flush)

    def read(self, number, clip):
        return self.prepare_group([(number, clip)], partial)[0]()

    def registered(self, number, clip):
        """仅返回已提交且覆盖本次关系的原件。成品命中仍须另核两侧文件。"""
        if "recovery_issue" in clip.location:
            return None
        key, item, origin, old, indexed = _registration(self, number, clip)
        if not old or not origin:
            return None
        if not indexed:
            # 单事件或分类不会把整款皮肤的关系标成已知，仅比对本次用到的关联。
            if self.full or not set(item.get("skins", ())).issubset(
                old.get("skins", ())
            ):
                return None
            if not all(
                self.db.execute(
                    "SELECT 1 FROM links WHERE name=? AND number=? AND source=? AND event=?",
                    (*key, body),
                ).fetchone()
                for body in self._links(key)
            ):
                return None
        return old["sha256"]

    def prepare_group(self, pairs, submit, *, buffered=None, ready=None):
        """先查库，再为本批未登记的 CDN 位置准备分片。已入库的原件仍按摘要复核。"""
        if self.coverage:
            self.coverage.finish_group()
        schedule = file_jobs.object_jobs(submit)
        reads = {}
        jobs = []
        missing = {}

        def defer(*args):
            missing[len(jobs)] = partial(publish, *args)

        prepare, publish = self._prepare, self._publish
        dispatch = submit if isinstance(submit, file_jobs.Dispatch) else None
        if dispatch:
            # 同步 WAD 访问也服从已确认的公共故障，不能在后台停写后继续整组回源。
            prepare = partial(submit.run, prepare)
            publish = partial(submit.run, publish)
        for number, clip in pairs:
            jobs.append(
                file_jobs.defer_errors(
                    prepare,
                    number,
                    clip,
                    schedule,
                    defer if self.remote else publish,
                    reads,
                    buffered.get(len(jobs)) if buffered else None,
                )
            )
        prepared = {}
        if missing and not (dispatch and dispatch.failure is not None):
            if self.media:
                # 可见行把同次已核的分片和完整字节一起带来，不能再规划或预读一次。
                prepared = ready or {}
                remaining = (
                    [i for i in missing if i not in prepared] if prepared else missing
                )
                if remaining:
                    planned = self.media.prepare(
                        ((i, pairs[i][1]) for i in remaining),
                        root=self.objects.root.parent,
                        submit=submit,
                        buffered=buffered,
                    )
                    prepared = prepared | planned if prepared else planned
            elif len(missing) > 1:
                # 手填地址等非索引来源也只准备缺口，已交给写库的原件不再回源。
                absent = (
                    [i for i in missing if i not in buffered] if buffered else missing
                )
                if len(absent) > 1:
                    prefetch_media(self.client, (pairs[index] for index in absent))
        for index, action in missing.items():
            jobs[index] = file_jobs.defer_errors(action, prepared.get(index))
        return jobs

    def _prepare(self, number, clip, schedule, publish, reads, buffered=None):
        """在请求线程读 WAD 和查索引，独立发布原件。调用返回的函数才登记成功。"""
        if "recovery_issue" in clip.location:
            return clip.read
        key, item, origin, old, indexed = _registration(self, number, clip)
        if buffered is not None:
            # 探测和试听的原件由持有读取权的调用方提供。先比对已存证据，禁止错件补关系。
            if clip.span:
                clip.span.checked(buffered)
            if old and fingerprint(buffered) != old["sha256"]:
                raise error("original_content_conflict")
            clip = replace(clip, load=lambda: buffered)
        if old:
            address = old["sha256"], old["bytes"], bool(old.get("lobby"))
            if address not in reads:
                reads[address] = cache(schedule(old["sha256"], self.objects.read, old))
            return partial(
                self._existing,
                reads[address],
                key,
                item,
                origin,
                old["sha256"],
                indexed,
                clip,
            )
        return publish(key, item, origin, clip, schedule)

    def _existing(self, read, key, item, origin, digest, indexed, clip):
        try:
            data = read()
        except FileNotFoundError:
            # 已有登记缺失文件时仍从同一位置补齐，WAD 游标只能由调用线程访问。
            return self._publish(
                key, item, origin, clip, file_jobs.object_jobs(), expected=digest
            )()
        item["sha256"] = digest
        if self.coverage and clip.span and indexed:
            self.coverage.confirmed.append((clip, digest, data))
        return self._register(key, item, origin, data, None, indexed)

    def _publish(
        self, key, item, origin, clip, schedule, prepared=None, *, expected=None
    ):
        data = prepared.read(self.client) if prepared else clip.read()
        self.client.check()
        if prepared and prepared.digest:
            item["sha256"] = prepared.digest
            return partial(self._register, key, item, origin, data, None, False)
        item["sha256"] = fingerprint(data)
        if expected is not None and item["sha256"] != expected:
            # 延迟到批量登记才发现冲突会先把另一份内容交给用户。
            raise error("original_content_conflict")
        path = self.objects.path(item["sha256"], lobby=bool(item.get("lobby")))
        if path.is_symlink():
            raise error("library_original_link", path=str(path))
        written = schedule(item["sha256"], store, path, data, self.client.check)
        proof = prepared if prepared and prepared.plan.original(data) else None
        return partial(self._register, key, item, origin, data, written, False, proof)

    def _links(self, key):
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
        return self.links[key[1:]]

    def _register(self, key, item, origin, data, written, indexed, proof=None):
        created = written is not None and written()
        self.stats["added" if created else "reused"] += 1
        if indexed:
            return data
        self.pending.append((key, item, origin, self._links(key), proof))
        if len(self.pending) >= 128 or len(self.pairs) == 1:
            self.flush()
        return data

    def flush(self):
        if not self.pending:
            return
        db = self.db
        # 失败时保留已落盘的原件，退出回调不再向失联或已写满的库重提同一事务。
        committing, self.pending = self.pending, []
        self.client.check()
        with db:
            db.execute("BEGIN IMMEDIATE")
            scope = json.loads(
                db.execute(
                    "SELECT scope FROM targets WHERE name=?", (self.name,)
                ).fetchone()[0]
            )
            before = db.total_changes
            for key, item, origin, events, _ in committing:
                row = db.execute(
                    "SELECT item FROM media WHERE name=? AND number=? AND source=?", key
                ).fetchone()
                if row:
                    old = json.loads(row[0])
                    if old["sha256"] != item["sha256"]:
                        raise error("original_content_conflict")
                    _union(item, old)
                    item["indexed"] = sorted(set(item["indexed"]).union(old["indexed"]))
                    item["saved_at"] = old["saved_at"]
                else:
                    # 位置首次登记的 Unix 毫秒。补充事件或皮肤不改时间。
                    item["saved_at"] = time_ns() // 1_000_000
                encoded = encode(item)
                if not row or row[0] != encoded:
                    db.execute(
                        "INSERT INTO media VALUES (?,?,?,?,?) "
                        "ON CONFLICT(name,number,source) DO UPDATE SET item=excluded.item",
                        (*key, encoded, origin),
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
        # 只有退出上面的事务后才有已提交的原件与关系。发布中断也不能重复登记。
        if self.coverage:
            records = [
                (proof, item["sha256"]) for _, item, _, _, proof in committing if proof
            ]
            self.media.publish([(read.plan, digest) for read, digest in records])
            self.coverage.committed(records)
