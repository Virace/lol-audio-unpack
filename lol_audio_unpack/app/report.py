"""请求内的进度通知、统计和诊断。"""

from collections import Counter
from time import monotonic

from ..failures import stop_reason
from ..lookup.events import incomplete
from ..messages import error, error_fields, known_error_code, localized
from . import diagnostics


def failure(result, exc):
    diagnostics.caught("target", exc)
    batch = result.get("batch", {})
    written = (
        "wem" in result
        or "wav" in result
        or batch.get("completed")
        or batch.get("merged")
        or batch.get("written")
        or any(row["status"] in {"ok", "partial"} for row in result.get("targets", ()))
    )
    result["status"] = "partial" if written else "failed"
    if reason := stop_reason(exc):
        result["stopped"] = reason
        # 目录试写已确认用户选择的位置。底层 I/O 异常可能含临时文件名，不直接展示。
        folders = {"originals_not_writable", "export_not_writable"}
        if (
            reason in {"storage_full", "storage_disconnected"}
            and known_error_code(exc) in folders
            and (path := exc.error_params.get("path"))
        ):
            exc = error(f"{reason}_at", path=path)
        else:
            exc = error(reason)
    result.update(error_fields(exc))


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
    issues = result["relation_issues"] = [localized(e) for e in events if incomplete(e)]
    missing = result["missing_media"] = [
        localized(e) for e in events if e.get("missing_media")
    ]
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
        or result.get("issues")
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


def exception_details(result):
    """精简前留下声明和旧原件核对的例子。一个残缺声明只按首个原因统计。"""
    counts = Counter(result.get("issue_counts", {}))
    examples = list(result.get("issue_examples", ()))
    for key in (
        "relation_issues",
        "missing_media",
        "previous_relation_issues",
        "previous_missing_media",
    ):
        for event in result.get(key, ()):
            if key.endswith("missing_media"):
                if incomplete(event):
                    continue
                reason = key
            else:
                reason = problem(event)
                if key.startswith("previous_"):
                    reason = "previous_" + reason
            if key != "relation_issues":
                counts[reason] += 1
            if len(examples) < 3:
                name = {
                    k: event[k]
                    for k in ("name", "category", "skins", "hash")
                    if k in event
                }
                examples.append({"error_code": reason, **name})
    counted = {(i.get("id"), i.get("error_code")) for i in result.get("issues", ())}
    for row in result.get("changes", ()):
        if row.get("content") != "unverified" or not row.get("error_code"):
            continue
        if (row["id"], row["error_code"]) in counted:
            continue
        counts[row["error_code"]] += 1
        if len(examples) < 3:
            examples.append(row)
    if counts:
        result["issue_counts"] = dict(counts)
    if examples:
        result["issue_examples"] = examples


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
