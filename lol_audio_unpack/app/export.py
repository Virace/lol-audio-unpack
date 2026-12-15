"""直接批量导出，沿用单条播放候选、完整解码和独占写入规则。"""

from copy import copy

from .collection import selected
from .delivery import deliver
from .library import fingerprint, store
from .report import ticker


def export_files(options, client, locations, result, elapsed, on_progress):
    pairs = selected(options, locations)
    pairs.sort(key=lambda pair: (pair[1].location["source"], pair[1].offset))
    root = options.export
    paths = {}
    for number, clip in pairs:
        if type(number) is not int or not 0 <= number <= 0xFFFFFFFF:
            raise ValueError(f"媒体 ID 无效 {number}")
        source = clip.location["source"]
        suffix = (
            "-" + fingerprint(source.encode())[:16]
            if len(locations[number]) > 1
            else ""
        )
        path = root / f"{number}{suffix}.{options.format}"
        if path in paths:
            raise ValueError(f"同一位置的媒体无法唯一命名 {number} {source}")
        paths[path] = (number, clip)

    client.check()
    root.mkdir(exist_ok=True)
    stats = result["batch"] = {
        "total": len(pairs),
        "completed": 0,
        "written": 0,
        "reused": 0,
        "unavailable": 0,
        "bytes": 0,
        "written_bytes": 0,
    }
    result["export"] = root
    if not options.summary:
        result["files"] = []
    update = ticker(result, on_progress)
    single = copy(options)
    for path, (number, clip) in paths.items():
        row = {"id": number, "source": clip.location["source"], "file": path.name}
        try:
            data = clip.read()
            if options.format == "wem":
                created = store(path, data, client.check)
            else:
                single.select_ids, single.wav = (number,), path
                detail = {}
                deliver(data, single, detail, elapsed, client.check, reuse=True)
                created = not detail["reused"]
                row["frames"] = detail["frames"]
            length = path.stat().st_size
        except Exception as exc:  # noqa: BLE001  逐项保留解码和交付失败，来源变化必须停止。
            client.check()
            stats["unavailable"] += 1
            result.setdefault("export_errors", []).append(
                dict(row, error=f"{type(exc).__name__}: {exc}")
            )
            continue
        stats["completed"] += 1
        stats["written" if created else "reused"] += 1
        stats["bytes"] += length
        if created:
            stats["written_bytes"] += length
        if not options.summary:
            result["files"].append(dict(row, bytes=length, reused=not created))
        if update:
            update()
    client.check()
    if not stats["completed"]:
        result["status"] = "failed"
    elif (
        stats["unavailable"]
        or result.get("missing_media")
        or result.get("ownership_issues")
    ):
        result["status"] = "partial"
    else:
        result["status"] = "ok"
