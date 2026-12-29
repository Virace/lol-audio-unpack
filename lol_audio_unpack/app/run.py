"""各入口共用的操作执行与结果。"""

from contextlib import ExitStack
from dataclasses import replace
from functools import partial
from time import perf_counter

from ..lookup.query import describe, display_location, query, select
from ..lookup.resources import Client
from ..messages import error, error_fields, using_language
from .delivery import deliver
from .report import (
    compact,
    exception_details,
    failure,
    has_incomplete_results,
    progress,
    relations_report,
)
from .request import Request, prepare


def _ambiguous(clips):
    return len(clips) > 1 and not all(clip.location.get("lobby") for clip in clips)


def multiple_sources(locations) -> int:
    """统计有歧义的媒体编号。大厅三种 OGG 按英雄编号归组，彼此不冲突。"""
    return sum(_ambiguous(clips) for clips in locations.values())


def _media_problems(result, locations, multiple):
    """查询中需要用户再选来源的编号按 ID 计数。批量交付已有全部位置，无需再选。"""
    counts = result.setdefault("issue_counts", {})
    if multiple:
        counts["media_source_required"] = multiple
    if missing := sum(not clips for clips in locations.values()):
        counts["media_candidate_missing"] = missing
    examples = result.setdefault("issue_examples", [])
    for number, clips in locations.items():
        if not clips or _ambiguous(clips):
            try:
                select(locations, number, None)
            except ValueError as exc:
                examples.append({"id": number, **error_fields(exc)})
            if len(examples) >= 3:
                break


def _report_query(args, result, locations, *, streaming):
    multiple = multiple_sources(locations)
    if (
        args.audit
        or (args.unified and args.batch)
        or args.summary
        or args.changes_only
        or args.export
        or "target" in result
    ):
        result.update(
            ids=len(locations),
            positions=sum(len(v) for v in locations.values()),
            multiple_sources=multiple,
        )
        if args.lobby or result.get("scope", {}).get("lobby"):
            result["lobby_positions"] = sum(
                "lobby" in c.location for clips in locations.values() for c in clips
            )
        if any(
            "recovery_issue" in c.location
            for clips in locations.values()
            for c in clips
        ):
            result["status"] = "partial"
    elif (
        not streaming
        and args.events is None
        and args.champions is None
        and not args.skins
    ):
        if args.unified and args.single_delivery:
            describe({args.select: locations.get(args.select, [])}, result)
        else:
            describe(locations, result)
    if multiple or not all(locations.values()):
        if args.unified and not (
            args.single_delivery
            or args.export
            or args.collect
            or args.compare
            or args.audit
        ):
            _media_problems(result, locations, multiple)
        result["status"] = "partial"
    if result.get("unresolved"):
        result["status"] = "partial"


def _audit(args, result, client, locations, relations):
    from .collection import selected
    from .manifest import link_events

    pairs = selected(args, locations, result)
    relations_report(link_events(relations, pairs), result)
    result["unavailable"] = sum("recovery_issue" in clip.location for _, clip in pairs)
    client.check()
    if has_incomplete_results(result, result["unavailable"]):
        result["status"] = "partial"


def _deliver_one(
    args, result, client, locations, relations, elapsed, *, wav_buffer, on_pcm
):
    clip = select(locations, args.select, args.source)
    result["selected"] = display_location(clip.location)
    args.input_ext = "ogg" if clip.location.get("lobby") else "wem"
    if args.input_ext == "ogg" and args.wem and args.wem.suffix.lower() != ".ogg":
        raise error("lobby_original_extension")
    if not args.offline and (
        args.wem or args.wav or args.play or on_pcm or wav_buffer is not None
    ):
        from .automatic import Originals

        originals = Originals(args, client, result, [(args.select, clip)], relations)
        data = originals.read(args.select, clip)
    else:
        # 本机工作台的 PCM 首块探测同样只读，不为复用原件建立自动版本。
        prepared = args.client.tree.media.prepare([(0, clip)]) if clip.span else {}
        data = prepared[0].read(client) if 0 in prepared else clip.read()
    client.check()
    result.update(wem_ms=elapsed(), status="ok")
    deliver(
        data,
        args,
        result,
        elapsed,
        client.check,
        wav_buffer=wav_buffer,
        on_pcm=on_pcm,
    )


def execute(
    args,
    result,
    elapsed,
    on_progress,
    catalog=None,
    version=None,
    *,
    wav_buffer=None,
    on_pcm=None,
    decoders=None,
    products=None,
):
    # 列表和参数探测不创建媒体库。仅在取用原件时打开写入路径。
    with ExitStack() as stack:
        client = Client(stack)
        try:
            if args.offline:
                from .collection import query_offline

                locations, relations = query_offline(args, result)
            else:
                if args.unified and catalog is None and "target" not in result:
                    from .target_checks import preflight

                    catalog = preflight(args, client, result)
                locations, relations = query(args, client, result, catalog)
            client.check()
            _report_query(args, result, locations, streaming=on_pcm is not None)
            result.update(query_wad_bytes=client.bytes_read, query_ms=elapsed())
            if args.audit:
                _audit(args, result, client, locations, relations)
                return
            if not args.select_ids and not (
                args.collect or args.compare or args.export
            ):
                return
            if result.get("unresolved") and not args.offline:
                raise error("selection_incomplete")
            if args.export:
                from .export import export_files

                export_files(
                    args,
                    client,
                    locations,
                    result,
                    elapsed,
                    on_progress,
                    relations=relations,
                    decoders=decoders,
                    products=products,
                )
                return
            if args.collect or args.compare:
                from .collection import batch

                batch(args, client, locations, relations, result, on_progress, version)
                if args.changes_only:
                    result["changes"] = [
                        row
                        for row in result["changes"]
                        if row["content"] != "same"
                        or row.get("relations_changed") is not False
                        or row.get("skins_changed")
                    ]
                return
            _deliver_one(
                args,
                result,
                client,
                locations,
                relations,
                elapsed,
                wav_buffer=wav_buffer,
                on_pcm=on_pcm,
            )
        finally:
            result["wad_bytes"] = client.bytes_read
            if args.unified and not args.web_selection and "relations" in result:
                exception_details(result)
            if args.summary:
                compact(result)
            missing = result.get("lobby_missing") and not args.select_ids
            if (missing or result.get("issues")) and result.get("status") == "ok":
                result["status"] = "partial"


def _preview_request(request: Request, wav_buffer, on_pcm) -> Request:
    if wav_buffer is not None and on_pcm is not None:
        raise error("preview_mode_conflict")
    if (
        request.select is None
        or request.batch
        or request.play
        or request.wem
        or request.wav
    ):
        raise error("preview_selection_invalid")
    return replace(request, pcm=True)


def run(request: Request, on_progress=None, *, wav_buffer=None, on_pcm=None):
    """无效请求抛出 ValueError，执行失败或取消时保留已完成部分。

    单条试听可提供内存流接收完整 WAV，或用 on_pcm 在解码器关闭前按需读取。
    """
    return execute_request(request, on_progress, wav_buffer=wav_buffer, on_pcm=on_pcm)


def execute_request(request, on_progress, *, wav_buffer=None, on_pcm=None, cli=False):
    """命令行与 Python API 共用请求流程。嵌入调用无需提供多进程启动保护。"""
    with using_language(request.language):
        if wav_buffer is not None or on_pcm is not None:
            request = _preview_request(request, wav_buffer, on_pcm)
        return run_prepared(
            prepare(request), on_progress, wav_buffer=wav_buffer, on_pcm=on_pcm, cli=cli
        )


def run_prepared(args, on_progress, *, wav_buffer=None, on_pcm=None, cli=False):
    """消费校验完成并已绑定本次来源的请求。终端可在打开清单前完成参数检查。"""
    start = perf_counter()

    def elapsed():
        return round((perf_counter() - start) * 1000, 3)

    # 保留原始英雄输入及既有单选字段，实际来源另由查询结果说明。
    selection = _selection(args, on_progress)
    result = {"request": selection, "status": "ok"}
    try:
        if args.collect and not args.unified:
            from .paths import settings

            if settings().get("moving"):
                raise error("baseline_migration_pending")
        if args.export and not args.unified:
            from .paths import prepare_output

            prepare_output(args.export, needs_library=not args.offline)
        with ExitStack() as stack:
            if args.unified:
                from .preflight import prepare_delivery

                result["stage"] = "preflight"
                prepare_delivery(args, stack)
                result.pop("stage")
            dispatch = execute
            merge = False
            if cli and args.export:
                # 新命令与工作台普通导出按同一格式的完整成品归并。CLI 仍禁止自动改名。
                merge = args.unified and not (args.group_event or args.filename)
                if merge:
                    from .products import Products

                    dispatch = partial(
                        dispatch, products=Products(merge=True, automatic=False)
                    )
                if args.format in {"wav", "both"}:
                    from .file_jobs import Decoders

                    dispatch = partial(dispatch, decoders=Decoders(stack))
            if args.multiple:
                from .tasks import run_targets

                run_targets(
                    args, result, elapsed, dispatch, on_progress, family_order=merge
                )
            else:
                dispatch(
                    args,
                    result,
                    elapsed,
                    on_progress,
                    wav_buffer=wav_buffer,
                    on_pcm=on_pcm,
                )
    except KeyboardInterrupt:
        result["status"] = "cancelled"
    except Exception as exc:  # noqa: BLE001  保留各格式库的失败类型和已完成的交付。
        failure(result, exc)
    result["total_ms"] = elapsed()
    progress(
        on_progress, result, "finished", status=result["status"], ms=result["total_ms"]
    )
    return result


def _selection(args, on_progress):
    """保持旧 JSON 的字段集合，任务内的执行标记和库位置不作为调用方输入。"""
    hidden = {"unified", "web_selection", "keep_ogg", "explicit_lobby", "lobby_kinds"}
    values = {k: v for k, v in vars(args).items() if k not in hidden}
    return dict(
        values, skin=args.skin, select=args.select, progress=on_progress is not None
    )
