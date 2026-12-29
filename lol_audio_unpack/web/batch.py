"""处理工作台的批量任务，按本次选择的英雄和地图分派。"""

from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import dataclass, field, replace
from time import perf_counter

from ..app import Request
from ..app.file_jobs import Decoders
from ..app.layout import media_kind
from ..app.library import directory
from ..app.paths import local_path
from ..app.products import Products
from ..app.report import compact, failure, totals
from ..app.run import execute as execute_target
from ..app.run import prepare
from ..app.tasks import ordered_targets, run_targets, targets
from ..app.tasks import request as target_request
from ..lookup.catalog import Catalog, is_special_alias
from ..lookup.game_files import GamePath
from ..lookup.ownership import parse_units, skin_path
from ..lookup.query import discover
from ..lookup.resources import Client, find_media
from ..messages import current_language, error, error_fields
from . import cache
from .browse import scope_stamp
from .delivery import (
    ExportLocation,
    deliver,
    export_options,
    multiple_heroes,
    output_plan,
    preview_paths,
)
from .manifest_sessions import manifest_root
from .positions import failed_files, submitted_target, submitted_targets
from .source_stamp import client_stamp


def _check_stamp(payload, stamp):
    if payload.get("source_stamp", stamp) != stamp:
        raise error("batch_source_changed")


def bind_source(payload):
    """旧页面未提交凭据时，从首次受理开始固定来源。后续重试沿用同一凭据。"""
    root, locale = _client_scope(payload["scope"])
    stamp = client_stamp(root, locale)
    _check_stamp(payload, stamp)
    return dict(payload, source_stamp=stamp)


def _groups(targets):
    groups = {}
    for target in targets:
        name, skins = target["id"], target.get("skins")
        if name.startswith("map:") and name[4:].isascii() and name[4:].isdigit():
            name = f"map-{int(name[4:])}"
            if skins is not None:
                raise error("batch_map_skins")
            skins = []
        elif not (name.isascii() and name.isalnum() or is_special_alias(name)):
            raise error("batch_object_invalid")
        elif skins is not None and (
            not isinstance(skins, list)
            or not skins
            or any(type(i) is not int or i < 0 for i in skins)
        ):
            raise error("batch_skins_invalid")
        if name in groups:
            raise error("batch_target_duplicate", target=name)
        groups[name] = skins
    if not groups:
        raise error("batch_target_required")
    return groups


def _client_scope(scope):
    client = manifest_root(scope) or local_path(scope["client"])
    if (
        scope.get("offline")
        or "library" in scope
        or not client.is_dir()
        or not scope.get("locale")
    ):
        raise error("batch_client_required")
    return client, scope["locale"]


def _scope(payload):
    groups = _groups(payload["targets"])
    client, locale = _client_scope(payload["scope"])
    args = Request(
        client=client, locale=locale, media=True, language=current_language()
    )
    content = payload.get("filter", "all")
    kind = None
    if content == "category":
        args.category = payload["category"].strip()
        if not args.category:
            raise error("batch_category_required")
        if args.category == "Lobby" and any(n.startswith("map-") for n in groups):
            raise error("batch_map_lobby")
    elif content != "all":
        if payload.get("action") == "audit" or content not in ("VO", "SFX", "MUS"):
            raise error("batch_audio_type_invalid")
        kind = content
    # 指定大厅类别即只取选人声音，lobby 开关用于其他筛选下附带选人声音。
    args.lobby = args.category == "Lobby" or bool(
        payload.get("lobby")
        and kind != "MUS"
        and any(not n.startswith("map-") for n in groups)
    )
    if args.lobby:
        # 未选中的大厅类别即使缺失，也不能把本次交付标成部分失败。
        args.lobby_kinds = {"VO": ("choose", "ban"), "SFX": ("sfx",)}.get(kind, ())
    return args, groups, kind


def _music_banks(client, alias, skins):
    banks = {}
    for number in skins:
        path = skin_path(alias, number)
        entry = client.unique(path)
        data = entry.read()
        if len(data) != entry.record.size:
            raise error("music_declaration_incomplete", EOFError, asset=path)
        # 当前两种音乐容器名都含 MUS_。原始字节只用于排除，不能据此判定命中。
        if b"mus_" not in data.lower():
            continue
        units = parse_units(data, path)
        if not units:
            raise error("music_declaration_unverified", asset=path)
        for unit in units:
            for bank in unit.bank_path:
                if media_kind({"path": bank}) == "MUS":
                    banks.setdefault(bank, set()).add(number)
    return banks


def _music_skins(options, hero, catalog):
    """仅对可能引用音乐的皮肤解析声明，再从音乐容器确认实际媒体。"""
    alias = hero["alias"]
    key = (scope_stamp(options, hero=hero), options.locale, alias, catalog.name_stamps)
    cached = cache.music_skins.get(key)
    if cached is not None:
        return cached

    skins = catalog.skins(hero)
    with ExitStack() as stack:
        client = Client(stack)
        discover(options, client, {"champion": hero})
        banks = _music_banks(client, alias, skins)
        locations = {}
        row = {"sources": []}
        find_media(client, banks, locations, None, row)
        if row.get("unresolved"):
            raise error("music_sources_incomplete")
        found = {
            number
            for clips in locations.values()
            for clip in clips
            for number in banks[clip.location["path"]]
        }
        client.check()
    catalog.archives.check()
    if key[0] != scope_stamp(options, hero=hero):
        raise error("batch_source_changed")
    result = (
        catalog.localized_skins(hero, {n: skins[n] for n in sorted(found)})
        if found
        else []
    )
    cache.music_skins.put(key, result)
    return result


def music_skins(payload):
    """一次返回每个英雄来源含音乐的皮肤，后续切换皮肤只需取交集。"""
    args, groups, _ = _scope(payload)
    if any(name.startswith("map-") for name in groups):
        raise error("music_champions_only")
    result = {}
    with ExitStack() as stack:
        client = Client(stack)
        _check_stamp(payload, client_stamp(args.client, args.locale, client))
        catalog = Catalog.for_source(client, args.client.resolve(), args.locale)
        for name in groups:
            try:
                hero = catalog.find(name)
                options = target_request(args, hero["alias"], None)
                result[name] = {"skins": _music_skins(options, hero, catalog)}
            except Exception as exc:  # noqa: BLE001  缺失或读取失败不能当成无音乐。
                result[name] = error_fields(exc)
        client.check()
    return result


def _plan(payload, capture, merge_history, *, retry=False):
    action = payload["action"]
    args, groups, kind = _scope(payload)
    args.unified = args.web_selection = True
    args.explicit_lobby = args.lobby
    products = None
    if action == "export":
        args = replace(
            args,
            export=directory(local_path(payload["output"])),
            prefix_lobby=multiple_heroes(payload["targets"]),
            **export_options(payload),
        )
        products = output_plan(payload, merge_history, retry=retry)
    elif action == "audit":
        args.audit = True
    elif action != "archive":
        raise error("batch_action_invalid")

    retries = {item["target"]: item for item in payload.get("retry", [])}
    if retries:
        wanted = {name for item in retries.values() for name in submitted_targets(item)}
        if not wanted <= groups.keys():
            raise error("batch_retry_target_mismatch")
        groups = {name: skins for name, skins in groups.items() if name in wanted}
        if all(name.startswith("map-") for name in groups):
            args.lobby = args.explicit_lobby = False

    args.target = [
        f"map:{name[4:]}" if name.startswith("map-") else f"{name}:{skin}"
        for name, skins in groups.items()
        for skin in (skins or ["*"])
    ]
    executor = _Executor(
        action=action,
        kind=kind,
        products=products,
        retries=retries,
        unique_only=bool(payload.get("unique_only")),
        capture=capture,
    )
    return args, len(retries or groups), executor


def _prime_hero(products, options, target, catalog):
    if products and products.merge and options.organized and is_special_alias(target):
        prime = catalog.find(target)["prime_alias"]
        return catalog.find(prime)
    return None


def preview(payload):
    """只解析交付顺序中的首个目标，筛选后为空时不遍历后续目标找例子。"""
    if payload.get("action") != "export" or "retry" in payload:
        raise error("batch_preview_export_only")
    args, _, plan = _plan(payload, None, None)
    args = prepare(args)
    with ExitStack() as stack:
        client = Client(stack)
        root = args.client.resolve()
        _check_stamp(payload, client_stamp(root, args.locale, client))
        catalog = None
        if any(not entry.startswith("map:") for entry in args.target):
            catalog = Catalog.for_source(
                client, root, args.locale, include_missing=True
            )
        groups = targets(args, catalog)
        name, skins = ordered_targets(groups, catalog, family_order=True)[0]
        options = target_request(args, name, skins)
        files = preview_paths(
            options,
            catalog=catalog,
            kind=plan.kind,
            unique_only=plan.unique_only and bool(options.champion),
            prime_hero=_prime_hero(plan.products, options, name, catalog),
        )
        client.check()
        return files


@dataclass
class _Executor:
    """目标间复用成品合并记录和输出位置，每个目标独立释放完整的资源与关系。"""

    action: str
    kind: str | None
    products: Products | None
    retries: dict
    unique_only: bool
    capture: Callable | None
    layout_names: dict = field(default_factory=dict)
    output: ExportLocation = field(default_factory=ExportLocation)
    decoders: Decoders | None = None

    def process(self, options, row, elapsed, progress, catalog, version):
        key = submitted_target(row)
        retry = self.retries.get(key, {})
        if self.retries and (
            not retry or submitted_targets(row) != submitted_targets(retry)
        ):
            # 同批别名无法再合并时，不能退回到没有文件限制的整组任务。
            raise error("batch_retry_target_mismatch")
        options.layout_names = self.layout_names.get(key)
        try:
            if self.action == "audit":
                return execute_target(options, row, elapsed, progress, catalog, version)
            keys = None
            if "archive_errors" in retry:
                keys = {(f["id"], f["source"]) for f in retry["archive_errors"]}
            deliver(
                options,
                row,
                elapsed,
                progress,
                catalog=catalog,
                kind=self.kind,
                retry_files=failed_files(retry),
                keys=keys,
                archive=self.action == "archive",
                unique_only=self.unique_only and bool(options.champion),
                products=self.products,
                decoders=self.decoders,
                remember=self.action == "export" and not self.retries,
                prime_hero=_prime_hero(self.products, options, row["target"], catalog),
            )
        finally:
            if self.action == "export":
                self.output.collect(row)
            if self.capture:
                self.capture(row)
                compact(row)


def execute(
    payload,
    on_progress,
    capture=None,
    *,
    merge_history=None,
    layout_names=None,
    allow_processes=False,
    retry=False,
):
    """同一客户端范围可保存原件、导出文件或只读检查事件。"""
    args, planned, executor = _plan(payload, capture, merge_history, retry=retry)
    if layout_names:
        executor.layout_names = layout_names
    result = {"status": "ok"}
    start = perf_counter()

    def elapsed():
        return round((perf_counter() - start) * 1000, 3)

    def check_source(client):
        stamp = client_stamp(args.client.resolve(), args.locale, client)
        _check_stamp(payload, stamp)

    try:
        with ExitStack() as stack:
            # 这里仅提供解码器。实际按剩余 WEM 工作量启池，名称和发布顺序由主线程决定。
            if (
                allow_processes
                and not isinstance(args.client, GamePath)
                and args.export
                and args.format in {"wav", "both"}
            ):
                executor.decoders = Decoders(stack)
            run_targets(
                prepare(args),
                result,
                elapsed,
                executor.process,
                on_progress,
                family_order=True,
                check_source=check_source,
            )
    except KeyboardInterrupt:
        result["status"] = "cancelled"
    except Exception as exc:  # noqa: BLE001  与应用入口一致，保留中断前完成的任务。
        failure(result, exc)

    rows = result.get("targets", [])
    if "totals" not in result:
        result["totals"] = totals(rows, planned, 0)
    if args.export:
        result["output"] = args.export
        result.update(executor.output.location(args.export))
    result.update(action=executor.action, total_ms=elapsed())
    return result
