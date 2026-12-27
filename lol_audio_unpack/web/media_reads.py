"""按用户选中的来源读取原件，复用已核实的目录、事件与探测结果。"""

import sqlite3
from contextlib import ExitStack, contextmanager
from dataclasses import replace
from functools import partial
from pathlib import Path

from ..app import automatic, diagnostics, file_jobs
from ..app.library import Objects
from ..app.run import prepare
from ..lookup import ranges
from ..lookup.game_files import GamePath
from ..lookup.query import query, select
from ..lookup.resources import Client, identity
from ..messages import error, error_fields
from . import cache
from .manifest_sessions import check_cancelled
from .media_scope import (
    active_supplement,
    checked_request,
    input_stamp,
    scope_key,
    scope_stamp,
)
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
    check_cancelled()
    if scope_stamp(args) != stamp:
        raise error("source_changed")
    if not args.lobby:
        cache.positions.put(scope, ranges.positions(client, locations))
        remember_links(scope, locations, relations, result)
    return locations, relations


def _lookup(args, client, stamp, scope):
    result = {}
    locations, links = query(args, client, result)
    check_cancelled()
    if scope_stamp(args) != stamp:
        raise error("source_changed")
    if not result.get("unresolved"):
        cache.positions.put(scope, ranges.positions(client, locations))
    return locations, links, result


def _media(args):
    if isinstance(args.client, GamePath):
        return args.client.tree.media
    return None


def _generation(args):
    media = _media(args)
    return media.cache.library_generation if media else None


def _selection(args, evidence, stamp, scope, keys, client, save):
    """按原选择核对位置。登记事件时还必须有同一来源已解析的完整关系。"""
    positions = cache.positions.get(scope) or {}
    linked = cache.relations.get(scope) if save else None
    if (not save or linked is not None) and all(positions.get(k) for k in keys):
        client.stamps.update(evidence["client"].stamps)
        reads = ranges.Reads(client.stack, client.stamps)
        clips = {p: reads.clip(positions[p], p[0]) for p in keys}
        if not save:
            return clips, {}, None
        result = {**evidence["result"], **linked.context}
        relations = linked.rows
        errors = {}
    else:
        locations, relations, result = _lookup(args, client, stamp, scope)
        clips, errors = {}, {}
        for pair in keys:
            try:
                clips[pair] = select(locations, *pair)
            except ValueError as exc:
                errors[pair] = exc
    store = None
    if save and clips:
        pairs = [(n, clip) for (n, _), clip in clips.items()]
        store = automatic.Originals(args, client, result, pairs, relations)
    return clips, errors, store


def _loads(args, client, group, store, buffers):
    """按同一批位置规划，错误仍由各位置按请求顺序领取。"""
    if store:
        pairs = []
        buffered = {}
        for pair, clip in group:
            if (data := buffers.get(pair)) is not None:
                buffered[len(pairs)] = data
                clip = replace(clip, load=lambda raw=data: raw)
            pairs.append((pair[0], clip))
        return store.prepare_group(pairs, partial, buffered=buffered)
    media = _media(args)
    reads = media.prepare(group) if media else {}
    return [
        partial(reads[pair].read, client) if pair in reads else clip.read
        for pair, clip in group
    ]


def _registered(args, evidence, keys, save, generation):
    """保存和离线读必须查库。官方清单允许在试听时只读查找已有位置。"""
    if save or args.offline:
        return automatic.stored(args, keys, **evidence)
    if generation is not None:
        try:
            return automatic.stored(args, keys, **evidence)
        except OSError, sqlite3.Error, ValueError:
            # 只读探测时未能取得位置就继续查目标清单。已找到的原件仍须通过内容校验。
            pass
    return None, {}


@contextmanager
def _audio(args, evidence, stamp, keys, *, save, payload=None):
    """本地游戏目录保留原读取约束。只有已核实的 CDN 会话可只读复用当前库。"""
    scope = scope_key(args, stamp)
    generation = _generation(args)
    folder, hits = _registered(args, evidence, keys, save, generation)
    if proof := active_supplement(args):
        # 必须先按当前选择找回已核实的位置，不能让旧版登记绕过这次来源复核。
        hits = {k: v for k, v in hits.items() if k[0] not in proof.ids}
    if hits and isinstance(args.client, GamePath):
        # 全查得到的跨组摘要与外部证据无关。位置淘汰时也要重新确认能否用旧登记。
        positions = cache.positions.get(scope) or {}
        hits = {
            pair: clip
            for pair, clip in hits.items()
            if (position := positions.get(pair))
            and (
                not (span := position[3])
                or not span.expected
                or span.expected == clip.location["sha256"]
            )
        }
    with ExitStack() as stack:
        client = Client(stack)
        loads = {}
        buffers = {}
        probed = {}
        selected = errors = originals = None
        for pair in keys:
            # 后台保存持有本次试听的同一份字节，不受探测缓存淘汰影响。
            if payload is not None:
                buffers[pair] = payload
            elif prior := cache.probes.get((scope, generation, *pair)):
                if save:
                    buffers[pair] = prior[0]
                else:
                    probed[pair] = prior

        def prepare_group(first):
            nonlocal selected, errors, originals
            if selected is None:
                selected, errors, originals = _selection(
                    args, evidence, stamp, scope, keys, client, save
                )
            if first in errors:
                raise errors[first]
            remaining = [
                (p, c)
                for p, c in selected.items()
                if p == first or (p not in hits and p not in probed)
            ]
            group = next(
                file_jobs.blocks(remaining, lambda row: row[1].location["bytes"])
            )
            jobs = _loads(args, client, group, originals, buffers)
            for (pair, clip), job in zip(group, jobs, strict=True):
                loads[pair] = job, clip.location
                selected.pop(pair)

        def read(number, source):
            pair = number, source
            if clip := hits.get(pair):
                try:
                    return (
                        clip.read(),
                        clip.location,
                        folder.name if save or args.offline else generation,
                    )
                except FileNotFoundError:
                    if args.offline:
                        raise
            if args.offline:
                raise error("library_track_missing")
            key = scope, generation, number, source
            if pair in probed:
                return probed[pair]
            if pair not in loads:
                prepare_group(pair)
            load, location = loads.pop(pair)
            data = load()
            client.check()
            if save:
                return data, location, Path(originals.stats["version"]).name
            result = data, location, generation
            check_cancelled()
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
        request = checked_request(item["scope"], item["stamp"])
        if prior[2] is not _generation(request):
            return _single(item, save=False)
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
    scope = scope_key(args, data["stamp"]), _generation(args)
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
            check_cancelled()
            available = False
            try:
                raw, location, _ = read(*pair)
                available = True
                value = known[pair] or _probe_info(raw, location, pair[0], config)
            except (OSError, EOFError, ValueError, PyVGMStreamError) as exc:
                check_cancelled()
                value = _probe_error(exc, save and not available)
            for index in indices:
                values[index] = value
    check_cancelled()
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
