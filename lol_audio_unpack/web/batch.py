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
from ..app.tasks import request as target_request
from ..app.tasks import run_targets
from ..lookup.catalog import Catalog, is_special_alias
from ..lookup.ownership import parse_units, skin_path
from ..lookup.query import discover
from ..lookup.resources import Client, find_media
from . import cache
from .browse import scope_stamp
from .delivery import (
    ExportLocation,
    deliver,
    export_options,
    multiple_heroes,
    output_plan,
)
from .positions import failed_files
from .source_stamp import client_stamp


def _check_stamp(payload, stamp):
    if payload.get("source_stamp", stamp) != stamp:
        raise ValueError("批量选择的本地来源已变化，请刷新目录并重新选择对象")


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
                raise ValueError("地图不能选择皮肤")
            skins = []
        elif not (name.isascii() and name.isalnum() or is_special_alias(name)):
            raise ValueError("目标需要英雄内部名或地图编号")
        elif skins is not None and (
            not isinstance(skins, list)
            or not skins
            or any(type(i) is not int or i < 0 for i in skins)
        ):
            raise ValueError("请选择有效皮肤，不允许空范围")
        if name in groups:
            raise ValueError(f"目标重复 {name}")
        groups[name] = skins
    if not groups:
        raise ValueError("至少选择一个对象")
    return groups


def _client_scope(scope):
    client = local_path(scope["client"])
    if scope.get("offline") or not client.is_dir() or not scope.get("locale"):
        raise ValueError("批量处理仅支持英雄联盟客户端目录")
    return client, scope["locale"]


def _scope(payload):
    groups = _groups(payload["targets"])
    client, locale = _client_scope(payload["scope"])
    args = Request(client=client, locale=locale, media=True)
    content = payload.get("filter", "all")
    kind = None
    if content == "category":
        args.category = payload["category"].strip()
        if not args.category:
            raise ValueError("请填写原始分类")
        if args.category == "Lobby" and any(n.startswith("map-") for n in groups):
            raise ValueError("大厅分类不能用于地图")
    elif content != "all":
        if payload.get("action") == "audit" or content not in ("VO", "SFX", "MUS"):
            raise ValueError("当前操作不支持此音频类型")
        kind = content
    args.lobby = bool(
        payload.get("lobby") and any(not n.startswith("map-") for n in groups)
    )
    return args, groups, kind


def _music_banks(client, alias, skins):
    banks = {}
    for number in skins:
        path = skin_path(alias, number)
        entry = client.unique(path)
        with entry.open() as stream:
            data = stream.read()
        if len(data) != entry.record.size:
            raise EOFError(f"皮肤声明不完整 {path}")
        # 当前两种音乐容器名都含 MUS_。原始字节只用于排除，不能据此判定命中。
        if b"mus_" not in data.lower():
            continue
        units = parse_units(data, path)
        if not units:
            raise ValueError(f"无法核实皮肤音频声明 {path}")
        for unit in units:
            for bank in unit.bank_path:
                if media_kind({"path": bank}) == "MUS":
                    banks.setdefault(bank, set()).add(number)
    return banks


def _music_skins(options, hero, catalog):
    """仅对可能引用音乐的皮肤解析声明，再从音乐容器确认实际媒体。"""
    alias = hero["alias"]
    key = (scope_stamp(options, hero=hero), options.locale, alias)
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
            raise ValueError(row["unresolved"][0])
        found = {
            number
            for clips in locations.values()
            for clip in clips
            for number in banks[clip.location["path"]]
        }
        client.check()
    catalog.archives.check()
    if key[0] != scope_stamp(options, hero=hero):
        raise ValueError("查找期间来源已变化，请重试")
    result = [skins[n].describe() for n in sorted(found)]
    cache.music_skins.put(key, result)
    return result


def music_skins(payload):
    """一次返回每个英雄来源含音乐的皮肤，后续切换皮肤只需取交集。"""
    args, groups, _ = _scope(payload)
    if any(name.startswith("map-") for name in groups):
        raise ValueError("只需查找英雄的音乐")
    result = {}
    with ExitStack() as stack:
        client = Client(stack)
        _check_stamp(payload, client_stamp(args.client, args.locale, client))
        catalog = Catalog(client, args.client.resolve(), args.locale)
        for name in groups:
            try:
                hero = catalog.find(name)
                options = target_request(args, hero["alias"], None)
                result[name] = {"skins": _music_skins(options, hero, catalog)}
            except Exception as exc:  # noqa: BLE001  缺失或读取失败不能当成无音乐。
                result[name] = {"error": str(exc)}
        client.check()
    return result


def _plan(payload, capture, merge_history):
    action = payload["action"]
    args, groups, kind = _scope(payload)
    products = None
    if action == "export":
        args = replace(
            args,
            export=directory(local_path(payload["output"])),
            prefix_lobby=multiple_heroes(payload["targets"]),
            **export_options(payload),
        )
        products = output_plan(payload, merge_history)
    elif action == "audit":
        args.audit = True
    elif action != "archive":
        raise ValueError("未知的批量操作")

    retries = {item["target"]: item for item in payload.get("retry", [])}
    if retries:
        if not retries.keys() <= groups.keys():
            raise ValueError("失败对象不在本次范围内")
        groups = {name: groups[name] for name in retries}
        if all(name.startswith("map-") for name in groups):
            args.lobby = False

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
    return args, len(groups), executor


def _prime_hero(products, options, target, catalog):
    if products and products.merge and options.organized and is_special_alias(target):
        prime = catalog.find(target)["prime_alias"]
        return catalog.find(prime)
    return None


@dataclass
class _Executor:
    """目标间复用成品合并记录和输出位置，每个目标独立释放完整的资源与关系。"""

    action: str
    kind: str | None
    products: Products | None
    retries: dict
    unique_only: bool
    capture: Callable | None
    output: ExportLocation = field(default_factory=ExportLocation)
    decoders: Decoders | None = None

    def process(self, options, row, elapsed, progress, catalog, version):
        retry = self.retries.get(row["target"], {})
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
    payload, on_progress, capture=None, *, merge_history=None, allow_processes=False
):
    """同一客户端范围可保存原件、导出文件或只读检查事件。"""
    args, planned, executor = _plan(payload, capture, merge_history)
    result = {"status": "ok"}
    start = perf_counter()

    def elapsed():
        return round((perf_counter() - start) * 1000, 3)

    def check_source(client):
        stamp = client_stamp(args.client.resolve(), args.locale, client)
        _check_stamp(payload, stamp)

    try:
        with ExitStack() as stack:
            # 大厅按标题命名，可能与其他成品的避让名称冲突，整次保留原顺序。
            if (
                allow_processes
                and args.export
                and not args.lobby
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
        if any(r.get("batch", {}).get("completed") for r in result.get("targets", [])):
            result["status"] = "partial"

    rows = result.get("targets", [])
    if "totals" not in result:
        result["totals"] = totals(rows, planned, 0)
    if args.export:
        result["output"] = args.export
        result.update(executor.output.location(args.export))
    result.update(action=executor.action, total_ms=elapsed())
    return result
