"""工作台的批量范围与精确位置选择。读取、交付和版本证据沿用应用层。"""

from contextlib import ExitStack
from dataclasses import replace
from pathlib import Path
from time import perf_counter

from ..app import Request, diagnostics
from ..app.automatic import Originals
from ..app.collection import offline
from ..app.export import export_files, media_kind
from ..app.library import directory
from ..app.products import Products
from ..app.report import compact, failure, ticker, totals
from ..app.run import execute as execute_target
from ..app.run import prepare
from ..app.tasks import request as target_request
from ..app.tasks import run_targets
from ..lookup.catalog import Catalog, is_special_alias
from ..lookup.exclusive import exclusive_pairs
from ..lookup.ownership import parse_units, skin_path
from ..lookup.query import discover, query, select
from ..lookup.resources import Client, find_media
from . import cache
from .browse import _stamp, selected_media


def layout_options(payload):
    """单条预览、清单与批量共享本次选择，平铺时不带入记住的分组偏好。"""
    organized = bool(payload.get("organized"))
    return {
        "organized": organized,
        "descriptive": True,
        "include_version": bool(payload.get("include_version")),
        "ignore_revision": payload.get("ignore_revision") is True,
        "group_type": organized and bool(payload.get("group_type")),
        "group_event": organized and bool(payload.get("group_event")),
    }


def output_plan(payload, history):
    copies = payload.get("organized") and (
        payload.get("separate") or payload.get("group_event")
    )
    return Products(merge=not copies, history=history)


class ExportLocation:
    """在明细压缩前收集实际交付位置，包括改名、合并和复用的文件。"""

    def __init__(self):
        self.folder = None
        self.file = None

    def collect(self, row):
        # 明细以正斜杠保存相对路径。批量导出时无需为每个成品构造 Path。
        for item in row.get("files", ()):
            path = item["file"]
            if self.folder is None:
                self.file = path
                self.folder = path.rpartition("/")[0]
            elif path != self.file:
                self.file = None
                while self.folder and not path.startswith(self.folder + "/"):
                    self.folder = self.folder.rpartition("/")[0]
                if not self.folder:
                    break

    def location(self, root):
        if self.folder is None:
            return {}
        info = {"folder": root / self.folder}
        if self.file:
            info["reveal_file"] = Path(self.file).name
        return info


def multiple_heroes(targets):
    return (
        len(
            {
                target.get("object") or target["id"]
                for target in targets
                if not target["id"].startswith("map:")
            }
        )
        > 1
    )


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
            diagnostics.caught("archive", exc)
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


def _resolve(
    args,
    client,
    row,
    catalog,
    kind,
    unique_only,
    *,
    keys=None,
    retry_files=None,
    statistics=False,
    evidence=None,
):
    """按本次任务的类型和独有条件筛选实际交付位置。"""
    if args.offline:
        locations, relations = offline(args, row), None
    elif keys and evidence and not statistics:
        locations, relations = selected_media(args, client, row, keys, evidence)
    else:
        locations, relations = query(args, client, row, catalog)
    if row.get("unresolved") and not args.offline:
        raise ValueError("来源不完整，无法确认所选媒体")
    client.check()
    if statistics or unique_only:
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
        pairs = []
        for n, source in sorted(keys):
            if args.offline and not any(
                c.location["source"] == source for c in locations.get(n, ())
            ):
                # 历史记录可能含当时未成功入库的项。还未规划出文件名时，重试只认该位置。
                files = [
                    name
                    for item, src, name in retry_files or ()
                    if (item, src) == (n, source)
                ]
                for name in files or [""]:
                    row.setdefault("export_errors", []).append(
                        {
                            "id": n,
                            "source": source,
                            "file": name,
                            "error": f"媒体库缺少所选位置 {n}，请核对原件",
                        }
                    )
                continue
            pairs.append((n, select(locations, n, source)))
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
    if not pairs and row.get("export_errors"):
        row.update(status="failed", wad_bytes=client.bytes_read)
    elif not pairs:
        reason = (
            "所选范围全部共用，没有独有音频"
            if row.get("shared_positions")
            else "没有匹配的音频类型"
        )
        row.update(status="skipped", reason=reason, wad_bytes=client.bytes_read)
        if row.get("lobby_missing"):
            row.update(status="partial", reason="缺少选人音频，未能取得匹配内容")
        elif row.get("ownership_issues"):
            row.update(status="partial", reason="媒体归属未能完整核实")
    return locations, relations, pairs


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
    products=None,
    prime_hero=None,
    evidence=None,
    remember=False,
):
    with ExitStack() as stack:
        client = Client(stack)
        locations, relations, pairs = _resolve(
            args,
            client,
            row,
            catalog,
            kind,
            unique_only,
            keys=keys,
            retry_files=retry_files,
            statistics=catalog is not None,
            evidence=evidence,
        )
        missing = len(row.get("export_errors", ()))
        if not pairs:
            if missing:
                row["batch"] = {
                    "total": missing,
                    "completed": 0,
                    "unavailable": missing,
                    "written": 0,
                    "reused": 0,
                    "bytes": 0,
                    "written_bytes": 0,
                }
            return
        if missing and retry_files:
            available = {(n, clip.location["source"]) for n, clip in pairs}
            retry_files = {f for f in retry_files if f[:2] in available}
        if archive:
            _archive(args, client, row, pairs, relations, progress)
        else:
            if remember:
                from .exports_history import pack_selection

                row["_picked"] = pack_selection(pairs)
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
                products=products,
                prime=prime_hero,
            )
            if missing:
                row["batch"]["total"] += missing
                row["batch"]["unavailable"] += missing
                if row["status"] == "ok":
                    row["status"] = "partial"
        row["wad_bytes"] = client.bytes_read + row.pop("range_bytes", 0)
        if (
            row.get("lobby_missing")
            and row["status"] == "ok"
            and not keys
            and retry_files is None
        ):
            row["status"] = "partial"


def export_selection(
    request: Request,
    pairs: set[tuple[int, str]],
    on_progress=None,
    *,
    retry_files=None,
    products=None,
    evidence=None,
    prime_hero=None,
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
            products=products,
            evidence=evidence,
            prime_hero=prime_hero,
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


def _scope(payload):
    scope = payload["scope"]
    groups = _groups(payload["targets"])
    client = _path(scope["client"])
    if scope.get("offline") or not client.is_dir() or not scope.get("locale"):
        raise ValueError("批量处理仅支持英雄联盟客户端目录")
    args = Request(client=client, locale=scope["locale"], media=True)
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


def _music_skins(options, hero, catalog):
    """仅对可能引用音乐的皮肤解析声明，再从音乐容器确认实际媒体。"""
    alias = hero["alias"]
    key = (_stamp(options, hero=hero), options.locale, alias)
    cached = cache.music_skins.get(key)
    if cached is not None:
        return cached

    skins = catalog.skins(hero)
    with ExitStack() as stack:
        client = Client(stack)
        discover(options, client, {"champion": hero})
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
    if key[0] != _stamp(options, hero=hero):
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


def execute(payload, on_progress, capture=None, *, merge_history=None):
    """同一客户端范围可保存原件、导出文件或只读检查事件。"""
    action = payload["action"]
    args, groups, kind = _scope(payload)
    products = None
    if action == "export":
        args = replace(
            args,
            export=directory(_path(payload["output"])),
            format=payload["format"],
            hardlink=bool(payload.get("hardlink")),
            sample_format=payload.get("sample_format", "pcm16"),
            prefix_lobby=multiple_heroes(payload["targets"]),
            **layout_options(payload),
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

    unique_only = action != "audit" and bool(payload.get("unique_only"))
    location = ExportLocation()

    def executor(options, row, elapsed, progress, catalog, version):
        retry = retries.get(row["target"], {})
        try:
            if action == "audit":
                return execute_target(options, row, elapsed, progress, catalog, version)
            unique = unique_only and bool(options.champion)
            prime_hero = None
            if (
                products
                and products.merge
                and options.organized
                and is_special_alias(row["target"])
            ):
                prime = catalog.find(row["target"])["prime_alias"]
                prime_hero = catalog.find(prime)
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
                unique_only=unique,
                products=products,
                remember=action == "export" and not retries,
                prime_hero=prime_hero,
            )
        finally:
            if action == "export":
                location.collect(row)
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
            prepare(args), result, elapsed, executor, on_progress, family_order=True
        )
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
        result.update(location.location(args.export))
    result.update(action=action, total_ms=elapsed())
    return result
