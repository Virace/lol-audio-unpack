"""各入口共用的请求和校验。先核对明确选择，再补全查询与交付的默认项。"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from ..formats import DEFAULT_SAMPLE_FORMAT, EXPORT_FORMATS, SAMPLE_FORMATS
from ..lookup.catalog import is_special_alias
from ..lookup.game_files import GamePath
from ..messages import LANGUAGES, error
from .paths import client_root


@dataclass(kw_only=True)
class Request:
    """一次操作的输入。编号可多选，未指定与空关键词分别表示不查询和列出全部。"""

    client: Path | GamePath
    champion: str | None = None
    map: int | None = None
    skin_ids: Sequence[int] = ()
    all_skins: bool = False
    ownership: bool = False
    target: Sequence[str] | None = None
    all_champions: bool = False
    locale: str | None = None
    # 提示、命名标签与游戏专名分别选择。脚本默认保留音频来源的专名。
    language: str = "zh"
    naming_language: str = "zh"
    name_language: str = "audio"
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
    # 历史任务用当时的同号集合决定来源后缀。None 随当前来源，空集合明确不加后缀。
    layout_multiple_ids: frozenset[int] | None = None
    # 与位置、来源分开保存，只有任务重试或历史重跑传入首次实际用过的专名。
    layout_names: dict[str, str] | None = None
    prefix_lobby: bool = False
    lobby: bool = False
    # 路径式脚本、第三方 API 和历史任务保留各自原有的范围与 OGG 交付方式。
    unified: bool = False
    web_selection: bool = False
    explicit_lobby: bool = False
    lobby_kinds: tuple[str, ...] = ()
    keep_ogg: bool = False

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


def parse_target(text: str) -> tuple[str, int | None]:
    """只解读点选意图。英雄是否存在、名称是否歧义留到打开名单时判断。"""
    name, separator, value = text.partition(":")
    number = value.isascii() and value.isdigit()
    if name.casefold() == "map":
        if not number:
            raise error("batch_map_number_required")
        return "map", int(value)
    if not name.isalnum() and not is_special_alias(name):
        raise error("batch_target_invalid", target=text)
    if not separator or value == "*":
        return name, None
    if not number:
        raise error("batch_target_invalid", target=text)
    return name, int(value)


def _check_modes(args: Request) -> None:
    if not args.unified and not args.offline and args.client.is_file():
        raise error("client_folder_required")
    modes = (
        args.champions is not None,
        args.skins,
        args.search is not None,
        args.events is not None,
        args.event is not None,
        args.media,
    )
    if sum(modes) > 1:
        raise error("query_mode_conflict")
    actions = (
        args.collect is not None,
        args.audit,
        args.compare is not None,
        args.offline,
    )
    if sum(actions) > 1:
        raise error("action_conflict")


def _check_format(args: Request) -> None:
    if args.format is not None and args.format not in EXPORT_FORMATS:
        raise error("export_format_invalid")
    if args.sample_format not in SAMPLE_FORMATS:
        raise error("sample_format_invalid")
    if (args.group_type or args.group_event or args.filename) and not args.export:
        raise error("grouping_requires_export")
    if args.hardlink and (not args.export or args.format == "wav"):
        raise error("hardlink_originals_only")
    if args.filename and args.multiple:
        raise error("filename_multiple_targets")


def _prepare_query(args: Request) -> None:
    if (
        not args.unified
        and args.lobby
        and (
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
        )
    ):
        raise error("lobby_query_invalid")
    if args.lobby or (args.unified and args.single_delivery and args.event is None):
        args.media = True
    if args.search is not None:
        if not args.search.strip() or not (args.champion or args.offline):
            raise error("skill_query_invalid")
        args.events = ""


def _prepare_task(args: Request) -> None:
    if args.format and not args.export:
        raise error("format_requires_export")
    if args.export:
        if args.collect or args.compare or args.audit or args.single_delivery:
            raise error("export_action_conflict")
        args.format = args.format or "wem"
    if args.changes_only and (not args.compare or args.summary):
        raise error("changes_only_invalid")
    if args.audit and (args.event or args.select_ids):
        raise error("audit_scope_invalid")
    if args.batch and args.event is None and args.events is None:
        args.media = True
    if args.summary and not (args.batch or args.media):
        raise error("summary_scope_invalid")
    if args.summary and (args.single_delivery or (args.offline and not args.export)):
        raise error("summary_delivery_invalid")
    if args.snapshot is not None and (
        not (args.collect or args.compare or args.offline)
        or not re.fullmatch("[a-z0-9][a-z0-9_-]{0,63}", args.snapshot)
    ):
        raise error("snapshot_invalid")


def _check_skins(args: Request) -> None:
    if any(number < 0 for number in args.skin_ids):
        raise error("skin_id_negative")
    if args.skin_ids and args.all_skins:
        raise error("skin_selection_conflict")
    if (
        not args.unified
        and (len(args.skin_ids) > 1 or args.all_skins)
        and not args.media
    ):
        raise error("multiple_skins_require_media")
    batch_heroes = (
        args.unified
        and args.multiple
        and not args.all_maps
        and not any(t.lower().startswith("map:") for t in args.target or ())
    )
    if (
        args.skins or (args.ownership and not batch_heroes) or args.all_skins
    ) and not args.champion:
        raise error("champion_required")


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
        raise error("roster_query_invalid")
    if args.champion and not (
        args.champion.isalnum() or is_special_alias(args.champion)
    ):
        raise error("champion_alias_required")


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
        raise error("batch_target_conflict")


def _prepare_target(args: Request) -> None:
    if args.multiple:
        _check_targets(args)
        return
    if args.offline:
        if (
            args.locale is not None
            or (
                args.category is not None
                and not (args.unified and args.category == "Lobby")
            )
            or args.ownership
            or args.all_skins
        ):
            raise error("offline_scope_invalid")
        if args.event is None and args.events is None:
            args.media = True

    if args.map is not None:
        # 离线范围可用空字符串占位，客户端明确传入的英雄参数则与地图互斥。
        has_champion = (
            bool(args.champion) if args.offline else args.champion is not None
        )
        if args.map < 0 or has_champion or args.skin is not None:
            raise error("map_selection_invalid")
    elif not args.offline:
        if not args.champion or not (
            args.champion.isalnum() or is_special_alias(args.champion)
        ):
            raise error("target_required")
        if not args.unified:
            args.skin_ids = args.skin_ids or [0]


def choose_content(args: Request) -> None:
    """先保留逐英雄选择，再过滤声明。点选 Lobby 时只在明确指定皮肤后合选。"""
    if args.web_selection:
        return
    args.explicit_lobby = args.category == "Lobby"
    if args.multiple:
        # 批量中的整位英雄和指定皮肤可并存，拆组后才知道每位英雄选了什么。
        return
    if args.map is not None:
        return
    if args.explicit_lobby:
        args.lobby = True
        if args.skin_ids:
            args.category = None
    elif not args.skin_ids:
        args.all_skins = not args.offline
        args.lobby = args.media and args.category is None


def _check_selection(args: Request) -> None:
    if not args.media and args.event is None and args.events is None:
        raise error("query_mode_required")
    if args.event == "" or args.category == "" or args.source == "":
        raise error("empty_query_field")
    if args.source and args.select is None:
        raise error("source_requires_selection")
    if args.events is not None and (
        args.select_ids or args.collect or args.compare or args.audit or args.export
    ):
        raise error("event_list_read_only")


def _prepare_delivery(args: Request) -> None:
    if args.collect or args.compare:
        if args.single_delivery:
            raise error("collection_delivery_conflict")
        if args.jobs is None:
            args.jobs = 1
        if not 1 <= args.jobs <= 8:
            raise error("jobs_invalid")
    elif args.jobs is not None:
        raise error("jobs_action_invalid")
    elif not args.export and len(args.select_ids) > 1:
        raise error("multiple_media_invalid")
    elif not args.export and (args.select is not None) != args.single_delivery:
        raise error("selection_delivery_mismatch")
    if args.wem and args.wav and args.wem.resolve() == args.wav.resolve():
        raise error("single_paths_conflict")


def check_name_language(value):
    if value not in (*LANGUAGES, "audio"):
        raise error("export_name_language_invalid")


def prepare(request: Request) -> Request:
    """每次构造独立的有效选项，补全默认值，不改动调用方或上一次的选择。"""
    check_name_language(request.name_language)
    if request.language not in LANGUAGES or request.naming_language not in LANGUAGES:
        raise error("invalid_language")
    args = replace(
        request,
        skin_ids=sorted(set(request.skin_ids or ())),
        select_ids=list(dict.fromkeys(request.select_ids)),
        target=list(request.target) if request.target else None,
    )
    _check_modes(args)
    if not args.unified and not args.offline and not isinstance(args.client, GamePath):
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
    if args.unified:
        choose_content(args)
    return args
