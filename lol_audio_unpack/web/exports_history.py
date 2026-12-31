"""保留最近任务的范围和汇总，已定位到原件的导出可以重跑。独立成品的位置、运行报告和诊断日志不随记录保存。"""

import json
import zlib
from pathlib import Path

from ..app import paths
from ..app.library import encode
from ..formats import DEFAULT_SAMPLE_FORMAT
from ..lookup.labels import label
from ..lookup.lobby import PARTS
from ..messages import current_language, error, message
from . import profile
from .positions import (
    RestoredSelection,
    SavedSelection,
    group_positions,
    keep_ogg,
    merged_targets,
    retry_groups,
    submitted_target,
)
from .progress import display_overall
from .source_stamp import verify_archives
from .sources import build_label, map_label

_LIMIT = 20
_LOBBY_KINDS = {folder: kind for kind, folder, _ in PARTS}
_OPTIONS = (
    "label",
    "format",
    "sample_format",
    "filename",
    "naming_language",
    "name_language",
    "hardlink",
    "organized",
    "include_version",
    "ignore_revision",
    "save_as",
    "group_type",
    "group_event",
    "separate",
    "filter",
    "category",
    "lobby",
    "unique_only",
)


def _version(row):
    folder = row.get("originals", {}).get("version")
    return Path(folder).name if folder else None


def _target_name(target):
    return target["id"].replace("map:", "map-", 1).lower()


def _saved_scope(scope, version):
    saved = {"library": version}
    if "locale" in scope:
        saved["locale"] = scope["locale"]
    if "source_ref" in scope:
        saved["manifest_stamp"] = scope["source_stamp"]
    elif "manifest_stamp" in scope and "locale" in scope:
        saved["manifest_stamp"] = scope["manifest_stamp"]
    return saved


def _batch(payload, rows, selected):
    targets = {_target_name(t): t for t in selected}
    items = SavedSelection()
    omitted = 0
    for row in rows:
        sources = row.pop("_picked", None)
        version = _version(row)
        if not sources or not version:
            if row["status"] != "skipped":
                omitted += 1
            continue
        target = targets[submitted_target(row).lower()]
        scope = _saved_scope(payload["scope"], version)
        name = target["id"]
        if name.startswith("map:"):
            scope["map"] = int(name[4:])
        else:
            # 库内按正式英雄名登记，数字输入和大小写差异只在本次提交时有效。
            scope["champion"] = target["id"] = row["target"]
            if target.get("skins"):
                scope["skin_ids"] = target["skins"]
        items.append((scope, sources))
        items.remember_layout(scope, row)
    return items, omitted


_SCOPE = ("locale", "champion", "map", "skin_ids", "lobby", "category")
_TARGET = ("id", "object", "name", "mode", "skins")
_FLAGS = (
    "save_as",
    "hardlink",
    "include_version",
    "organized",
    "group_event",
    "separate",
)


def _fields(data, keys):
    return {k: data[k] for k in keys if k in data}


def _selection(payload, rows, *, replay):
    """保留当时选中的声音。找不到原件库的组只供查看，不会通过客户端补查。"""
    executed = {row["group"]: row for row in rows} if replay else {}
    groups = group_positions(payload["items"])
    items = RestoredSelection()
    omitted = 0
    for key, retry in retry_groups(groups, payload.get("retry")):
        scope, stamp, selected = groups[key]
        saved = _fields(scope, _SCOPE)
        entry = {"scope": saved}
        if replay:
            row = executed.get(key, {})
            if version := scope.get("library") or _version(row):
                saved.update(_saved_scope(scope, version))
                entry["stamp"] = stamp
                items.remember_layout(saved, row, stamp)
            else:
                omitted += 1
        pairs = selected
        if retry and retry.get("export_errors"):
            pairs = dict.fromkeys(
                (r["id"], r["source"]) for r in retry["export_errors"]
            )
        items.extend(
            {
                **entry,
                "id": n,
                "source": src,
                "preferred": selected[n, src],
            }
            for n, src in pairs
        )
    return items, omitted


def _targets(payload, rows):
    """按任务实际范围裁剪。重试某个输出时只记数量，不保存失败文件清单。"""
    items = payload.get("items")
    retry = payload.get("retry")
    wanted = None
    if isinstance(items, SavedSelection):
        counts = items.counts()
        wanted = {}
        for key, failed in retry_groups(counts, retry):
            scope, _ = counts[key]
            name = scope.get("champion") or f"map-{scope['map']}"
            wanted[name.lower()] = failed
    elif retry:
        wanted = {r["target"].lower(): r for r in retry}
    entries = {t["id"]: _fields(t, _TARGET) for t in payload["targets"]}
    if payload["kind"] == "batch":
        # 历史重跑按当时合并后的皮肤取原件，不能只保存第一个提交键的选择。
        for alias, primary in merged_targets(retry or rows).items():
            entry = entries[primary]
            extra = entries.pop(alias)
            if entry.get("skins") and extra.get("skins"):
                entry["skins"] = sorted(set(entry["skins"]).union(extra["skins"]))
            else:
                entry.pop("skins", None)
    targets = []
    for entry in entries.values():
        name = _target_name(entry)
        if wanted is not None and name not in wanted:
            continue
        if wanted and (failed := wanted[name]):
            errors = failed.get("export_errors") or failed.get("archive_errors")
            if errors:
                entry["failed_count"] = len(errors)
        targets.append(entry)
    return targets


def _objects(targets, items):
    if targets:
        return {t.get("object") or t["id"]: t.get("name") or t["id"] for t in targets}
    names = {}
    for item in items:
        scope = item["scope"]
        if name := scope.get("champion"):
            names[name] = name
        elif "map" in scope:
            names[scope["map"]] = map_label(scope["map"], None)
    return names


def _options(payload, rows, items):
    options = _fields(payload, _OPTIONS)
    if (
        options.get("filename")
        and Path(options["filename"]).name != options["filename"]
    ):
        options.pop("filename")
    scope = payload.get("scope", {})
    editions = {
        (build_label(row["versions"]), row.get("locale"))
        for row in rows
        if row.get("versions")
    }
    if len(editions) == 1:
        options["version"], options["locale"] = editions.pop()
    elif editions:
        options["edition_count"] = len(editions)
    else:
        if payload.get("builds"):
            options["version"] = build_label(payload["builds"])
        if scope.get("locale"):
            options["locale"] = scope["locale"]
        elif items:
            locales = {i["scope"].get("locale") for i in items}
            if len(locales) == 1 and None not in locales:
                options["locale"] = locales.pop()
    return options


def _totals(result):
    """仅保留应用层的计数，不将报告、文件位置或诊断信息写入工作台配置。"""
    totals = result.get("totals", {})
    summary = _fields(
        totals,
        (
            "planned",
            "unstarted",
            "positions",
            "multiple_sources",
            "checked",
            "lobby_positions",
            "duplicate_positions",
            "catalog_wad_bytes",
            "wad_bytes",
        ),
    )
    for key in (
        "statuses",
        "batch",
        "relations",
        "issue_counts",
        "content_counts",
        "relation_counts",
        "event_counts",
    ):
        if key in totals:
            summary[key] = {k: v for k, v in totals[key].items() if type(v) is int}
    return summary


def _lobby_kind(item):
    # 同一英雄的三种大厅声音共用编号和文件名，只有来源目录能区分。
    if item["source"].endswith(".ogg"):
        folder = item["source"].rpartition("/")[0].rpartition("/")[2]
        return _LOBBY_KINDS.get(folder)


def _sources(summary):
    names = summary["source_names"]
    language = current_language()
    title = ("、" if language == "zh" else ", ").join(names)
    if summary["object_count"] > len(names):
        title += "等" if language == "zh" else "…"
    parts = [title]
    if kind := summary.get("source_lobby"):
        parts.append(label(kind, language))
    elif "source_media_id" in summary:
        parts.append(f"ID {summary['source_media_id']}")
    if count := summary.get("edition_count"):
        parts.append(message("task_editions_count", count=count))
    else:
        parts += [summary.get("version"), summary.get("locale")]
    return dict(summary, sources=" · ".join(filter(None, parts)))


def _record(payload, task, *, finished):
    result = task.get("result", {})
    rows = result.get("targets", ())
    batch = payload["kind"] == "batch" or isinstance(
        payload.get("items"), SavedSelection
    )
    available = (
        finished
        and payload["action"] == "export"
        and task["status"] in ("ok", "partial")
        and not payload.get("retry")
    )
    targets, items, picked, omitted = [], [], [], 0
    if batch:
        targets = _targets(payload, rows)
        if available:
            if payload["kind"] == "batch":
                picked, omitted = _batch(payload, rows, targets)
            else:
                picked = payload["items"]
        count = sum(len(ids) for _, sources in picked for ids in sources.values())
    else:
        items, omitted = _selection(payload, rows, replay=available)
        count = sum("library" in i["scope"] for i in items) if available else 0
    options = _options(payload, rows, items)
    names = _objects(targets, items)
    summary = {
        "task_id": task["id"],
        "kind": "batch" if batch else "selection",
        "action": payload["action"],
        "label": payload["label"],
        "format": options.get("format"),
        "source_names": list(names.values())[:3],
        **_fields(
            options,
            ("naming_language", "name_language", "version", "locale", "edition_count"),
        ),
        "at": task["at"],
        "status": task["status"],
        "elapsed": task.get("elapsed", 0),
        "retry_of": task.get("retry_of"),
        "retry_failed": bool(payload.get("retry")),
        "repeatable": available and count > 0,
        # 可重跑记录显示能恢复的位置数，其他批量记录沿用提交的来源数。
        "count": count or (len(targets) if batch else len(items)),
        "object_count": len(names),
        "omitted": omitted,
        **{key: bool(options.get(key)) for key in _FLAGS},
    }
    if len(items) == 1:
        summary["source_media_id"] = items[0]["id"]
        if kind := _lobby_kind(items[0]):
            summary["source_lobby"] = kind
    record = {
        "options": options,
        "targets": targets,
        "items": items,
        "picked": picked,
        "totals": _totals(result),
        "overall": _fields(
            task.get("overall", {}),
            (
                "total",
                "completed",
                "unit",
                "unit_id",
                "object_id",
                "object_name",
                "mode",
            ),
        ),
    }
    if available:
        record["multiple_ids"] = (picked if batch else items).multiple_ids
        record["layout_names"] = (picked if batch else items).layout_names
        record["keep_ogg"] = keep_ogg(payload.get("items"))
    return summary, record


def remember(payload, result, *, task):
    """同一任务只写一次。批量原件定位按容器压缩保存，不在任务列表中展开。"""
    try:
        summary, record = _record(
            payload, dict(task, status=result["status"], result=result), finished=True
        )
    finally:
        for row in result.get("targets", ()):
            row.pop("_picked", None)
            row.pop("_multiple_ids", None)
            row.pop("_layout_names", None)
    packed = zlib.compress(encode(record), level=1)
    with profile.database() as db:
        # 在同一条写语句中判重，避免并行的单条另存和主任务先读后写相互阻塞。
        lookup = "SELECT seq FROM exports WHERE json_extract(CAST(summary AS TEXT), '$.task_id')=?"
        inserted = db.execute(
            f"INSERT INTO exports(summary,selection) SELECT ?,? WHERE NOT EXISTS ({lookup}) RETURNING seq",
            (encode(summary), packed, task["id"]),
        ).fetchone()
        if not inserted:
            return db.execute(lookup, (task["id"],)).fetchone()[0]
        db.execute(
            "DELETE FROM exports WHERE seq NOT IN "
            "(SELECT seq FROM exports ORDER BY seq DESC LIMIT ?)",
            (_LIMIT,),
        )
        return inserted[0]


def _read(seq, raw):
    summary = json.loads(raw)
    # 无法定位的行不对外提供重跑入口，也不改写或迁移数据库。
    task_id = summary.get("task_id")
    if (
        not isinstance(task_id, str)
        or not task_id
        or not isinstance(summary.get("source_names"), list)
    ):
        return None
    return dict(_sources(summary), id=seq)


def recent():
    with profile.database() as db:
        return [
            task
            for seq, summary in db.execute(
                "SELECT seq,summary FROM exports ORDER BY seq DESC LIMIT ?", (_LIMIT,)
            )
            if (task := _read(seq, summary))
        ]


def _load(record_id):
    if type(record_id) is not int or record_id < 1:
        raise error("task_record_id_invalid")
    with profile.database() as db:
        row = db.execute(
            "SELECT summary,selection FROM exports WHERE seq=?", (record_id,)
        ).fetchone()
    if not row:
        raise error("task_record_missing")
    summary = _read(record_id, row[0])
    if not summary:
        raise error("task_record_id_invalid")
    record = json.loads(zlib.decompress(row[1]))
    if not isinstance(record.get("options"), dict):
        raise error("task_record_not_repeatable")
    return summary, record


def _detail(summary, record):
    items = [
        {
            **_fields(item, ("id", "source", "preferred")),
            "scope": _fields(item["scope"], _SCOPE),
        }
        for item in record["items"]
    ]
    for item in items:
        if kind := _lobby_kind(item):
            item.update(lobby=kind, title=label(kind, current_language()))
    return {
        **summary,
        **_fields(record, ("options", "targets", "totals")),
        "overall": display_overall(record["overall"]),
        "items": items,
    }


def detail(record_id):
    return _detail(*_load(record_id))


def task_detail(payload, task):
    if task.get("record_id"):
        return detail(task["record_id"])
    summary, record = _record(payload, task, finished=False)
    return _detail(dict(_sources(summary), id=None), record)


def restore(record_id, output=None):
    """仅从本机记录恢复。始终使用当前默认位置或这次明确选中的另存目录。"""
    summary, record = _load(record_id)
    if not summary["repeatable"]:
        raise error("task_record_not_repeatable")
    request = _fields(record["options"], _OPTIONS)
    # 旧记录未注明采样格式时，原来的有效值始终是 PCM16，不能套用新偏好。
    request.setdefault("sample_format", DEFAULT_SAMPLE_FORMAT)
    if "naming_language" not in request or not isinstance(
        record.get("multiple_ids"), dict
    ):
        raise error("task_record_not_repeatable")
    if request.get("save_as"):
        if not isinstance(output, str) or not Path(output).is_absolute():
            raise error("task_repeat_output_required")
    else:
        default = paths.layout()["output"]
        if output is not None and Path(output) != Path(default):
            raise error("task_repeat_output_changed")
        output = default
    if record["picked"]:
        verify_archives(scope for scope, _ in record["picked"])
        request["items"] = SavedSelection(
            record["picked"],
            record["multiple_ids"],
            record.get("layout_names"),
            keep_ogg=record.get("keep_ogg") is True,
        )
        request["targets"] = record["targets"]
    else:
        verify_archives(item["scope"] for item in record["items"])
        request["items"] = RestoredSelection(
            (i for i in record["items"] if i["scope"].get("library")),
            record["multiple_ids"],
            record.get("layout_names"),
            keep_ogg=record.get("keep_ogg") is True,
        )
    if not request["items"]:
        raise error("task_repeat_no_originals")
    return dict(request, kind="selection", action="export", output=output)


def clear():
    with profile.database() as db:
        db.execute("DELETE FROM exports")
    return {"ok": True}
