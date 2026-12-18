"""直接批量导出，沿用单条播放候选、完整解码和独占写入规则。"""

from copy import copy

from ..lookup.resources import identity
from .automatic import Originals
from .collection import selected
from .delivery import deliver
from .layout import destinations, media_kind, original_format
from .library import directory, fingerprint, store
from .report import ticker

__all__ = ["export_files", "media_kind"]


def _link(path, original, check):
    if original.is_symlink() or original.stat().st_dev != path.parent.stat().st_dev:
        raise ValueError("硬链接需要和原件在同一卷，请关闭硬链接后导出")
    check()
    try:
        path.hardlink_to(original)
    except FileExistsError:
        if path.is_symlink() or not path.samefile(original):
            raise FileExistsError(
                f"已有文件不是该原件的硬链接，未覆盖 {path}"
            ) from None
        return False
    except OSError as exc:
        raise ValueError("无法创建硬链接，请关闭硬链接后导出") from exc
    return True


def export_files(
    options,
    client,
    locations,
    result,
    elapsed,
    on_progress,
    *,
    pairs=None,
    relations=None,
    retry_files=None,
    merged=None,
    prime=None,
):
    # 精确勾选一个同号位置时仍按完整目录命名，避免与同号的其他来源冲突。
    if pairs is None:
        pairs = selected(options, locations)
    pairs.sort(key=lambda pair: (pair[1].location["source"], pair[1].offset))
    root = options.export
    if (options.group_event or options.descriptive) and relations is not None:
        relations = list(relations)
    paths = destinations(
        options, locations, pairs, relations, retry_files, result, prime=prime
    )

    client.check()
    originals = (
        None
        if options.offline
        else Originals(options, client, result, pairs, relations or ())
    )
    root_ready = merged is None
    if root_ready:
        directory(root, create=True)
    stats = result["batch"] = {
        "total": len(paths),
        "completed": 0,
        "written": 0,
        "reused": 0,
        "unavailable": 0,
        "bytes": 0,
        "written_bytes": 0,
    }
    if merged is not None:
        stats["merged"] = 0
    result["export"] = root
    if not options.summary:
        result["files"] = []
    update = ticker(result, on_progress)
    single = copy(options)
    previous = None
    for relative, (number, clip, event) in paths.items():
        fmt = relative.suffix[1:]
        row = {
            "id": number,
            "source": clip.location["source"],
            "file": relative.as_posix(),
            "format": fmt,
        }
        if event is not None:
            row["event"] = event
        path = root / relative
        try:
            # 即使合并独立文件，也要先登记每个原始位置、皮肤及事件。
            if merged is not None:
                if clip is not previous:
                    data = originals.read(number, clip)
                    digest = fingerprint(data)
                    previous = clip
                key = digest, fmt
                if key in merged:
                    # 失败重试可能与上轮已完成的目标共享文件，不能仅凭旧摘要认定已交付。
                    if merged[key]:
                        existing, stamp = merged[key]
                        if existing.is_symlink() or identity(existing.stat()) != stamp:
                            raise ValueError(
                                f"已合并的文件发生变化，请重新核对 {existing}"
                            )
                    stats["merged"] += 1
                    stats["total"] -= 1
                    if not merged[key]:
                        stats["merged_failed"] = stats.get("merged_failed", 0) + 1
                    if update:
                        update()
                    continue
                # 首个路径是唯一交付目标。失败仍由该路径重试，不另写第二份。
                merged[key] = None
                if not root_ready:
                    directory(root, create=True)
                    root_ready = True
            # 逐级拒绝符号链接和目录联接，不跟随已有链接写入所选目录之外。
            folder = root
            for part in relative.parts[:-1]:
                folder = directory(folder / part, create=True)
            if path.is_symlink() or path.is_junction():
                raise FileExistsError(f"输出位置为链接，拒绝写入 {path}")
            if clip is not previous:
                data = originals.read(number, clip) if originals else clip.read()
                previous = clip
            if fmt != "wav" and options.hardlink:
                original = (
                    originals.objects.path(
                        fingerprint(data), lobby=bool(clip.location.get("lobby"))
                    )
                    if originals
                    else type(path)(clip.location["file"])
                )
                created = _link(path, original, client.check)
                row["hardlink"] = True
            elif fmt != "wav":
                created = store(path, data, client.check)
            else:
                single.select_ids, single.wav = (number,), path
                single.input_ext = original_format(clip.location)
                detail = {}
                deliver(data, single, detail, elapsed, client.check, reuse=True)
                created = not detail["reused"]
                row["frames"] = detail["frames"]
                row["sample_format"] = detail["pcm"]["format"]
            stat = path.stat()
            length = stat.st_size
        except Exception as exc:  # noqa: BLE001  逐项保留解码和交付失败，来源变化必须停止。
            client.check()
            stats["unavailable"] += 1
            result.setdefault("export_errors", []).append(
                dict(row, error=f"{type(exc).__name__}: {exc}")
            )
        else:
            if merged is not None:
                merged[key] = path, identity(stat)
            stats["completed"] += 1
            stats["written" if created else "reused"] += 1
            stats["bytes"] += length
            if created:
                stats["written_bytes"] += length
            if not options.summary:
                result["files"].append(dict(row, bytes=length, reused=not created))
        if update:
            update()
    if originals:
        originals.flush()
    client.check()
    if not stats["completed"] and (merged is None or stats["total"]):
        result["status"] = "failed"
    elif (
        stats["unavailable"]
        or stats.get("merged_failed")
        or result.get("missing_media")
        or result.get("ownership_issues")
    ):
        result["status"] = "partial"
    else:
        result["status"] = "ok"
