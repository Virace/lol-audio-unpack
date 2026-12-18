"""工作台的批量范围与精确位置选择。读取、交付和版本证据沿用应用层。"""

from contextlib import ExitStack
from pathlib import Path
from time import perf_counter

from ..app import Request
from ..app.automatic import Originals
from ..app.collection import offline
from ..app.export import export_files, media_kind
from ..app.library import directory
from ..app.report import compact, failure, ticker, totals
from ..app.run import execute as execute_target
from ..app.run import prepare
from ..app.tasks import run_targets
from ..lookup.catalog import is_special_alias
from ..lookup.exclusive import exclusive_pairs
from ..lookup.query import query, select
from ..lookup.resources import Client


def _archive(args, client, row, pairs, relations, progress):
    """直接登记所选原件，按实际提交的位置统计，不规划导出文件或固定基线。"""
    if len({(n, clip.location["source"]) for n, clip in pairs}) != len(pairs):
        raise ValueError("同一容器中的媒体位置重复，无法唯一登记")
    pairs.sort(key=lambda pair: (pair[1].location["source"], pair[1].offset))
    stats = row["batch"] = {
        "total": len(pairs),
        "completed": 0,
        "written": 0,
        "reused": 0,
        "unavailable": 0,
        "bytes": 0,
        "written_bytes": 0,
    }
    update = ticker(row, progress)
    originals = Originals(args, client, row, pairs, relations)
    written = reused = size = added = 0

    def checkpoint():
        originals.flush()
        stats.update(
            completed=written + reused,
            written=written,
            reused=reused,
            bytes=size,
            written_bytes=added,
        )

    for number, clip in pairs:
        before = originals.stats["added"]
        try:
            length = len(originals.read(number, clip))
        except (OSError, EOFError, ValueError) as exc:
            client.check()
            row.setdefault("archive_errors", []).append(
                {
                    "id": number,
                    "source": clip.location["source"],
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )
            stats["unavailable"] += 1
        else:
            size += length
            if originals.stats["added"] > before:
                added += length
                written += 1
            else:
                reused += 1
        if not originals.pending:
            checkpoint()
        if update:
            try:
                update()
            except KeyboardInterrupt:
                checkpoint()
                raise
    checkpoint()
    client.check()
    if not stats["completed"]:
        row["status"] = "failed"
    elif stats["unavailable"] or row.get("ownership_issues"):
        row["status"] = "partial"


def _shared_lobby(client, clip, prime_id):
    """经典选人音频只与普通版同类别、同语言的 OGG 比较。"""
    location = clip.location
    if not prime_id or not location.get("lobby"):
        return False
    if location["asset_id"] == prime_id:
        return True
    folder = location["path"].rsplit("/", 1)[0]
    entry = client.lobby.unique(f"{folder}/{prime_id}.ogg")
    if not entry.record.size:
        raise ValueError("缺少普通版选人音频，无法核实独有范围")
    if entry.record.size != location["bytes"]:
        return False
    with entry.open() as stream:
        data = stream.read()
    if len(data) != entry.record.size or not data.startswith(b"OggS"):
        raise ValueError("普通版选人音频不完整，无法核实独有范围")
    return clip.read() == data


def _deliver(
    args,
    row,
    elapsed,
    progress,
    *,
    catalog=None,
    keys=None,
    kind=None,
    retry_files=None,
    archive=False,
    unique_only=False,
    merged=None,
    prime_hero=None,
):
    with ExitStack() as stack:
        client = Client(stack)
        if args.offline:
            locations, relations = offline(args, row), None
        else:
            locations, relations = query(args, client, row, catalog)
        if row.get("unresolved") and not args.offline:
            raise ValueError("来源不完整，无法确认所选媒体")
        client.check()
        if merged is not None or unique_only:
            row.update(
                ids=len(locations),
                multiple_sources=sum(
                    len(clips) > 1 and not all(c.location.get("lobby") for c in clips)
                    for clips in locations.values()
                ),
                query_wad_bytes=client.bytes_read,
            )
        if retry_files is not None:
            failed = {(n, source) for n, source, _ in retry_files}
            if keys is not None and not failed <= keys:
                raise ValueError("失败文件不在原选择范围内")
            keys = failed
        if keys is not None:
            if not keys:
                raise ValueError("请先选择要处理的媒体位置")
            pairs = [(n, select(locations, n, source)) for n, source in sorted(keys)]
            if kind and any(media_kind(clip.location) != kind for _, clip in pairs):
                raise ValueError("失败项的音频分类已变化，请重新选择")
        else:
            pairs = [
                (n, clip)
                for n, clips in locations.items()
                for clip in clips
                if not kind or media_kind(clip.location) == kind
            ]
        if unique_only and args.champion:
            before = len(pairs)
            prime = row.get("champion", {}).get("prime_id")
            pairs = [
                (n, clip)
                for n, clip in exclusive_pairs(args, client, row, pairs, catalog)
                if not _shared_lobby(client, clip, prime)
            ]
            client.check()
            row["shared_positions"] = before - len(pairs)
            if keys and row["shared_positions"]:
                raise ValueError("失败项已不属于独有音频范围，请重新核对")
        row["positions"] = len(pairs)
        if args.lobby or row.get("scope", {}).get("lobby"):
            row["lobby_positions"] = sum("lobby" in c.location for _, c in pairs)
        if not pairs:
            reason = (
                "所选范围全部共用，没有独有音频"
                if row.get("shared_positions")
                else "没有匹配的音频类型"
            )
            row.update(status="skipped", reason=reason, wad_bytes=client.bytes_read)
            if row.get("lobby_missing"):
                row.update(status="partial", reason="缺少选人音频，未能取得匹配内容")
            return
        if archive:
            _archive(args, client, row, pairs, relations, progress)
        else:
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
                merged=merged,
                prime=prime_hero,
            )
        row["wad_bytes"] = client.bytes_read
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
        _deliver(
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


def execute(payload, on_progress, capture=None, *, merge_history=None):
    """同一客户端范围可保存原件、导出文件或只读检查事件。"""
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
    elif action != "archive":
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
        if action == "audit" or content not in ("VO", "SFX", "MUS"):
            raise ValueError("当前操作不支持此音频类型")
        kind = content

    retries = {item["target"]: item for item in payload.get("retry", [])}
    if retries:
        if not retries.keys() <= groups.keys():
            raise ValueError("失败对象不在本次范围内")
        groups = {name: groups[name] for name in retries}

    args.lobby = bool(
        payload.get("lobby") and any(not n.startswith("map-") for n in groups)
    )
    unique_only = action != "audit" and bool(payload.get("unique_only"))
    merge = action == "export" and not (payload.get("separate") or args.group_event)
    family = None
    merged = {}
    members = []

    def remember():
        # 只为可能重试的英雄保留成功交付凭据，不缓存原件或整批的目标路径。
        if merge_history is None or not members:
            return
        if any(
            r.get("error") or r.get("export_errors") or r["status"] == "failed"
            for r in members
        ):
            merge_history[family] = {k: v for k, v in merged.items() if v}
        members.clear()

    def executor(options, row, elapsed, progress, catalog, version):
        nonlocal family
        retry = retries.get(row["target"], {})
        try:
            # 同一英雄的两个目标相邻，切到下一位时即可释放本轮的内容摘要。
            combine = merge and options.champion
            prime_hero = None
            if combine:
                prime = row["target"]
                if is_special_alias(prime):
                    prime = catalog.find(prime)["prime_alias"]
                    if options.organized:
                        prime_hero = catalog.find(prime)
                if prime != family:
                    remember()
                    merged.clear()
                    family = prime
                    if merge_history is not None:
                        merged.update(merge_history.pop(family, {}))
                if merge_history is not None:
                    members.append(row)
            if (
                action != "archive"
                and not kind
                and not retry.get("export_errors")
                and not combine
                and not (unique_only and options.champion)
            ):
                return execute_target(options, row, elapsed, progress, catalog, version)
            files = keys = None
            if "export_errors" in retry:
                files = {
                    (f["id"], f["source"], f["file"]) for f in retry["export_errors"]
                }
            if "archive_errors" in retry:
                keys = {(f["id"], f["source"]) for f in retry["archive_errors"]}
            _deliver(
                options,
                row,
                elapsed,
                progress,
                catalog=catalog,
                kind=kind,
                retry_files=files,
                keys=keys,
                archive=action == "archive",
                unique_only=unique_only and bool(options.champion),
                merged=merged if combine else None,
                prime_hero=prime_hero,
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
        run_targets(
            prepare(args), result, elapsed, executor, on_progress, family_order=merge
        )
    except KeyboardInterrupt:
        result["status"] = "cancelled"
    except Exception as exc:  # noqa: BLE001  与应用入口一致，保留中断前完成的任务。
        failure(result, exc)
        if any(r.get("batch", {}).get("completed") for r in result.get("targets", [])):
            result["status"] = "partial"

    remember()
    rows = result.get("targets", [])
    if "totals" not in result:
        result["totals"] = totals(rows, len(groups), 0)
    if args.export:
        result["output"] = args.export
    result.update(action=action, total_ms=elapsed())
    return result
