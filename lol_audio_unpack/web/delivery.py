"""批量和精确选择共用交付规则，交给应用层保存原件或独立文件。"""

from contextlib import ExitStack
from pathlib import Path
from time import perf_counter

from ..app import Request, diagnostics, file_jobs
from ..app.automatic import Originals
from ..app.collection import query_offline
from ..app.export import export_files, export_order
from ..app.export_names import ExportNames
from ..app.layout import destinations, media_kind, needs_source_suffix
from ..app.products import Products
from ..app.report import batch_stats, compact, delivery_status, failure, ticker
from ..app.run import multiple_sources, prepare
from ..formats import DEFAULT_SAMPLE_FORMAT
from ..lookup.exclusive import exclusive_pairs
from ..lookup.query import query, select
from ..lookup.resources import Client
from ..messages import current_language, error, error_fields, message
from .browse import selected_media
from .positions import pack_selection


def layout_options(payload):
    """单条预览、清单与批量共享本次选择，平铺时不带入记住的分组偏好。"""
    organized = bool(payload.get("organized"))
    return {
        "language": current_language(),
        "naming_language": payload.get("naming_language", current_language()),
        "name_language": payload.get("name_language", "audio"),
        "organized": organized,
        "descriptive": True,
        "include_version": bool(payload.get("include_version")),
        "ignore_revision": payload.get("ignore_revision") is True,
        "group_type": organized and bool(payload.get("group_type")),
        "group_event": organized and bool(payload.get("group_event")),
    }


def export_options(payload):
    return {
        **layout_options(payload),
        "format": payload["format"],
        "sample_format": payload.get("sample_format", DEFAULT_SAMPLE_FORMAT),
        "hardlink": bool(payload.get("hardlink")),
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
        raise error("archive_position_duplicate")
    pairs.sort(key=export_order)
    stats = row["batch"] = batch_stats(len(pairs))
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

    with file_jobs.executor(len(pairs)) as submit:
        for group in file_jobs.blocks(
            pairs, lambda pair: pair[1].location.get("bytes", 0)
        ):
            schedule = file_jobs.object_jobs(submit)
            jobs = [
                file_jobs.defer_errors(originals.prepare, number, clip, schedule)
                for number, clip in group
            ]
            for (number, clip), finish in zip(group, jobs, strict=True):
                before = originals.stats["added"]
                try:
                    length = len(finish())
                except (OSError, EOFError, ValueError) as exc:
                    diagnostics.caught("archive", exc)
                    client.check()
                    row.setdefault("archive_errors", []).append(
                        {
                            "id": number,
                            "source": clip.location["source"],
                            "stage": "archive",
                            **error_fields(exc),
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
            # 回调持有原件，先释放这一组，再准备下组的输入。
            del jobs, finish
            if update:
                try:
                    update()
                except KeyboardInterrupt:
                    checkpoint()
                    raise
    checkpoint()
    client.check()
    row["status"] = delivery_status(row, stats)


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
        raise error("standard_lobby_missing")
    if entry.record.size != location["bytes"]:
        return False
    data = entry.read()
    if len(data) != entry.record.size or not data.startswith(b"OggS"):
        raise error("standard_lobby_incomplete")
    return clip.read() == data


def _select_pairs(locations, row, offline, keys, kind, retry_files):
    if keys is None:
        return [
            (n, clip)
            for n, clips in locations.items()
            for clip in clips
            if not kind or media_kind(clip.location) == kind
        ]
    pairs = []
    for number, source in sorted(keys):
        if offline and not any(
            clip.location["source"] == source for clip in locations.get(number, ())
        ):
            # 历史记录可能含未能入库的位置。缺少原件时不从当前客户端补查。
            _missing_position(row, number, source, retry_files)
            continue
        pairs.append((number, select(locations, number, source)))
    if kind and any(media_kind(clip.location) != kind for _, clip in pairs):
        raise error("retry_type_changed")
    return pairs


def _missing_position(row, number, source, retry_files):
    files = [
        name for item, src, name in retry_files or () if (item, src) == (number, source)
    ]
    # 还未规划出文件名时，重试只认该位置。
    for name in files or [""]:
        row.setdefault("export_errors", []).append(
            {
                "id": number,
                "source": source,
                "file": name,
                "stage": "locate",
                **error_fields(error("export_position_missing", media_id=number)),
            }
        )


def _mark_empty(row, bytes_read):
    row["wad_bytes"] = bytes_read
    if row.get("export_errors"):
        row["status"] = "failed"
        return
    if row.get("lobby_missing"):
        status, reason = "partial", "batch_lobby_unavailable"
    elif row.get("ownership_issues"):
        status, reason = "partial", "batch_ownership_unverified"
    elif row.get("shared_positions"):
        status, reason = "skipped", "batch_shared_only"
    else:
        status, reason = "skipped", "batch_no_audio_match"
    row.update(status=status, reason_code=reason, reason=message(reason))


def _retry_keys(keys, retry_files):
    # 先缩小到失败位置，避免重新查询同组中已经成功的声音。
    if retry_files is not None:
        failed = {(n, source) for n, source, _ in retry_files}
        if keys is not None and not failed <= keys:
            raise error("retry_position_mismatch")
        keys = failed
    if keys is not None and not keys:
        raise error("export_position_required")
    return keys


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
    keys = _retry_keys(keys, retry_files)
    if args.offline:
        locations, relations = query_offline(args, row)
    elif keys and evidence and not statistics:
        locations, relations = selected_media(args, client, row, keys, evidence)
    else:
        locations, relations = query(args, client, row, catalog)
    if row.get("unresolved") and not args.offline:
        raise error("export_sources_incomplete")
    client.check()
    if statistics or unique_only:
        row.update(
            ids=len(locations),
            multiple_sources=multiple_sources(locations),
            query_wad_bytes=client.bytes_read,
        )
    pairs = _select_pairs(locations, row, args.offline, keys, kind, retry_files)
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
            raise error("retry_unique_changed")
    row["positions"] = len(pairs)
    if args.lobby or row.get("scope", {}).get("lobby"):
        row["lobby_positions"] = sum("lobby" in c.location for _, c in pairs)
    if not pairs:
        _mark_empty(row, client.bytes_read)
    return locations, relations, pairs


def preview_paths(
    args,
    *,
    catalog=None,
    kind=None,
    unique_only=False,
    keys=None,
    evidence=None,
    prime_hero=None,
):
    """按交付次序为第一个有效位置规划文件名，不解码、不登记原件或创建目录。"""
    with ExitStack() as stack:
        client = Client(stack)
        row = {}
        locations, relations, pairs = _resolve(
            args, client, row, catalog, kind, unique_only, keys=keys, evidence=evidence
        )
        if missing := row.get("export_errors"):
            raise error("export_position_missing", media_id=missing[0]["id"])
        if not pairs:
            return []
        # 路径取决于同号位置和完整事件声明，只缩小命名范围，不裁剪查询证据。
        names = ExportNames(args, row, prime=prime_hero, catalog=catalog)
        paths = destinations(
            args,
            locations,
            [min(pairs, key=export_order)],
            relations,
            None,
            row,
            names=names,
        )
        client.check()
        # 批量确认只展示第一组路径；单条预览仍列出不同事件下的全部成品。
        preview = list(paths)
        if keys is None:
            preview = preview[: 2 if args.format == "both" else 1]
        return [
            {
                "folder": str(path.parent) if path.parent.parts else "",
                "stem": path.stem,
                "suffix": path.suffix,
                **({"name_fallback": True} if names.fallback else {}),
            }
            for path in preview
        ]


def deliver(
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
    decoders=None,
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
                row["batch"] = batch_stats(missing, unavailable=missing)
            return
        if missing and retry_files:
            available = {(n, clip.location["source"]) for n, clip in pairs}
            retry_files = {f for f in retry_files if f[:2] in available}
        if archive:
            _archive(args, client, row, pairs, relations, progress)
        else:
            if remember:
                row["_picked"] = pack_selection(pairs)
            if remember or keys:
                # 可重跑的组即使没有同号来源，也要记下空列表，区别于未保存该信息的旧记录。
                row["_multiple_ids"] = sorted(
                    {n for n, _ in pairs if needs_source_suffix(args, locations, n)}
                )
            names = ExportNames(
                args, row, prime=prime_hero, catalog=catalog, for_library=True
            )
            row["_layout_names"] = names.snapshot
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
                names=names,
                decoders=decoders,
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
        raise error("export_selection_incomplete")
    row = {"status": "ok"}
    start = perf_counter()
    try:
        deliver(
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
