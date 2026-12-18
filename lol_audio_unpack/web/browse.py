"""为工作台构造按位置浏览的目录与可独立加载的事件关系。"""

from collections import defaultdict
from contextlib import ExitStack, contextmanager, nullcontext
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

from ..app import Request, automatic
from ..app.collection import link_events
from ..app.layout import media_kind
from ..app.library import Objects, encode, fingerprint
from ..app.run import prepare
from ..lookup import ranges
from ..lookup.catalog import Catalog, is_special_alias
from ..lookup.events import declarations
from ..lookup.exclusive import MediaIndex
from ..lookup.lobby import asset_paths
from ..lookup.ownership import read_units, skin_path
from ..lookup.query import discover, query, select
from ..lookup.resources import Client, identity
from . import cache, music
from .interactions import annotate
from .sharing import ordinary_matches, shared_skins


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


def _source_stamp(client):
    return fingerprint(encode({str(k): v for k, v in client.stamps.items()}))


def _stamp(args, evidence=None, *, hero=None):
    with ExitStack() as stack:
        inputs = _Inputs(stack)
        if args.champion or args.map is not None:
            result = {"champion": hero} if hero else {}
            discover(args, inputs, result)
            if args.champion:
                for path in asset_paths(args.client.resolve(), args.locale):
                    inputs.track(path)
            if evidence is not None:
                evidence.update(client=inputs, result=result)
        else:
            inputs.track(args.client)
        return _source_stamp(inputs)


def checked_request(scope, stamp, evidence=None):
    if "library" in scope:
        return Request(
            client=automatic.saved_version(scope["library"]),
            offline=True,
            champion=scope.get("champion"),
            map=scope.get("map"),
            media=True,
        )
    request = _request(scope)
    if not stamp or stamp != _stamp(prepare(request), evidence):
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
    if is_special_alias(args.champion):
        from .family import classic_sharing

        return classic_sharing(scope)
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


def _scope_key(args, stamp):
    # 同一 WAD 内可能有多个声明范围，不能凭原件缓存跨范围选择位置。
    return (
        stamp,
        args.champion,
        args.map,
        tuple(args.skin_ids),
        args.category,
        args.lobby,
        args.locale,
        args.client if args.offline else None,
    )


class _SelectionReads(ranges.Reads):
    """直接读区间不经过 WAD 的 Reader，也要计入实际交付读取量。"""

    def __init__(self, stack, stamps, result):
        super().__init__(stack, stamps)
        self.result = result

    def _read(self, region, offset, length):
        data = super()._read(region, offset, length)
        self.result["range_bytes"] = self.result.get("range_bytes", 0) + len(data)
        return data


def _remember_links(scope, locations, links, result):
    if result.get("ownership_issues") or any(
        r.get("status") == "failed" for r, _ in links
    ):
        cache.relations.discard(scope)
        return
    multiple = {n: len(clips) for n, clips in locations.items() if len(clips) > 1}
    context = {
        field: result[field]
        for field in ("champion", "metadata_locale", "skin_ids", "declaration_groups")
        if field in result
    }
    if "ownership" in result:
        context["checked"] = result["ownership"]["checked"]
    cache.relations.put(scope, cache.EventLinks(links, multiple, context))


def selected_media(args, client, result, keys, evidence):
    """为精确勾选复用已核实的完整候选和事件。预览不触发音频读取。"""
    source = evidence["client"]
    stamp = _source_stamp(source)
    scope = _scope_key(args, stamp)
    positions = cache.positions.get(scope)
    links = cache.relations.get(scope)
    if links is not None and positions and all(positions.get(k) for k in keys):
        # 同一 ID 还可能有压缩、恢复或歧义位置，少一个来源就会改变文件名。
        numbers = {n for n, _ in keys}
        reads = _SelectionReads(client.stack, source.stamps, result)
        locations = {n: [] for n in numbers}
        for (number, _), position in positions.items():
            if number in numbers and position:
                locations[number].append(reads.clip(position, number))
        if all(
            len(clips) == links.multiple.get(n, 1) for n, clips in locations.items()
        ):
            client.stamps.update(source.stamps)
            result.update(evidence["result"], **links.context)
            # 按事件分目录时须保留完整声明顺序，未选事件也可能占用同名目录。
            relations = links.rows
            if not args.group_event:
                relations = tuple(
                    row for row in relations if not numbers.isdisjoint(row[1])
                )
            return locations, relations

    locations, relations = query(args, client, result)
    if result.get("unresolved"):
        raise ValueError("来源不完整，无法确认所选媒体")
    relations = tuple(relations)
    client.check()
    if _stamp(args) != stamp:
        raise ValueError("读取期间来源已变化，请刷新")
    if not args.lobby:
        cache.positions.put(scope, ranges.positions(client, locations))
        _remember_links(scope, locations, relations, result)
    return locations, relations


@contextmanager
def _audio(args, evidence, stamp, keys, *, save, payload=None):
    """日常读取优先用当前来源的内存结果。只有保存或离线使用时才访问媒体库。"""
    scope = _scope_key(args, stamp)
    positions = cache.positions.get(scope) or {}
    folder, hits = (
        automatic.stored(args, keys, **evidence) if save or args.offline else (None, {})
    )
    with ExitStack() as stack:
        client = Client(stack)
        if not args.offline:
            reads = ranges.Reads(stack, evidence["client"].stamps)
        originals = None
        selected = None
        found = None

        def lookup():
            result = {}
            locations, links = query(args, client, result)
            if _stamp(args) != stamp:
                raise ValueError("读取期间来源已变化，请刷新")
            if not result.get("unresolved"):
                cache.positions.put(scope, ranges.positions(client, locations))
            return locations, links, result

        def prepare_save():
            linked = cache.relations.get(scope)
            if linked is not None and all(positions.get(k) for k in keys):
                # 这里只复用原始事件关系，展示标签和合并后的皮肤不参与登记。
                client.stamps.update(evidence["client"].stamps)
                result = {**evidence["result"], **linked.context}
                relations = linked.rows
                clips = {p: reads.clip(positions[p], p[0]) for p in keys}
            else:
                locations, relations, result = lookup()
                clips = {p: select(locations, *p) for p in keys}
            pairs = [(n, clips[n, s]) for n, s in keys]
            return automatic.Originals(args, client, result, pairs, relations), clips

        def read(number, source):
            nonlocal originals, selected, found
            pair = number, source
            clip = hits.get(pair)
            if clip:
                try:
                    return clip.read(), clip.location, folder.name
                except FileNotFoundError:
                    if args.offline:
                        raise
            if args.offline:
                raise ValueError("媒体库中找不到这条音频的原件")
            key = (scope, number, source)
            prior = cache.probes.get(key)
            if save:
                if originals is None:
                    originals, selected = prepare_save()
                clip = selected[pair]
                # 后台任务持有本次试听的同一份字节，不受探测缓存淘汰影响。
                if payload is not None or prior is not None:
                    raw = payload if payload is not None else prior[0]
                    clip = replace(clip, load=lambda: raw)
                data = originals.read(number, clip)
                return data, clip.location, Path(originals.stats["version"]).name
            if prior is not None:
                return prior
            if found is None and positions.get(pair):
                clip = reads.clip(positions[pair], number)
            else:
                if found is None:
                    found, _, _ = lookup()
                clip = select(found, *pair)
            result = clip.read(), clip.location, None
            client.check()
            cache.probes.put(key, result)
            return result

        yield read
        client.check()
        if not args.offline:
            evidence["client"].check()


def _single(item, *, save, payload=None):
    evidence = {}
    args = prepare(checked_request(item["scope"], item["stamp"], evidence))
    pair = (item["id"], item["source"])
    with _audio(
        args, evidence, item["stamp"], [pair], save=save, payload=payload
    ) as read:
        result = read(*pair)
        if payload is not None and result[0] != payload:
            raise ValueError("试听原件与库内同一位置的内容不一致")
        return result


def listen(item, prior=None):
    """每次跳转核对来源。只有首次或缓冲已淘汰时需要读取完整原件。"""
    if "library" not in item["scope"]:
        if prior is None:
            return _single(item, save=False)
        checked_request(item["scope"], item["stamp"])
        return prior

    args = prepare(checked_request(item["scope"], item["stamp"]))
    pair = item["id"], item["source"]
    folder, hits = automatic.stored(args, [pair])
    if pair not in hits:
        raise ValueError("媒体库中找不到这条音频的原件")
    clip = hits[pair]
    loc = clip.location
    path = Objects(folder.parents[1] / "objects").path(
        loc["sha256"], lobby=bool(loc.get("lobby"))
    )
    stamp = identity(path.stat())
    if prior is not None:
        if stamp != prior[2] or loc["sha256"] != prior[1]["sha256"]:
            raise ValueError("媒体库原件已变化，请重新选择声音")
        return prior
    data = clip.read()
    if stamp != identity(path.stat()):
        raise ValueError("读取期间媒体库原件已变化")
    return data, loc, stamp


def retain(item, *, payload=None):
    """收藏或后台保存须等原件与位置索引成功提交后才返回。"""
    return _single(item, save=True, payload=payload)


def parameters(data):
    """同一批可见行只查一次目录。读取原件的流信息，不解码 PCM。"""
    from pyvgmstream import DecodeConfig, PyVGMStreamError, probe_buffer

    items = data["items"]
    if not 1 <= len(items) <= 16:
        raise ValueError("一次可查 1 至 16 个音频位置")
    evidence = {}
    args = prepare(checked_request(data["scope"], data["stamp"], evidence))
    save = data.get("save") is True and not args.offline
    scope = _scope_key(args, data["stamp"])
    keys = [(scope, item["id"], item["source"]) for item in items]
    known = [cache.parameters.get(k) for k in keys]
    if not save and all(known):
        return known
    config = DecodeConfig(ignore_loop=True)
    values = []
    pairs = [(i["id"], i["source"]) for i in items]
    with _audio(args, evidence, data["stamp"], pairs, save=save) as read:
        for item, previous in zip(items, known, strict=True):
            if previous and not save:
                values.append(previous)
                continue
            available = False
            try:
                number = item["id"]
                raw, location, _ = read(number, item["source"])
                available = True
                if previous:
                    values.append(previous)
                    continue
                ext = "ogg" if location.get("lobby") else "wem"
                info = probe_buffer(raw, filename_hint=f"{number}.{ext}", config=config)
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
                values.append({"error": str(exc), "saveError": save and not available})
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
                row["issue"] = issue["reason"]
            else:
                if loc.get("wad") in archives and loc["bytes"]:
                    row["position"] = position_id(number, clip, path)
                if comparison is not None:
                    comparison.add(number, clip, row)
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
    scope = dict(scope)
    previous = scope.pop("known_stamp", None)
    combined = scope.pop("with_events", False) is True and not relations
    stamp = _stamp(prepare(_request(scope)))
    # 手动刷新只需核对文件身份，未变化时不再查询、传输整份目录。
    if not relations and previous == stamp:
        return encode({"stamp": stamp})
    key = (stamp, relations, combined, encode(scope))
    cached = cache.directories.get(key)
    if cached is not None:
        return cached
    result = browse(scope, relations=relations, combined=combined, stamp=stamp)
    body = encode(result)
    if result["stamp"] == stamp and not result["warnings"]:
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
                    warnings.append(f"无法核实共用声音，保留各来源。{exc}")
                    continue
                if digest not in digests:
                    digests[digest] = group
                    group += 1
                for row in rows:
                    row["audio_group"] = digests[digest]


def family_media(data):
    """两种模式分别查事件和位置，只为本次联合浏览标记相同原件。"""
    base = {"client": data["client"], "locale": data["locale"]}
    scopes = [
        dict(base, champion=data[mode], skin_ids=data[mode + "_skins"])
        for mode in ("champion", "classic")
    ]
    if any(not s["skin_ids"] for s in scopes):
        raise ValueError("请选择两种模式各自的皮肤")
    with ExitStack() as stack:
        client = Client(stack)
        catalog = Catalog(client, Path(base["client"]).resolve(), base["locale"])
        classic = catalog.find(data["classic"])
        if classic.get("prime_alias") != data["champion"]:
            raise ValueError("普通与经典英雄的对应关系已变化，请重新选择")
        comparison = _Comparison(client)
        results = [
            browse(scope, combined=True, comparison=comparison) for scope in scopes
        ]
        comparison.mark(results[0]["warnings"])
        client.check()
        for scope, result in zip(scopes, results, strict=True):
            checked_request(scope, result["stamp"])
        return results


def browse(scope, *, relations=False, combined=False, stamp=None, comparison=None):
    args = prepare(_request(scope))
    stamp = stamp or _stamp(args)
    key = _scope_key(args, stamp)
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
            catalog = Catalog(client, args.client.resolve(), args.locale)
        locations, links = query(args, client, result, catalog)
        prime = result.get("champion", {}).get("prime_alias")
        if prime and not args.lobby and not relations and comparison is None:
            try:
                shared_media = ordinary_matches(client, catalog, args, prime, locations)
            except (ValueError, OSError, EOFError) as exc:
                result.setdefault("unresolved", []).append(
                    f"普通版共享关系未核实 {exc}"
                )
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
                result.setdefault("unresolved", []).append(f"原皮共享关系未核实 {exc}")
        response = {"stamp": stamp, "warnings": result.get("unresolved", [])}
        if result.get("lobby_missing"):
            response["warnings"].append(
                "本地未找到" + "、".join(result["lobby_missing"])
            )
        if not relations:
            response["tracks"] = list(
                _tracks(locations, base_paths, shared_media, comparison, client, result)
            )
            if args.lobby:
                for row in response["tracks"]:
                    if origin := automatic.origin_for(
                        args, client, result, lobby_source=row["source"]
                    ):
                        row["origin"] = origin
            else:
                music.mark_fragments(client, locations, response["tracks"])
                response["origin"] = automatic.origin_for(args, client, result)
        if relations or combined:
            try:
                pairs = [(n, clip) for n, clips in locations.items() for clip in clips]
                links = tuple(links)
                events = link_events(links, pairs)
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
            except Exception as exc:
                if not combined:
                    raise
                response["events"] = []
                response["warnings"].append(f"事件读取失败，已保留媒体目录。{exc}")
        client.check()
        if not response["warnings"]:
            positions = ranges.positions(client, locations)
    if stamp != _stamp(args):
        raise ValueError("读取期间来源已变化，请刷新")
    if not response["warnings"]:
        cache.positions.put(key, positions)
        if relations or combined:
            _remember_links(key, locations, links, result)
    else:
        cache.relations.discard(key)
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
