"""请求内的进度通知、统计和诊断。"""

from collections import Counter
from time import monotonic

from ..lookup.events import incomplete
from ..lookup.resources import ChoiceRequired
from . import diagnostics


def failure(result, exc):
    diagnostics.caught("target", exc)
    written = (
        "wem" in result or "wav" in result or result.get("batch", {}).get("written")
    )
    result["status"] = "partial" if written else "failed"
    if isinstance(exc, ChoiceRequired):
        result["choice"] = exc.field
        result["error"] = str(exc)
    else:
        result["error"] = f"{type(exc).__name__}: {exc}"


def progress(on_progress, result, phase, **fields):
    if on_progress is not None:
        on_progress({"target": result.get("target"), "phase": phase, **fields})


def batch_stats(total: int, unavailable: int = 0) -> dict[str, int]:
    return {
        "total": total,
        "completed": 0,
        "written": 0,
        "reused": 0,
        "unavailable": unavailable,
        "bytes": 0,
        "written_bytes": 0,
    }


def ticker(result, on_progress):
    """大型对象每秒至多通知一次。没有订阅时跳过计时。"""
    if on_progress is None:
        return None
    previous = monotonic()

    def update():
        nonlocal previous
        now = monotonic()
        if now - previous >= 1:
            progress(on_progress, result, "media", **result["batch"])
            previous = now

    return update


def problem(event):
    if event.get("unresolved_events"):
        return "play_event"
    if event.get("play_status", event["status"]) == "unsupported":
        return "unsupported"
    if event.get("missing_banks"):
        return "missing_bank"
    if event.get("missing_ids"):
        return "missing_target"
    if event.get("unsupported_ids"):
        return "unsupported_node"
    if (
        event.get("empty_ids")
        and event.get("play_status", event["status"]) == "partial"
    ):
        return "empty_branch"
    return event.get("play_status", event["status"])


def relations_report(events, result):
    issues = result["relation_issues"] = [e for e in events if incomplete(e)]
    missing = result["missing_media"] = [e for e in events if e.get("missing_media")]
    result["relations"] = {
        "events": len(events),
        "links": sum(len(e["targets"]) for e in events),
        "control_only": sum(bool(e.get("control_only")) for e in events),
        "issues": len(issues),
        "missing_media": len(missing),
    }
    result["issue_counts"] = dict(Counter(problem(e) for e in issues))


def has_incomplete_results(result, unavailable: int) -> bool:
    """已处理完的范围仍可能缺媒体或关系证据，不能只看文件是否取回。"""
    return bool(
        unavailable
        or result.get("ownership_issues")
        or result.get("relation_issues")
        or result.get("missing_media")
        or result.get("previous_relation_issues")
        or result.get("previous_missing_media")
        or result.get("event_counts", {}).get("unverified")
        or result.get("content_counts", {}).get("unverified")
    )


def delivery_status(result, stats) -> str:
    """全部并入先前成品时，本目标没有新增文件也已完成交付。"""
    if not stats["completed"] and not stats.get("merged"):
        return "failed"
    return "partial" if has_incomplete_results(result, stats["unavailable"]) else "ok"


def compact(result):
    if "ownership" in result:
        result["checked"] = result.pop("ownership")["checked"]
    if "previous_relation_issues" in result:
        result["previous_issues"] = len(result.pop("previous_relation_issues"))
        result["previous_missing"] = len(result.pop("previous_missing_media"))
    for key in (
        "sources",
        "bins",
        "bin",
        "skin_ids",
        "categories",
        "relation_issues",
        "missing_media",
        "changes",
        "candidates",
        "event_changes",
    ):
        result.pop(key, None)


def totals(rows, planned, catalog_bytes):
    counts = Counter(row["status"] for row in rows)
    data = {
        "planned": planned,
        "unstarted": planned - len(rows),
        "statuses": dict(counts),
    }
    for key in ("positions", "multiple_sources", "checked"):
        data[key] = sum(row.get(key, 0) for row in rows)
    if any("lobby_positions" in row for row in rows):
        data["lobby_positions"] = sum(row.get("lobby_positions", 0) for row in rows)
    data["catalog_wad_bytes"] = catalog_bytes
    data["wad_bytes"] = catalog_bytes + sum(row.get("wad_bytes", 0) for row in rows)
    for key in (
        "batch",
        "relations",
        "issue_counts",
        "content_counts",
        "relation_counts",
        "event_counts",
    ):
        summary = Counter()
        for row in rows:
            summary.update(row.get(key, {}))
        if summary:
            data[key] = dict(summary)
    return data
