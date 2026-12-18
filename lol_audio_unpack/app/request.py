"""各入口共用的请求和校验。先核对明确选择，再补全查询与交付的默认项。"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from ..formats import DEFAULT_SAMPLE_FORMAT, EXPORT_FORMATS, SAMPLE_FORMATS
from ..lookup.catalog import is_special_alias
from .paths import client_root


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
    sample_format: str = DEFAULT_SAMPLE_FORMAT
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

    @property
    def single_delivery(self) -> bool:
        return bool(self.wem or self.wav or self.pcm or self.play)


def _check_modes(args: Request) -> None:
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


def _check_format(args: Request) -> None:
    if args.format is not None and args.format not in EXPORT_FORMATS:
        raise ValueError("导出格式需为 wem、wav 或 both")
    if args.sample_format not in SAMPLE_FORMATS:
        raise ValueError("未知的 WAV 采样格式")
    if (args.group_type or args.group_event or args.filename) and not args.export:
        raise ValueError("输出分组和文件名仅适用于独立导出")
    if args.hardlink and (not args.export or args.format == "wav"):
        raise ValueError("硬链接只用于导出原始音频")
    if args.filename and args.multiple:
        raise ValueError("自定义文件名只适用于单个对象中的一条音频")


def _prepare_query(args: Request) -> None:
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


def _prepare_task(args: Request) -> None:
    if args.format and not args.export:
        raise ValueError("--format 只适用于 --export")
    if args.export:
        if args.collect or args.compare or args.audit or args.single_delivery:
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
    if args.summary and (args.single_delivery or (args.offline and not args.export)):
        raise ValueError("--summary 只用于本地媒体目录和批量任务")
    if args.snapshot is not None and (
        not (args.collect or args.compare or args.offline)
        or not re.fullmatch("[a-z0-9][a-z0-9_-]{0,63}", args.snapshot)
    ):
        raise ValueError(
            "--snapshot 用于入库、核对或离线读取，名称限 1 至 64 个小写字母、数字、短横线或下划线，以字母或数字开头"
        )


def _check_skins(args: Request) -> None:
    if args.skin is not None and args.skin < 0:
        raise ValueError("皮肤序号不能为负")
    if args.skin_ids and args.all_skins:
        raise ValueError("不能同时指定 --skin 和 --all-skins")
    if (len(args.skin_ids) > 1 or args.all_skins) and not args.media:
        raise ValueError("多皮肤查询需用 --media")
    if (args.skins or args.ownership or args.all_skins) and not args.champion:
        raise ValueError("需要指定英雄")


def _check_roster(args: Request) -> None:
    if any(
        (
            args.champions is not None and args.champion,
            args.map is not None,
            args.skin_ids,
            args.ownership,
            args.category,
            args.offline,
            args.batch,
            args.select_ids,
            args.source,
            args.single_delivery,
            args.jobs is not None,
        )
    ):
        raise ValueError("名单查询仅接受客户端、语言和相应的英雄或关键词")
    if args.champion and not (
        args.champion.isalnum() or is_special_alias(args.champion)
    ):
        raise ValueError("请用英雄内部名查询")


def _check_targets(args: Request) -> None:
    if (args.target and (args.all_champions or args.all_maps)) or any(
        (
            not args.media,
            args.offline,
            args.champion,
            args.map is not None,
            args.skin_ids,
            args.select_ids,
            args.single_delivery,
        )
    ):
        raise ValueError("请使用 --target 或全量选项，不能另选对象或单条媒体")


def _prepare_target(args: Request) -> None:
    if args.multiple:
        _check_targets(args)
        return
    if args.offline:
        if (
            args.locale is not None
            or args.category is not None
            or args.ownership
            or args.all_skins
        ):
            raise ValueError("--offline 请在已入库的范围内选择目标、皮肤或事件")
        if args.event is None and args.events is None:
            args.media = True

    if args.map is not None:
        # 离线范围可用空字符串占位，客户端明确传入的英雄参数则与地图互斥。
        has_champion = (
            bool(args.champion) if args.offline else args.champion is not None
        )
        if args.map < 0 or has_champion or args.skin is not None:
            raise ValueError("--map 需要非负地图编号，不能和英雄或皮肤一起使用")
    elif not args.offline:
        if not args.champion or not (
            args.champion.isalnum() or is_special_alias(args.champion)
        ):
            raise ValueError("请使用英雄内部名或 --map 地图编号")
        args.skin_ids = args.skin_ids or [0]


def _check_selection(args: Request) -> None:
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


def _prepare_delivery(args: Request) -> None:
    if args.collect or args.compare:
        if args.single_delivery:
            raise ValueError("批量入库和核对不能与单条交付同时使用")
        if args.jobs is None:
            args.jobs = 1
        if not 1 <= args.jobs <= 8:
            raise ValueError("--jobs 需为 1 至 8")
    elif args.jobs is not None:
        raise ValueError("--jobs 只适用于 --collect 或 --compare")
    elif not args.export and len(args.select_ids) > 1:
        raise ValueError("多条选择只适用于 --export、--collect 或 --compare")
    elif not args.export and (args.select is not None) != args.single_delivery:
        raise ValueError("--select 需与 --wem、--pcm、--play 或 --wav 一起使用")
    if args.wem and args.wav and args.wem.resolve() == args.wav.resolve():
        raise ValueError("WEM 与 WAV 需要不同的输出路径")


def prepare(request: Request) -> Request:
    """每次构造独立的有效选项，补全默认值，不改动调用方或上一次的选择。"""
    args = replace(
        request,
        skin_ids=sorted(set(request.skin_ids or ())),
        select_ids=list(dict.fromkeys(request.select_ids)),
        target=list(request.target) if request.target else None,
    )
    _check_modes(args)
    if not args.offline:
        args.client = client_root(args.client, require_layout=False)
    _check_format(args)
    _prepare_query(args)
    _prepare_task(args)
    _check_skins(args)
    if args.champions is not None or args.skins:
        _check_roster(args)
        return args

    _prepare_target(args)
    _check_selection(args)
    _prepare_delivery(args)
    return args
