"""工作台的批量范围与精确位置选择。读取、交付和版本证据沿用应用层。"""

from contextlib import ExitStack
from pathlib import Path
from time import perf_counter

from ..app import Request
from ..app.export import export_files, media_kind
from ..app.library import directory
from ..app.report import compact, failure, totals
from ..app.run import execute as execute_target
from ..app.run import prepare
from ..app.tasks import run_targets
from ..lookup.catalog import is_special_alias
from ..lookup.query import query, select
from ..lookup.resources import Client


def _export(
    args,
    row,
    elapsed,
    progress,
    *,
    catalog=None,
    keys=None,
    kind=None,
    retry_files=None,
):
    with ExitStack() as stack:
        client = Client(stack)
        locations, relations = query(args, client, row, catalog)
        if row.get("unresolved"):
            raise ValueError("来源不完整，无法确认所选媒体")
        client.check()
        if retry_files is not None:
            failed = {(n, source) for n, source, _ in retry_files}
            if keys is not None and not failed <= keys:
                raise ValueError("失败文件不在原选择范围内")
            keys = failed
        if keys is not None:
            if not keys:
                raise ValueError("请先选择要导出的媒体位置")
            pairs = [(n, select(locations, n, source)) for n, source in sorted(keys)]
            if kind and any(media_kind(clip.location) != kind for _, clip in pairs):
                raise ValueError("失败文件的音频分类已变化，请重新选择")
        else:
            pairs = [
                (n, clip)
                for n, clips in locations.items()
                for clip in clips
                if media_kind(clip.location) == kind
            ]
        row["positions"] = len(pairs)
        if args.lobby or row.get("scope", {}).get("lobby"):
            row["lobby_positions"] = sum("lobby" in c.location for _, c in pairs)
        if not pairs:
            row.update(status="skipped", reason="没有匹配的音频类型")
            return
        export_files(
            args,
            client,
            locations,
            row,
            elapsed,
            progress,
            pairs=pairs,
            relations=relations,
            retry_files=retry_files,
        )
        if row.get("lobby_missing") and row["status"] == "ok" and not keys:
            row["status"] = "partial"


def export_selection(
    request: Request, pairs: set[tuple[int, str]], on_progress=None, *, retry_files=None
):
    """在单个对象内重新定位每一条勾选的来源，再交由批量导出逻辑命名和校验。"""
    args = prepare(request)
    if (
        not args.export
        or args.multiple
        or args.select_ids
        or any(not key[1] for key in pairs)
    ):
        raise ValueError("请提供单个对象、导出目录和每个媒体的具体来源")
    row = {"status": "ok"}
    start = perf_counter()
    try:
        _export(
            args,
            row,
            lambda: (perf_counter() - start) * 1000,
            on_progress,
            keys=pairs,
            retry_files=retry_files,
        )
    except KeyboardInterrupt:
        row["status"] = "cancelled"
    except Exception as exc:  # noqa: BLE001  保留解析、解码、写入等阶段的错误和已完成项。
        failure(row, exc)
    if args.summary:
        compact(row)
    return row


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


def _path(value):
    path = Path(value)
    if not path.is_absolute() or ".." in path.parts or path.drive.startswith("\\\\"):
        raise ValueError("请使用完整的本机路径")
    return path


def execute(payload, on_progress, capture=None):
    """工作台只从客户端批量导出或检查事件，原件由交付层自动保留。"""
    action = payload["action"]
    scope = payload["scope"]
    groups = _groups(payload["targets"])
    client = _path(scope["client"])
    if scope.get("offline") or not client.is_dir() or not scope.get("locale"):
        raise ValueError("批量处理仅支持英雄联盟客户端目录")
    args = Request(
        client=client,
        locale=scope.get("locale"),
        summary=action == "export",
    )
    if action == "export":
        args.export = directory(_path(payload["output"]))
        args.format = payload["format"]
        args.hardlink = bool(payload.get("hardlink"))
        args.descriptive = True
        args.organized = bool(payload.get("organized"))
        args.sample_format = payload.get("sample_format", "pcm16")
        args.group_type = bool(payload.get("group_type"))
        args.group_event = bool(payload.get("group_event"))
    elif action == "audit":
        args.audit = True
    else:
        raise ValueError("未知的批量操作")

    content = payload.get("filter", "all")
    kind = None
    if content == "category":
        args.category = payload["category"].strip()
        if not args.category:
            raise ValueError("请填写原始分类")
        if args.category == "Lobby" and any(n.startswith("map-") for n in groups):
            raise ValueError("大厅分类不能用于地图")
    elif content != "all":
        if action != "export" or content not in ("VO", "SFX", "MUS"):
            raise ValueError("当前操作不支持此音频类型")
        kind = content

    retries = {
        item["target"]: {
            (f["id"], f["source"], f["file"]) for f in item["export_errors"]
        }
        if "export_errors" in item
        else None
        for item in payload.get("retry", [])
    }
    if retries:
        if not retries.keys() <= groups.keys():
            raise ValueError("失败对象不在本次范围内")
        groups = {name: groups[name] for name in retries}

    args.lobby = bool(
        payload.get("lobby") and any(not n.startswith("map-") for n in groups)
    )

    def executor(options, row, elapsed, progress, catalog, version):
        name = row["target"]
        try:
            if not kind and not retries.get(name):
                return execute_target(options, row, elapsed, progress, catalog, version)
            _export(
                options,
                row,
                elapsed,
                progress,
                catalog=catalog,
                kind=kind,
                retry_files=retries.get(name),
            )
        finally:
            if capture:
                capture(row)
                compact(row)

    result = {"status": "ok"}
    start = perf_counter()

    def elapsed():
        return round((perf_counter() - start) * 1000, 3)

    try:
        args.target = [
            f"map:{name[4:]}" if name.startswith("map-") else f"{name}:{skin}"
            for name, skins in groups.items()
            for skin in (skins or ["*"])
        ]
        run_targets(prepare(args), result, elapsed, executor, on_progress)
    except KeyboardInterrupt:
        result["status"] = "cancelled"
    except Exception as exc:  # noqa: BLE001  与应用入口一致，保留中断前完成的任务。
        failure(result, exc)
        if any(r.get("batch", {}).get("completed") for r in result.get("targets", [])):
            result["status"] = "partial"

    rows = result.get("targets", [])
    if "totals" not in result:
        result["totals"] = totals(rows, len(groups), 0)
    if args.export:
        result["output"] = args.export
    result.update(action=action, total_ms=elapsed())
    return result
