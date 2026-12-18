"""各入口共用的请求校验、执行与结果。"""

import re
from collections.abc import Sequence
from contextlib import ExitStack
from dataclasses import dataclass, replace
from pathlib import Path
from time import perf_counter

from ..lookup.catalog import is_special_alias
from ..lookup.query import describe, query, select
from ..lookup.resources import Client
from .delivery import SAMPLE_FORMATS, deliver
from .report import compact, failure, progress, relations_report


@dataclass(kw_only=True)
class Request:
    """一次操作的输入。编号可多选，未指定与空关键词分别表示不查询和列出全部。"""

    client: Path
    champion: str | None = None
    map: int | None = None
    skin_ids: Sequence[int] = ()
    all_skins: bool = False
    ownership: bool = False
    target: Sequence[str] | None = None
    all_champions: bool = False
    locale: str | None = None
    all_maps: bool = False
    category: str | None = None
    champions: str | None = None
    skins: bool = False
    search: str | None = None
    events: str | None = None
    event: str | None = None
    media: bool = False
    select_ids: Sequence[int] = ()
    source: str | None = None
    wem: Path | None = None
    pcm: bool = False
    play: bool = False
    wav: Path | None = None
    export: Path | None = None
    format: str | None = None
    sample_format: str = "pcm16"
    input_ext: str = "wem"
    group_type: bool = False
    group_event: bool = False
    filename: str | None = None
    hardlink: bool = False
    # None 沿用显式命令行目标的按对象子目录。False 表示本次明确要求平铺。
    organized: bool | None = None
    include_version: bool | None = None
    ignore_revision: bool = False
    descriptive: bool = False
    preferred_events: dict | None = None
    layout_skin_ids: Sequence[int] = ()
    prefix_lobby: bool = False
    lobby: bool = False
    collect: Path | None = None
    audit: bool = False
    compare: Path | None = None
    offline: bool = False
    jobs: int | None = None
    snapshot: str | None = None
    summary: bool = False
    changes_only: bool = False

    @property
    def skin(self):
        return self.skin_ids[0] if self.skin_ids else None

    @property
    def select(self):
        return self.select_ids[0] if len(self.select_ids) == 1 else None

    @property
    def multiple(self):
        return bool(self.target or self.all_champions or self.all_maps)

    @property
    def batch(self):
        return bool(
            self.multiple or self.collect or self.compare or self.audit or self.export
        )


def prepare(request):
    """每次构造独立的有效选项，补全默认值，不改动调用方或上一次的选择。"""
    args = replace(
        request,
        skin_ids=sorted(set(request.skin_ids or ())),
        select_ids=list(dict.fromkeys(request.select_ids)),
        target=list(request.target) if request.target else None,
    )
    if not args.offline and args.client.is_file():
        raise ValueError("请选择英雄联盟客户端目录，不支持独立音频包")
    modes = (
        args.champions is not None,
        args.skins,
        args.search is not None,
        args.events is not None,
        args.event is not None,
        args.media,
    )
    if sum(modes) > 1:
        raise ValueError("一次只能选择一种查询方式")
    actions = (
        args.collect is not None,
        args.audit,
        args.compare is not None,
        args.offline,
    )
    if sum(actions) > 1:
        raise ValueError("入库、审计、核对和离线读取不能同时使用")
    if args.format not in (None, "wem", "wav", "both"):
        raise ValueError("导出格式需为 wem、wav 或 both")
    if args.sample_format not in SAMPLE_FORMATS:
        raise ValueError("未知的 WAV 采样格式")
    if (args.group_type or args.group_event or args.filename) and not args.export:
        raise ValueError("输出分组和文件名仅适用于独立导出")
    if args.hardlink and (not args.export or args.format == "wav"):
        raise ValueError("硬链接只用于导出原始音频")
    if args.filename and args.multiple:
        raise ValueError("自定义文件名只适用于单个对象中的一条音频")
    if args.lobby and (
        args.offline
        or args.category not in (None, "Lobby")
        or args.event
        or args.skins
        or args.champions is not None
        or args.events is not None
        or args.search is not None
        or not (
            args.champion
            or args.all_champions
            or any(not t.lower().startswith("map:") for t in args.target or ())
        )
    ):
        raise ValueError(
            "大厅音频仅适用于客户端英雄的媒体查询，可用 --category Lobby 单独查看"
        )
    if args.lobby:
        args.media = True
    if args.search is not None:
        if not args.search.strip() or not (args.champion or args.offline):
            raise ValueError(
                "--search 需要指定英雄或读取媒体库中的英雄目录，技能关键词不能为空"
            )
        args.events = ""
    if args.format and not args.export:
        raise ValueError("--format 只适用于 --export")
    if args.export:
        if (
            args.collect
            or args.compare
            or args.audit
            or args.wem
            or args.wav
            or args.play
            or args.pcm
        ):
            raise ValueError("--export 不能与入库、核对、审计或单条交付同时使用")
        args.format = args.format or "wem"
    if args.changes_only and (not args.compare or args.summary):
        raise ValueError("--changes-only 需搭配 --compare，不能和 --summary 同用")
    if args.audit and (args.event or args.select_ids):
        raise ValueError("--audit 检查所选对象或分类，不能限定事件或媒体 ID")
    if args.batch and args.event is None and args.events is None:
        args.media = True
    if args.summary and not (args.batch or args.media):
        raise ValueError("--summary 和 --progress 适用于批量任务或媒体目录")
    if args.summary and (
        args.wem
        or args.pcm
        or args.play
        or args.wav
        or (args.offline and not args.export)
    ):
        raise ValueError("--summary 只用于本地媒体目录和批量任务")
    if args.snapshot is not None and (
        not (args.collect or args.compare or args.offline)
        or not re.fullmatch("[a-z0-9][a-z0-9_-]{0,63}", args.snapshot)
    ):
        raise ValueError(
            "--snapshot 用于入库、核对或离线读取，名称限 1 至 64 个小写字母、数字、短横线或下划线，以字母或数字开头"
        )
    if args.skin is not None and args.skin < 0:
        raise ValueError("皮肤序号不能为负")
    if args.skin_ids and args.all_skins:
        raise ValueError("不能同时指定 --skin 和 --all-skins")
    if (len(args.skin_ids) > 1 or args.all_skins) and not args.media:
        raise ValueError("多皮肤查询需用 --media")
    if (args.skins or args.ownership or args.all_skins) and not args.champion:
        raise ValueError("需要指定英雄")
    if args.champions is not None or args.skins:
        if (args.champions is not None and args.champion) or any(
            (
                args.map is not None,
                args.skin_ids,
                args.ownership,
                args.category,
                args.offline,
                args.collect,
                args.export,
                args.audit,
                args.compare,
                args.select_ids,
                args.source,
                args.pcm,
                args.wav,
                args.wem,
                args.jobs is not None,
                args.play,
                args.multiple,
            )
        ):
            raise ValueError("名单查询仅接受客户端、语言和相应的英雄或关键词")
        if args.champion and not (
            args.champion.isalnum() or is_special_alias(args.champion)
        ):
            raise ValueError("请用英雄内部名查询")
        return args
    if args.multiple:
        if (args.target and (args.all_champions or args.all_maps)) or any(
            (
                not args.media,
                args.offline,
                args.champion,
                args.map is not None,
                args.skin_ids,
                args.select_ids,
                args.wem,
                args.wav,
                args.pcm,
                args.play,
            )
        ):
            raise ValueError("请使用 --target 或全量选项，不能另选对象或单条媒体")
    elif args.offline:
        if (
            args.locale is not None
            or args.category is not None
            or args.ownership
            or args.all_skins
        ):
            raise ValueError("--offline 请在已入库的范围内选择目标、皮肤或事件")
        if args.map is not None and (
            args.map < 0 or args.champion or args.skin is not None
        ):
            raise ValueError("--map 需要非负地图编号，不能和英雄或皮肤一起使用")
        if args.event is None and args.events is None:
            args.media = True
    elif args.map is not None:
        if args.map < 0 or args.champion is not None or args.skin is not None:
            raise ValueError("--map 需要非负地图编号，不能和英雄或皮肤一起使用")
    elif not args.champion or not (
        args.champion.isalnum() or is_special_alias(args.champion)
    ):
        raise ValueError("请使用英雄内部名或 --map 地图编号")
    else:
        args.skin_ids = args.skin_ids or [0]
    if not args.media and args.event is None and args.events is None:
        raise ValueError("请选择 --event、--events 或 --media")
    if args.event == "" or args.category == "" or args.source == "":
        raise ValueError("事件名、分类和来源不能为空")
    if args.source and args.select is None:
        raise ValueError("--source 需与 --select 一起使用")
    if args.events is not None and (
        args.select_ids or args.collect or args.compare or args.audit or args.export
    ):
        raise ValueError("--events 只查原名，请用 --event 或 --media 选择媒体")
    exporting = bool(args.wem or args.wav or args.pcm or args.play)
    if args.collect or args.compare:
        if exporting:
            raise ValueError("批量入库和核对不能与单条交付同时使用")
        if args.jobs is None:
            args.jobs = 1
        if not 1 <= args.jobs <= 8:
            raise ValueError("--jobs 需为 1 至 8")
    elif args.jobs is not None:
        raise ValueError("--jobs 只适用于 --collect 或 --compare")
    elif not args.export and len(args.select_ids) > 1:
        raise ValueError("多条选择只适用于 --export、--collect 或 --compare")
    elif not args.export and (args.select is not None) != exporting:
        raise ValueError("--select 需与 --wem、--pcm、--play 或 --wav 一起使用")
    if args.wem and args.wav and args.wem.resolve() == args.wav.resolve():
        raise ValueError("WEM 与 WAV 需要不同的输出路径")
    return args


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
):
    # 列表和参数探测不创建媒体库。仅在取用原件时打开写入路径。
    with ExitStack() as stack:
        client = Client(stack)
        try:
            if args.offline:
                from .collection import offline

                locations, relations = offline(args, result), ()
            else:
                locations, relations = query(args, client, result, catalog)
            client.check()
            # 大厅用逻辑英雄编号归组，三种 OGG 共用编号不代表媒体存在歧义。
            multiple = sum(
                len(clips) > 1 and not all(c.location.get("lobby") for c in clips)
                for clips in locations.values()
            )
            if (
                args.audit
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
                        "lobby" in c.location
                        for clips in locations.values()
                        for c in clips
                    )
                if any(
                    "recovery_issue" in c.location
                    for clips in locations.values()
                    for c in clips
                ):
                    result["status"] = "partial"
            elif (
                on_pcm is None
                and args.events is None
                and args.champions is None
                and not args.skins
            ):
                describe(locations, result)
            result.update(query_wad_bytes=client.bytes_read, query_ms=elapsed())
            if result.get("unresolved") or multiple or not all(locations.values()):
                result["status"] = "partial"
            if args.audit:
                from .collection import link_events, selected

                pairs = selected(args, locations)
                events = link_events(relations, pairs)
                relations_report(events, result)
                result["unavailable"] = sum(
                    "recovery_issue" in c.location for _, c in pairs
                )
                client.check()
                if (
                    result["relation_issues"]
                    or result["missing_media"]
                    or result["unavailable"]
                ):
                    result["status"] = "partial"
                return
            if not args.select_ids and not (
                args.collect or args.compare or args.export
            ):
                return
            if result.get("unresolved") and not args.offline:
                raise ValueError("事件或媒体来源不完整，无法确认所选媒体")
            if args.export:
                from .export import export_files

                export_files(
                    args,
                    client,
                    locations,
                    result,
                    elapsed,
                    on_progress,
                    relations=None if args.offline else relations,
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
            clip = select(locations, args.select, args.source)
            result["selected"] = clip.location
            args.input_ext = "ogg" if clip.location.get("lobby") else "wem"
            if (
                args.input_ext == "ogg"
                and args.wem
                and args.wem.suffix.lower() != ".ogg"
            ):
                raise ValueError("大厅原始音频需使用 .ogg 扩展名")
            if not args.offline and (
                args.wem or args.wav or args.play or on_pcm or wav_buffer is not None
            ):
                from .automatic import Originals

                originals = Originals(
                    args, client, result, [(args.select, clip)], relations
                )
                data = originals.read(args.select, clip)
            else:
                data = clip.read()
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
        finally:
            result["wad_bytes"] = client.bytes_read
            if args.summary:
                compact(result)
            if (
                result.get("lobby_missing")
                and result.get("status") == "ok"
                and not args.select_ids
            ):
                result["status"] = "partial"


def run(request: Request, on_progress=None, *, wav_buffer=None, on_pcm=None):
    """无效请求抛出 ValueError，执行失败或取消时保留已完成部分。

    单条试听可提供内存流接收完整 WAV，或用 on_pcm 在解码器关闭前按需读取。
    """
    if wav_buffer is not None or on_pcm is not None:
        if wav_buffer is not None and on_pcm is not None:
            raise ValueError("一次只能选一种试听方式")
        if (
            request.select is None
            or request.batch
            or request.play
            or request.wem
            or request.wav
        ):
            raise ValueError("试听仅接受单条选择，不能同时保存或播放")
        request = replace(request, pcm=True)
    args = prepare(request)
    start = perf_counter()

    def elapsed():
        return round((perf_counter() - start) * 1000, 3)

    # 保留原始英雄输入及既有单选字段，实际来源另由查询结果说明。
    selection = dict(
        vars(args), skin=args.skin, select=args.select, progress=on_progress is not None
    )
    result = {"request": selection, "status": "ok"}
    try:
        if args.collect:
            from .paths import settings

            if settings().get("moving"):
                raise ValueError("正在迁移原件，请在工作台完成迁移后再建立基线")
        if args.export:
            from .paths import prepare_output

            prepare_output(args.export)
        if args.multiple:
            from .tasks import run_targets

            run_targets(args, result, elapsed, execute, on_progress)
        else:
            execute(
                args, result, elapsed, on_progress, wav_buffer=wav_buffer, on_pcm=on_pcm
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
