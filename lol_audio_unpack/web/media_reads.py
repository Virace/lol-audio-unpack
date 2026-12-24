"""按用户选中的来源读取原件，复用已核实的目录、事件与探测结果。"""

from contextlib import ExitStack, contextmanager
from dataclasses import replace
from pathlib import Path

from ..app import automatic, diagnostics
from ..app.library import Objects
from ..app.run import prepare
from ..lookup import ranges
from ..lookup.query import query, select
from ..lookup.resources import Client, identity
from ..messages import error, error_fields
from . import cache
from .media_scope import checked_request, input_stamp, scope_key, scope_stamp
from .positions import media_position


class _SelectionReads(ranges.Reads):
    """直接读区间不经过 WAD 句柄，也要计入实际交付读取量。"""

    def __init__(self, stack, stamps, result):
        super().__init__(stack, stamps)
        self.result = result

    def _read(self, region, offset, length):
        data = super()._read(region, offset, length)
        self.result["range_bytes"] = self.result.get("range_bytes", 0) + len(data)
        return data


def remember_links(scope, locations, links, result):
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
    stamp = input_stamp(source, args)
    scope = scope_key(args, stamp)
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
        raise error("selection_source_incomplete")
    relations = tuple(relations)
    client.check()
    if scope_stamp(args) != stamp:
        raise error("source_changed")
    if not args.lobby:
        cache.positions.put(scope, ranges.positions(client, locations))
        remember_links(scope, locations, relations, result)
    return locations, relations


def _lookup(args, client, stamp, scope):
    result = {}
    locations, links = query(args, client, result)
    if scope_stamp(args) != stamp:
        raise error("source_changed")
    if not result.get("unresolved"):
        cache.positions.put(scope, ranges.positions(client, locations))
    return locations, links, result


def _save_candidates(locations, keys):
    """同批可见位置可能只有一条失效。登记时只关联已核实的位置。"""
    clips, unavailable = {}, {}
    for pair in keys:
        try:
            clips[pair] = select(locations, *pair)
        except ValueError as exc:
            unavailable[pair] = exc
    return clips, unavailable


@contextmanager
def _audio(args, evidence, stamp, keys, *, save, payload=None):
    """日常读取优先用当前来源的内存结果。只有保存或离线使用时才访问媒体库。"""
    scope = scope_key(args, stamp)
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
        unavailable = None
        found = None

        def prepare_save():
            linked = cache.relations.get(scope)
            if linked is not None and all(positions.get(k) for k in keys):
                # 这里只复用原始事件关系，展示标签和合并后的皮肤不参与登记。
                client.stamps.update(evidence["client"].stamps)
                result = {**evidence["result"], **linked.context}
                relations = linked.rows
                clips = {p: reads.clip(positions[p], p[0]) for p in keys}
                errors = {}
            else:
                locations, relations, result = _lookup(args, client, stamp, scope)
                clips, errors = _save_candidates(locations, keys)
            if not clips:
                return None, clips, errors
            pairs = [(n, clip) for (n, _), clip in clips.items()]
            store = automatic.Originals(args, client, result, pairs, relations)
            return store, clips, errors

        def read(number, source):
            nonlocal originals, selected, unavailable, found
            pair = number, source
            clip = hits.get(pair)
            if clip:
                try:
                    return clip.read(), clip.location, folder.name
                except FileNotFoundError:
                    if args.offline:
                        raise
            if args.offline:
                raise error("library_track_missing")
            key = (scope, number, source)
            prior = cache.probes.get(key)
            if save:
                if selected is None:
                    originals, selected, unavailable = prepare_save()
                if pair in unavailable:
                    raise unavailable[pair]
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
                    found, _, _ = _lookup(args, client, stamp, scope)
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
            raise error("preview_original_mismatch")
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
        raise error("library_track_missing")
    clip = hits[pair]
    loc = clip.location
    path = Objects(folder.parents[1] / "objects").path(
        loc["sha256"], lobby=bool(loc.get("lobby"))
    )
    stamp = identity(path.stat())
    if prior is not None:
        if stamp != prior[2] or loc["sha256"] != prior[1]["sha256"]:
            raise error("library_original_changed")
        return prior
    data = clip.read()
    if stamp != identity(path.stat()):
        raise error("library_original_changed")
    return data, loc, stamp


def retain(item, *, payload=None):
    """收藏或后台保存须等原件与位置索引成功提交后才返回。"""
    return _single(item, save=True, payload=payload)


def _probe_error(exc, save_error):
    request_id = diagnostics.request_id()
    diagnostics.background("parameters", request_id, exc)
    return {**error_fields(exc), "request_id": request_id, "saveError": save_error}


def parameters(data):
    """同一批可见行只查一次目录。读取原件的流信息，不解码 PCM。"""
    from pyvgmstream import DecodeConfig, PyVGMStreamError

    items = data["items"]
    if not isinstance(items, list) or not 1 <= len(items) <= 16:
        raise error("probe_count_invalid")
    evidence = {}
    args = prepare(checked_request(data["scope"], data["stamp"], evidence))
    save = data.get("save") is True and not args.offline
    scope = scope_key(args, data["stamp"])
    # 先验证再查缓存，避免布尔值或浮点数命中同值的整数 ID。
    values = [None] * len(items)
    pending = {}
    known = {}
    for index, item in enumerate(items):
        try:
            pair = media_position(item)
        except ValueError as exc:
            values[index] = _probe_error(exc, save)
            continue
        if pair not in known:
            known[pair] = cache.parameters.get((scope, *pair))
        if known[pair] and not save:
            values[index] = known[pair]
        else:
            pending.setdefault(pair, []).append(index)
    if not pending:
        return values
    config = DecodeConfig(ignore_loop=True)
    with _audio(args, evidence, data["stamp"], pending, save=save) as read:
        for pair, indices in pending.items():
            available = False
            try:
                raw, location, _ = read(*pair)
                available = True
                value = known[pair] or _probe_info(raw, location, pair[0], config)
            except (OSError, EOFError, ValueError, PyVGMStreamError) as exc:
                value = _probe_error(exc, save and not available)
            for index in indices:
                values[index] = value
    for pair, indices in pending.items():
        value = values[indices[0]]
        if "error" not in value:
            cache.parameters.put((scope, *pair), value)
    return values


def _probe_info(raw, location, number, config):
    from pyvgmstream import PyVGMStreamError, probe_buffer

    ext = "ogg" if location.get("lobby") else "wem"
    try:
        info = probe_buffer(raw, filename_hint=f"{number}.{ext}", config=config)
    except (ValueError, PyVGMStreamError) as exc:
        raise error("audio_decode_failed", type(exc), media_id=number) from exc
    if info.sample_rate <= 0 or info.play_samples <= 0:
        raise error("duration_unavailable")
    return {
        "duration": info.play_samples / info.sample_rate,
        "rate": info.sample_rate,
        "channels": info.channels,
        "format": info.sample_format.name,
    }
