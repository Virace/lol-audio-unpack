"""为工作台构造按位置浏览的目录与可独立加载的事件关系。"""

from contextlib import ExitStack
from dataclasses import replace
from pathlib import Path

from ..app import Request
from ..app.collection import link_events
from ..app.library import encode, fingerprint
from ..app.run import prepare
from ..lookup.catalog import Catalog, is_special_alias
from ..lookup.events import declarations
from ..lookup.lobby import asset_paths
from ..lookup.ownership import read_units, skin_path
from ..lookup.query import discover, query, select
from ..lookup.resources import Client
from . import cache
from .batch import media_kind
from .interactions import annotate
from .sharing import ordinary_paths, shared_skins


class _Inputs(Client):
    """复用客户端选包规则检查来源，不为核对文件身份而重新读取 WAD。"""

    def add(self, path):
        self.track(path)


def _request(scope):
    if scope.get("offline") or not scope.get("locale"):
        raise ValueError("请选择游戏客户端和音频语言")
    return Request(
        client=Path(scope["client"]),
        locale=scope.get("locale"),
        champion=scope.get("champion"),
        map=scope.get("map"),
        skin_ids=scope.get("skin_ids", []),
        category=scope.get("category"),
        lobby=bool(scope.get("lobby")),
        media=True,
    )


def _stamp(args):
    with ExitStack() as stack:
        inputs = _Inputs(stack)
        if args.champion or args.map is not None:
            discover(args, inputs, {})
            if args.champion:
                for path in asset_paths(args.client.resolve(), args.locale):
                    inputs.track(path)
        else:
            inputs.track(args.client)
        return fingerprint(encode({str(k): v for k, v in inputs.stamps.items()}))


def checked_request(scope, stamp):
    request = _request(scope)
    if not stamp or stamp != _stamp(prepare(request)):
        raise ValueError("本地来源已变化，请刷新目录并重新选择声音")
    return request


def preview_request(item):
    return replace(
        checked_request(item["scope"], item["stamp"]),
        select_ids=[int(item["id"])],
        source=item["source"],
    )


def skin_sharing(scope):
    """选择或定位皮肤时核对父子款式，不改变批量任务的完整名单。"""
    args = prepare(_request(scope))
    if not args.champion:
        return {}
    key = (args.champion, args.locale, _stamp(args))
    found = cache.sharing.get(key)
    if found is not None:
        return found
    with ExitStack() as stack:
        client = Client(stack)
        catalog = Catalog(client, args.client.resolve(), args.locale)
        hero = catalog.find(args.champion)
        discover(args, client, {"champion": hero})
        shared = shared_skins(client, hero["alias"], catalog.skins(hero))
        client.check()
        cache.sharing.put(key, shared)
        return shared


def parameters(data):
    """同一批可见行只查一次目录。读取原件的流信息，不解码 PCM。"""
    from pyvgmstream import DecodeConfig, PyVGMStreamError, probe_buffer

    items = data["items"]
    if not 1 <= len(items) <= 16:
        raise ValueError("一次可查 1 至 16 个音频位置")
    args = prepare(checked_request(data["scope"], data["stamp"]))
    keys = [(data["stamp"], item["id"], item["source"]) for item in items]
    known = [cache.parameters.get(k) for k in keys]
    if all(known):
        return known
    config = DecodeConfig(ignore_loop=True)
    values = []
    with ExitStack() as stack:
        client = Client(stack)
        locations, _ = query(args, client, {})
        for item, previous in zip(items, known, strict=True):
            if previous:
                values.append(previous)
                continue
            try:
                number = item["id"]
                clip = select(locations, number, item["source"])
                ext = "ogg" if clip.location.get("lobby") else "wem"
                info = probe_buffer(
                    clip.read(), filename_hint=f"{number}.{ext}", config=config
                )
                if info.sample_rate <= 0 or info.play_samples <= 0:
                    raise ValueError("没有可确认的时长")
                values.append(
                    {
                        "duration": info.play_samples / info.sample_rate,
                        "rate": info.sample_rate,
                        "channels": info.channels,
                        "format": info.sample_format.name,
                    }
                )
            except (OSError, EOFError, ValueError, PyVGMStreamError) as exc:
                values.append({"error": str(exc)})
        client.check()
    if _stamp(args) != data["stamp"]:
        raise ValueError("本地来源已变化，请刷新目录")
    for key, value in zip(keys, values, strict=True):
        if "error" not in value:
            cache.parameters.put(key, value)
    return values


def locate(scope, number):
    """按用户明确请求逐个对象搜索 ID。只读目录，保留所有命中的皮肤和位置。"""
    if type(number) is not int or not 0 <= number <= 0xFFFFFFFF:
        raise ValueError("媒体 ID 超出范围")
    request = _request(scope)
    args = prepare(replace(request, all_skins=bool(request.champion)))
    result = {}
    with ExitStack() as stack:
        client = Client(stack)
        locations, _ = query(args, client, result)
        client.check()
        if result.get("unresolved"):
            raise ValueError("该对象的媒体来源不完整")
        return [
            {"source": clip.location["source"], "skins": clip.location.get("skins", [])}
            for clip in locations.get(number, [])
        ]


def _tracks(locations, base_paths, shared_paths):
    for number, clips in locations.items():
        for clip in clips:
            loc = clip.location
            row = {
                "id": number,
                "source": loc["source"],
                "bytes": loc["bytes"],
                "type": media_kind(loc),
                "multiple": len(clips) > 1,
                "base": loc["path"].casefold() in base_paths,
            }
            if loc["path"].casefold() in shared_paths:
                row["ordinary"] = True
            for key in ("skins", "lobby", "title", "asset_id"):
                if key in loc:
                    row[key] = loc[key]
            if issue := loc.get("recovery_issue"):
                row["issue"] = issue["reason"]
            if "file" in loc:
                path = Path(loc["file"])
                if not path.is_file() or path.stat().st_size != loc["bytes"]:
                    row["issue"] = "库内文件缺失或长度异常"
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
    stamp = _stamp(prepare(_request(scope)))
    key = (stamp, relations, encode(scope))
    cached = cache.directories.get(key)
    if cached is not None:
        return cached
    result = browse(scope, relations=relations)
    body = encode(result)
    if result["stamp"] == stamp and not result["warnings"]:
        cache.directories.put(key, body)
    return body


def browse(scope, *, relations=False):
    args = prepare(_request(scope))
    stamp = _stamp(args)
    result = {}
    with ExitStack() as stack:
        client = Client(stack)
        base_paths, base_events, shared_paths = set(), set(), set()
        catalog = None
        if args.champion and is_special_alias(args.champion):
            catalog = Catalog(client, args.client.resolve(), args.locale)
        locations, links = query(args, client, result, catalog)
        prime = result.get("champion", {}).get("prime_alias")
        if prime and not args.lobby and not relations:
            try:
                shared_paths = ordinary_paths(client, catalog, args, prime, locations)
            except (ValueError, OSError, EOFError) as exc:
                result.setdefault("unresolved", []).append(
                    f"普通版共享关系未核实 {exc}"
                )
        if args.champion and any(args.skin_ids) and not args.lobby:
            try:
                _, base = read_units(client, skin_path(args.champion, 0))
                base_paths = {p.casefold() for unit in base for p in unit.bank_path}
                base_events = {(d.category, d.name, d.hash) for d in declarations(base)}
            except (ValueError, OSError, EOFError) as exc:
                result.setdefault("unresolved", []).append(f"原皮共享关系未核实 {exc}")
        if relations:
            pairs = [(n, clip) for n, clips in locations.items() for clip in clips]
            events = link_events(links, pairs)
        response = {"stamp": stamp, "warnings": result.get("unresolved", [])}
        if result.get("lobby_missing"):
            response["warnings"].append(
                "本地未找到" + "、".join(result["lobby_missing"])
            )
        if relations:
            if args.champion and len(args.skin_ids) > 1:
                events = list(_merged_events(events))
            annotate(
                events,
                prime or args.champion,
                args,
                client,
                catalog,
                result.get("versions", {}),
            )
            for e in events:
                e["base"] = (e["category"], e["name"], e["hash"]) in base_events
            response["events"] = events
        else:
            response["tracks"] = list(_tracks(locations, base_paths, shared_paths))
        client.check()
    if stamp != _stamp(args):
        raise ValueError("读取期间来源已变化，请刷新")
    return response


def ownership(scope):
    """用户需要核对归属时才展开同一英雄的其他声明。"""
    args = prepare(_request(scope))
    result = {}
    with ExitStack() as stack:
        client = Client(stack)
        query(replace(args, ownership=True), client, result)
        client.check()
    return result.get("ownership", {}).get("containers", [])
