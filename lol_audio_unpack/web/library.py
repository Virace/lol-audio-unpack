"""跨版本浏览媒体库、合并目录并还原用户选择。全程不打开游戏客户端。"""

from collections import Counter, defaultdict
from contextlib import ExitStack, closing
from dataclasses import dataclass
from heapq import merge
from itertools import batched, chain, islice
from pathlib import Path

from ..app import automatic
from ..app.layout import media_kind
from ..app.library import versions
from ..app.paths import layout
from ..lookup.labels import label_id
from ..messages import error
from .library_index import BATCH_SIZE, INDEX_ERRORS, MEDIA_TYPES, Edition
from .library_search import Search, parse_search
from .warnings import warning, warning_fields

PAGE = 100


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
                        raise error("library_original_invalid")
                    if lengths.setdefault(key, size) != size:
                        raise error("library_original_size_conflict")
        except INDEX_ERRORS as exc:
            warnings.append(
                warning("library_usage_incomplete", exc, edition=folder.name)
            )
    return {
        "bytes": sum(lengths.values()),
        "count": len(lengths),
        **warning_fields(warnings),
    }


def unpack_selection(groups):
    """还原批次时保留版本、目标、原始路径和事件名，不凭行号重新猜定位。"""
    items = []
    for scope, source, numbers, events, *stamps in groups:
        if (
            not isinstance(scope, dict)
            or not scope.get("library")
            or not isinstance(source, str)
        ):
            raise error("library_source_invalid")
        stamp = stamps[0] if stamps else scope["library"]
        if len(stamps) > 1 or not isinstance(stamp, str) or not stamp:
            raise error("library_stamp_invalid")
        for number, index in numbers:
            if type(index) is not int or not 0 <= index < len(events):
                raise error("library_event_invalid")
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


@dataclass(frozen=True, slots=True)
class _Query:
    page: int
    version: str
    target: str
    search: Search | None
    locale: str
    mode: str
    kind: str
    tag: str
    skins: tuple[int, ...]
    grouped: bool
    recent: bool

    @classmethod
    def parse(cls, data):
        page = data.get("page", 0)
        mode = data.get("mode", "")
        skins = data.get("skins", [])
        fields = [
            data.get(k, "")
            for k in ("version", "target", "search", "locale", "type", "tag")
        ]
        version, target, search, locale, kind, tag = fields
        if (
            type(page) is not int
            or page < 0
            or mode not in ("", "ordinary", "classic", "map")
            or not all(isinstance(v, str) for v in fields)
            or (kind and kind not in MEDIA_TYPES)
            or not isinstance(skins, list)
            or any(type(n) is not int for n in skins)
        ):
            raise error("library_query_invalid")
        return cls(
            page=page,
            version=version,
            target=target,
            search=parse_search(search),
            locale=locale,
            mode=mode,
            kind=kind,
            tag=label_id(tag),
            skins=tuple(skins),
            grouped=data.get("group_modes") is True,
            recent=data.get("recent") is True,
        )


def _open_editions(stack, warnings):
    editions = []
    aliases = defaultdict(set)
    for folder in _folders():
        try:
            edition = Edition(folder, stack)
        except INDEX_ERRORS as exc:
            warnings.append(
                warning("library_edition_open_failed", exc, edition=folder.name)
            )
            continue
        editions.append(edition)
        # 同一英雄跨语言共享检索词，展示和取用仍按各自入库的原版记录。
        for name, words in edition.words.items():
            aliases[name].add(words)
    duplicates = Counter(e.label for e in editions)
    for edition in editions:
        if duplicates[edition.label] > 1:
            edition.label += " · " + edition.id[-6:]
    editions.sort(key=lambda entry: entry.order, reverse=True)
    return editions, {name: " ".join(words) for name, words in aliases.items()}


class _Directory:
    """目录可合并普通和经典模式，读取时保留每版各自的原始目标。"""

    def __init__(self, query):
        self.query = query
        self.versions = []
        self.skins = {}
        self.skin_localized = {}
        self.entries = {}
        self.totals = Counter()
        self.counts = Counter()
        self.groups = []

    def _candidates(self, edition):
        query = self.query
        candidates = {}
        for name, count in edition.counts.items():
            if edition.scopes[name]["map"] is not None:
                mode = "map"
            else:
                mode = "classic" if name in edition.primes else "ordinary"
            if query.mode and query.mode != mode:
                continue
            key = edition.primes.get(name, name) if query.grouped else name
            self.totals[key] += count
            if key not in self.entries or edition.locale == "zh_CN":
                entry = edition.entries.get(key) or edition.entries[name]
                self.entries[key] = {
                    **entry,
                    "name": entry["name"].removesuffix(" · 经典"),
                }
            if query.target == key and mode != "map":
                for number, label in edition.saved_skins(name).items():
                    if number not in self.skins or edition.locale == "zh_CN":
                        self.skins[number] = label
                        # 名称与译名取自同一次入库，不能给旧记录套上另一版的资料。
                        names = edition.scopes[name].get("skin_localized", {})
                        if number and str(number) in names:
                            self.skin_localized[number] = names[str(number)]
                        else:
                            self.skin_localized.pop(number, None)
            if not query.target or query.target == key:
                candidates[name] = key
        return candidates

    def add(self, edition, names):
        query = self.query
        self.versions.append(
            {
                "id": edition.id,
                "locale": edition.locale,
                "label": edition.label,
                "patch": edition.patch,
                "count": sum(edition.counts.values()),
            }
        )
        if query.version and query.version not in (edition.id, edition.patch):
            return
        if query.locale and query.locale != edition.locale:
            return
        candidates = self._candidates(edition)
        if not candidates:
            return
        restricted = query.target or query.mode
        matched = edition.filter(query, names, list(candidates) if restricted else [])
        members = [name for name in candidates if matched.get(name)]
        for name in members:
            self.counts[candidates[name]] += matched[name]
        count = sum(matched[name] for name in members)
        if count:
            self.groups.append((edition, count, members if restricted else ()))

    def targets(self, include_all):
        counts = self.totals if include_all else self.counts
        return [
            {
                "id": name,
                "label": self.entries[name]["name"],
                "count": count,
                "entry": self.entries[name],
            }
            for name, count in sorted(counts.items())
            if count
        ]


def _linked_rows(rows, warnings):
    # 一页的行可能来自多个版本。分别取关联后仍按输入顺序交付。
    for batch in batched(rows, BATCH_SIZE):
        wanted = defaultdict(list)
        for edition, record in batch:
            wanted[edition].append(record.rowid)
        links = {}
        for edition, ids in wanted.items():
            try:
                links[edition] = edition.event_rows(ids)
            except INDEX_ERRORS as exc:
                warnings.append(
                    warning("library_event_read_failed", exc, edition=edition.id)
                )
        for edition, record in batch:
            if edition in links:
                yield edition, record, links[edition][record.rowid]


def _selection(groups, total, warnings):
    """跨页只传递导出所需的准确位置和首选事件，省掉详情与重复路径。"""
    result = []
    selected = 0
    for edition, _, members in groups:
        batches = {}
        rows = edition.rows(members, False, 0, warnings)
        for _, record, links in _linked_rows(rows, warnings):
            name = record.name
            if name not in batches:
                batches[name] = {
                    "scope": edition.scope(name),
                    "sources": defaultdict(list),
                }
                if locales := edition.scopes[name].get("name_locales"):
                    batches[name]["name_locales"] = locales
            events = edition.events(name, links, media_kind(record.item))
            source = record.item["source"]
            batches[name]["sources"][source].append(
                [record.item["id"], events[0][0] if events else None]
            )
            selected += 1
        result.extend(batches.values())
    if selected != total:
        raise error("library_selection_incomplete")
    return result


def _page_rows(groups, recent, offset, stack, warnings):
    # 只消费一页时游标可能尚有余行，须在连接关闭前释放。
    def stream(edition, members, skip, limit):
        return stack.enter_context(
            closing(edition.rows(members, recent, skip, warnings, limit=limit))
        )

    if recent and len(groups) > 1:
        # 跨版本的最近保存顺序只能合并后跳过，单个版本最多用到本页末尾。
        rows = merge(
            *(
                stream(edition, members, 0, offset + PAGE)
                for edition, _, members in groups
            ),
            key=lambda row: row[1].item.get("saved_at", 0),
            reverse=True,
        )
    else:
        streams = []
        for edition, count, members in groups:
            if offset < count:
                streams.append(stream(edition, members, offset, PAGE))
            offset = max(0, offset - count)
        rows = chain.from_iterable(streams)
    return islice(rows, offset, offset + PAGE)


def browse(data):
    """跨版本按页展开位置，离线试听与导出仍由实际读取路径核对原件。"""
    query = _Query.parse(data)
    directory = _Directory(query)
    warnings, tracks = [], []
    with ExitStack() as stack:
        editions, names = _open_editions(stack, warnings)
        for edition in editions:
            try:
                directory.add(edition, names)
            except INDEX_ERRORS as exc:
                warnings.append(
                    warning("library_query_failed", exc, edition=edition.id)
                )
        total = sum(directory.counts.values())
        if data.get("selection") is True:
            selection = _selection(directory.groups, total, warnings)
            return {"selection": selection, "total": total, **warning_fields(warnings)}
        pages = (total + PAGE - 1) // PAGE
        page = min(query.page, max(0, pages - 1))
        rows = _page_rows(directory.groups, query.recent, page * PAGE, stack, warnings)
        for edition, record, links in _linked_rows(rows, warnings):
            try:
                tracks.append(edition.track(record, links))
            except INDEX_ERRORS as exc:
                warnings.append(
                    warning(
                        "library_media_read_failed",
                        exc,
                        edition=edition.id,
                        target=record.name,
                        media_id=record.item["id"],
                    )
                )
    return {
        "total": total,
        "page": page,
        "pages": pages,
        "tracks": tracks,
        "versions": directory.versions,
        "targets": directory.targets(data.get("directory")),
        "skins": directory.skins,
        "skin_localized": directory.skin_localized,
        **warning_fields(warnings),
    }
