"""为工作台构造按位置浏览的目录与可独立加载的事件关系。"""

from collections import defaultdict
from contextlib import ExitStack, nullcontext
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

from ..app import automatic
from ..app.collection import link_events
from ..app.layout import media_kind
from ..app.library import encode
from ..app.run import prepare
from ..lookup import ranges
from ..lookup.catalog import Catalog, is_special_alias
from ..lookup.events import declarations
from ..lookup.exclusive import MediaIndex
from ..lookup.game_files import GamePath
from ..lookup.name_tables import name_stamps
from ..lookup.ownership import read_units, skin_path
from ..lookup.query import discover, query
from ..lookup.resources import Client, recovery_error
from ..messages import error, error_fields, localized
from . import cache, fragments
from .interactions import annotate
from .manifest_sessions import check_cancelled
from .media_reads import listen, parameters, remember_links, retain, selected_media
from .media_scope import (
    active_supplement,
    checked_request,
    game_request,
    preview_request,
    scope_key,
    scope_stamp,
)
from .positions import valid_number
from .sharing import ordinary_matches, shared_skins
from .warnings import warning, warning_fields

__all__ = (
    "browse",
    "checked_request",
    "directory_response",
    "family_media",
    "listen",
    "locate",
    "ownership",
    "parameters",
    "preview_request",
    "retain",
    "scope_stamp",
    "selected_media",
    "skin_sharing",
)


def skin_sharing(scope):
    """选择或定位皮肤时核对父子款式，不改变批量任务的完整名单。"""
    args = prepare(game_request(scope))
    if not args.champion:
        return {}
    if is_special_alias(args.champion):
        from .family import classic_sharing

        return classic_sharing(scope)
    key = (args.champion, args.locale, scope_stamp(args))
    found = cache.sharing.get(key)
    if found is not None:
        return found
    with ExitStack() as stack:
        client = Client(stack)
        catalog = Catalog.for_source(client, args.client.resolve(), args.locale)
        hero = catalog.find(args.champion)
        discover(args, client, {"champion": hero})
        shared = shared_skins(client, hero["alias"], catalog.skins(hero))
        client.check()
        cache.sharing.put(key, shared)
        return shared


def locate(scope, number):
    """按用户明确请求逐个对象搜索 ID。只读目录，保留所有命中的皮肤和位置。"""
    if not valid_number(number):
        raise error("media_id_out_of_range")
    request = game_request(scope)
    args = prepare(replace(request, all_skins=bool(request.champion)))
    result = {}
    with ExitStack() as stack:
        client = Client(stack)
        locations, _ = query(args, client, result)
        client.check()
        if result.get("unresolved"):
            raise error("target_sources_incomplete")
        return [
            {"source": clip.location["source"], "skins": clip.location.get("skins", [])}
            for clip in locations.get(number, [])
        ]


def _tracks(locations, base_paths, shared_media, comparison, client, result):
    archives = {
        str(p): stamp for p, stamp in client.stamps.items() if stamp is not None
    }
    containers = {}

    def position_id(number, clip, path):
        # 勾选跟随物理位置。大厅共用原件时用实际资产编号，保留各自的逻辑英雄编号。
        loc = clip.location
        wad = loc["wad"]
        key = wad, path, loc.get("lobby")
        if key not in containers:
            # 同一容器可有数万条声音，文件凭据只需编码一次。
            source = result["versions"], result["locale"], archives[wad], key
            containers[key] = sha256(encode(source))
        position = containers[key].copy()
        asset = loc.get("asset_id", number)
        position.update(f"{asset}/{clip.offset}/{loc['bytes']}".encode())
        return position.hexdigest()

    for number, clips in locations.items():
        for clip in clips:
            loc = clip.location
            path = loc["path"].casefold()
            row = {
                "id": number,
                "source": loc["source"],
                "bytes": loc["bytes"],
                "type": media_kind(loc),
                "multiple": len(clips) > 1,
                "base": path in base_paths,
            }
            if (number, loc["source"]) in shared_media:
                row["ordinary"] = True
            for key in ("skins", "lobby", "title", "asset_id"):
                if key in loc:
                    row[key] = loc[key]
            if issue := loc.get("recovery_issue"):
                row["issue_detail"] = error_fields(recovery_error(issue))
            else:
                if loc.get("wad") in archives and loc["bytes"]:
                    row["position"] = position_id(number, clip, path)
                if comparison is not None:
                    comparison.add(number, clip, row)
            if "file" in loc:
                path = Path(loc["file"])
                if not path.is_file() or path.stat().st_size != loc["bytes"]:
                    row["issue_detail"] = error_fields(error("library_file_damaged"))
            if "issue_detail" in row:
                row["issue"] = row["issue_detail"]["error"]
            yield row


def _merged_events(events):
    """只合并相同的事件、诊断与播放位置，保留全部声明皮肤。"""
    merged = {}
    for event in events:
        if not event.get("skins"):
            yield event
            continue
        fields = {k: v for k, v in event.items() if k not in ("skins", "targets")}
        key = (encode(fields), tuple(sorted(map(tuple, event["targets"]))))
        if key not in merged:
            merged[key] = event
            yield event
        else:
            row = merged[key]
            row["skins"] = sorted(set(row["skins"]).union(event["skins"]))


def directory_response(scope, *, relations=False):
    """只缓存带客户端文件凭据的序列化目录。"""
    scope = dict(scope)
    previous = scope.pop("known_stamp", None)
    combined = scope.pop("with_events", False) is True and not relations
    request = prepare(game_request(scope))
    stamp = scope_stamp(request)
    known = not relations and previous == stamp
    if known and not isinstance(request.client, GamePath):
        return encode({"stamp": stamp})
    # 同一清单的目录凭据不会随坏片修复而改变，冲突后的刷新仍要核对真实候选。
    proof = active_supplement(request)
    retry = proof and request.client.tree.supplement_retry
    names = (
        name_stamps(request.client, scope["locale"]) if relations or combined else None
    )
    key = (stamp, relations, combined, encode(scope), names)
    cached = cache.directories.get(key)
    if cached is not None and not retry:
        if known:
            return encode({"stamp": stamp})
        return cached
    indexes = []
    result = browse(
        scope, relations=relations, combined=combined, stamp=stamp, indexes=indexes
    )
    body = encode(result)
    check_cancelled()
    # 成功目录与页面语言无关。失败说明随请求变化，不能让其他标签页复用旧文案。
    if (
        result["stamp"] == stamp
        and not any(index.client.retry_media for index in indexes)
        and not (proof and request.client.tree.supplement_retry)
        and not result["warnings"]
        and not any("issue" in row for row in result.get("tracks", ()))
        and not any("error" in row for row in result.get("events", ()))
    ):
        cache.directories.put(key, body)
    return body


class _Comparison:
    """同一位置只记一次，不同位置只有长度相同才需要核对负载。"""

    def __init__(self, client):
        self.index = MediaIndex(client)
        self.sizes = defaultdict(lambda: defaultdict(list))

    def add(self, number, clip, row):
        position = self.index.position(number, clip)
        self.sizes[row["bytes"]][position].append(row)

    def mark(self, warnings):
        group = 0
        for positions in self.sizes.values():
            digests = {}
            for key, rows in positions.items():
                if len(positions) == 1 and len(rows) == 1:
                    continue
                try:
                    digest = self.index.digest(key) if len(positions) > 1 else None
                except (OSError, EOFError, ValueError) as exc:
                    warnings.append(warning("shared_audio_unverified", exc))
                    continue
                if digest not in digests:
                    digests[digest] = group
                    group += 1
                for row in rows:
                    row["audio_group"] = digests[digest]


def family_media(data):
    """两种模式分别查事件和位置，只为本次联合浏览标记相同原件。"""
    root = game_request(data).client
    base = {
        k: data[k]
        for k in ("client", "locale", "source_ref", "source_stamp")
        if k in data
    }
    scopes = [
        dict(base, champion=data[mode], skin_ids=data[mode + "_skins"])
        for mode in ("champion", "classic")
    ]
    if any(not s["skin_ids"] for s in scopes):
        raise error("family_skins_required")
    with ExitStack() as stack:
        client = Client(stack)
        catalog = Catalog.for_source(client, root.resolve(), base["locale"])
        classic = catalog.find(data["classic"])
        if classic.get("prime_alias") != data["champion"]:
            raise error("family_changed")
        comparison = _Comparison(client)
        results = [
            browse(scope, combined=True, comparison=comparison) for scope in scopes
        ]
        issues = results[0]["warning_details"]
        comparison.mark(issues)
        results[0].update(warning_fields(issues))
        client.check()
        for scope, result in zip(scopes, results, strict=True):
            checked_request(scope, result["stamp"])
        return results


def _mark_origins(args, client, result, response):
    tracks = response["tracks"]
    if args.lobby:
        # 大厅原件可能借用其他英雄的资产，每个位置分别保留来源。
        for row in tracks:
            if origin := automatic.origin_for(
                args, client, result, lobby_source=row["source"]
            ):
                row["origin"] = origin
    else:
        response["origin"] = automatic.origin_for(args, client, result)


def _events(args, client, catalog, result, locations, links, base_events):
    pairs = [(n, clip) for n, clips in locations.items() for clip in clips]
    # 缓存保留原始声明，展示时才合并重复事件和标注动作。
    links = tuple(links)
    events = link_events(links, pairs)
    if args.champion and len(args.skin_ids) > 1:
        events = list(_merged_events(events))
    prime = result.get("champion", {}).get("prime_alias")
    annotate(
        events,
        prime or args.champion,
        args,
        client,
        catalog,
        result.get("versions", {}),
    )
    for index, event in enumerate(events):
        event["base"] = (event["category"], event["name"], event["hash"]) in base_events
        if "error_code" in event:
            events[index] = localized(event)
    return events, links


def browse(
    scope, *, relations=False, combined=False, stamp=None, comparison=None, indexes=None
):
    args = prepare(game_request(scope))
    stamp = stamp or scope_stamp(args)
    key = scope_key(args, stamp)
    result = {}
    # 联合查询需要保留两边的读取句柄到比较结束。
    with (
        nullcontext(comparison.index.client.stack)
        if comparison
        else ExitStack() as stack
    ):
        client = Client(stack)
        base_paths, base_events, shared_media = set(), set(), set()
        catalog = None
        if args.champion and is_special_alias(args.champion):
            catalog = Catalog.for_source(client, args.client.resolve(), args.locale)
        if indexes is None:
            indexes = []
        locations, links = query(args, client, result, catalog, event_indexes=indexes)
        warnings = result.get("unresolved_details", [])
        prime = result.get("champion", {}).get("prime_alias")
        if prime and not args.lobby and not relations and comparison is None:
            try:
                shared_media = ordinary_matches(client, catalog, args, prime, locations)
            except (ValueError, OSError, EOFError) as exc:
                warnings.append(warning("ordinary_sharing_unverified", exc))
        if (
            args.champion
            and any(args.skin_ids)
            and not args.lobby
            and comparison is None
            and not prime
        ):
            try:
                _, base = read_units(client, skin_path(args.champion, 0))
                base_paths = {p.casefold() for unit in base for p in unit.bank_path}
                base_events = {(d.category, d.name, d.hash) for d in declarations(base)}
            except (ValueError, OSError, EOFError) as exc:
                warnings.append(warning("base_sharing_unverified", exc))
        response = {"stamp": stamp}
        for kind in result.get("lobby_missing_kinds", ()):
            warnings.append(error_fields(error(f"lobby_{kind}_missing")))
        if not relations:
            response["tracks"] = list(
                _tracks(locations, base_paths, shared_media, comparison, client, result)
            )
            if not args.lobby:
                fragments.mark_fragments(locations, response["tracks"], indexes)
            _mark_origins(args, client, result, response)
        if relations or combined:
            try:
                response["events"], links = _events(
                    args, client, catalog, result, locations, links, base_events
                )
            except Exception as exc:
                if not combined:
                    raise
                response["events"] = []
                warnings.append(warning("event_directory_unavailable", exc))
        client.check()
        if not warnings:
            positions = ranges.positions(client, locations)
    if stamp != scope_stamp(args):
        raise error("source_changed")
    check_cancelled()
    if not warnings:
        cache.positions.put(key, positions)
        if relations or combined:
            remember_links(key, locations, links, result)
    else:
        cache.relations.discard(key)
    return {**response, **warning_fields(warnings)}


def ownership(scope):
    """用户需要核对归属时才展开同一英雄的其他声明。"""
    args = prepare(game_request(scope))
    result = {}
    with ExitStack() as stack:
        client = Client(stack)
        query(replace(args, ownership=True), client, result)
        client.check()
    return result.get("ownership", {}).get("containers", [])
