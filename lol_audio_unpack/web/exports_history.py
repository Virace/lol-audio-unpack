"""保留最近任务的范围和汇总，已定位到原件的导出可以重跑。独立成品的位置、运行报告和诊断日志不随记录保存。"""

import json
import zlib
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from ..app import paths
from ..app.library import encode, fingerprint
from ..lookup.lobby import PARTS
from . import profile
from .sources import _build, map_label

_LIMIT = 20
_LOBBY_TITLES = {folder: title for _, folder, title in PARTS}
_OPTIONS = (
    "label",
    "format",
    "sample_format",
    "filename",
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


def pack_selection(pairs):
    """批量筛选后立即按容器收拢 ID，不保留读取回调或每条声音的目录和声明。"""
    sources = {}
    for number, clip in pairs:
        sources.setdefault(clip.location["source"], []).append(number)
    return sources


class SavedSelection(list):
    """批量重跑按当时的位置取用，不重新展开整位英雄或后来入库的声音。"""

    def counts(self):
        return {
            fingerprint(encode(scope)): (scope, sum(map(len, sources.values())))
            for scope, sources in self
        }

    def groups(self):
        groups = {}
        for scope, sources in self:
            selected = {
                (number, source): None
                for source, numbers in sources.items()
                for number in numbers
            }
            groups[fingerprint(encode(scope))] = scope, scope["library"], selected
        return groups


def _version(row):
    folder = row.get("originals", {}).get("version")
    return Path(folder).name if folder else None


def _target_name(target):
    return target["id"].replace("map:", "map-", 1).lower()


def _batch(payload, rows):
    targets = {_target_name(t): t for t in payload["targets"]}
    items = SavedSelection()
    omitted = 0
    for row in rows:
        sources = row.pop("_picked", None)
        version = _version(row)
        if not sources or not version:
            if row["status"] != "skipped":
                omitted += 1
            continue
        target = targets[row["target"].lower()]
        scope = {"library": version, "locale": payload["scope"]["locale"]}
        name = target["id"]
        if name.startswith("map:"):
            scope["map"] = int(name[4:])
        else:
            scope["champion"] = name
            if target.get("skins"):
                scope["skin_ids"] = target["skins"]
        items.append((scope, sources))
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
    from .selection import _groups, _retries

    versions = {row["group"]: _version(row) for row in rows} if replay else {}
    groups = _groups(payload["items"])
    items = []
    omitted = 0
    for key, retry in _retries(groups, payload.get("retry")):
        scope, stamp, selected = groups[key]
        saved = _fields(scope, _SCOPE)
        entry = {"scope": saved}
        if replay:
            if version := scope.get("library") or versions.get(key):
                saved["library"] = version
                entry["stamp"] = stamp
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


def _targets(payload):
    """按任务实际范围裁剪。重试某个输出时只记数量，不保存失败文件清单。"""
    from .selection import _retries

    items = payload.get("items")
    retry = payload.get("retry")
    wanted = None
    if isinstance(items, SavedSelection):
        counts = items.counts()
        wanted = {}
        for key, failed in _retries(counts, retry):
            scope, _ = counts[key]
            name = scope.get("champion") or f"map-{scope['map']}"
            wanted[name.lower()] = failed
    elif retry:
        wanted = {r["target"].lower(): r for r in retry}
    targets = []
    for target in payload["targets"]:
        name = _target_name(target)
        if wanted is not None and name not in wanted:
            continue
        entry = _fields(target, _TARGET)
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
        (_build(row["versions"]), row.get("locale") or "通用")
        for row in rows
        if row.get("versions")
    }
    if len(editions) == 1:
        options["version"], options["locale"] = editions.pop()
    elif editions:
        options["version"] = f"{len(editions)} 种版本或语言"
    else:
        if payload.get("builds"):
            options["version"] = _build(payload["builds"])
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


def _lobby_title(item):
    # 同一英雄的三种大厅声音共用编号和文件名，只有来源目录能区分。
    if item["source"].endswith(".ogg"):
        folder = item["source"].rpartition("/")[0].rpartition("/")[2]
        return _LOBBY_TITLES.get(folder)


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
        targets = _targets(payload)
        if available:
            if payload["kind"] == "batch":
                picked, omitted = _batch(payload, rows)
            else:
                picked = payload["items"]
        count = sum(len(ids) for _, sources in picked for ids in sources.values())
    else:
        items, omitted = _selection(payload, rows, replay=available)
        count = sum("library" in i["scope"] for i in items) if available else 0
    options = _options(payload, rows, items)
    names = _objects(targets, items)
    parts = ["、".join(list(names.values())[:3]) + ("等" if len(names) > 3 else "")]
    if len(items) == 1:
        parts.append(_lobby_title(items[0]) or f"ID {items[0]['id']}")
    parts += [options.get("version"), options.get("locale")]
    summary = {
        "task_id": task["id"],
        "kind": "batch" if batch else "selection",
        "action": payload["action"],
        "label": payload["label"],
        "format": options.get("format"),
        "sources": " · ".join(filter(None, parts)),
        "at": task["at"],
        "status": task["status"],
        "elapsed": task.get("elapsed", 0),
        "retry_of": task.get("retry_of"),
        "retry_failed": bool(payload.get("retry")),
        "repeatable": available and count > 0,
        "count": count or len(items),
        "object_count": len(names),
        "omitted": omitted,
        **{key: bool(options.get(key)) for key in _FLAGS},
    }
    record = {
        "options": options,
        "targets": targets,
        "items": items,
        "picked": picked,
        "totals": _totals(result),
        "overall": _fields(
            task.get("overall", {}),
            ("total", "completed", "unit", "object_id", "object_name", "mode"),
        ),
    }
    return summary, record


def remember(payload, result, *, task=None):
    """同一任务只写一次。批量原件定位按容器压缩保存，不在任务列表中展开。"""
    if task is None:
        task = {
            "id": uuid4().hex,
            "at": datetime.now().astimezone().isoformat(timespec="seconds"),
        }
    try:
        summary, record = _record(
            payload, dict(task, status=result["status"], result=result), finished=True
        )
    finally:
        for row in result.get("targets", ()):
            row.pop("_picked", None)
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
    if "task_id" not in summary:
        # 旧版只会写入可重新执行的导出，类型和范围需从原选择中取得。
        summary.update(
            task_id=f"legacy-{seq}",
            action="export",
            repeatable=True,
            retry_of=None,
            retry_failed=False,
            elapsed=None,
        )
    return dict(summary, id=seq)


def recent():
    with profile.database() as db:
        return [
            _read(seq, summary)
            for seq, summary in db.execute(
                "SELECT seq,summary FROM exports ORDER BY seq DESC LIMIT ?", (_LIMIT,)
            )
        ]


def _load(record_id):
    if type(record_id) is not int or record_id < 1:
        raise ValueError("任务记录编号无效")
    with profile.database() as db:
        row = db.execute(
            "SELECT summary,selection FROM exports WHERE seq=?", (record_id,)
        ).fetchone()
    if not row:
        raise ValueError("这条任务记录已不存在，请刷新列表")
    summary = _read(record_id, row[0])
    record = json.loads(zlib.decompress(row[1]))
    if "options" not in record:
        batch = "targets" in record
        record = {
            "options": _fields(record, _OPTIONS),
            "targets": record.get("targets", []),
            "items": [] if batch else record["items"],
            "picked": record["items"] if batch else [],
            "totals": {},
            "overall": {},
        }
        summary.update(
            kind="batch" if batch else "selection",
            object_count=len(_objects(record["targets"], record["items"])),
        )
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
        if title := _lobby_title(item):
            item["title"] = title
    return {
        **summary,
        **_fields(record, ("options", "targets", "totals", "overall")),
        "items": items,
    }


def detail(record_id):
    return _detail(*_load(record_id))


def task_detail(payload, task):
    if task.get("record_id"):
        return detail(task["record_id"])
    summary, record = _record(payload, task, finished=False)
    return _detail(dict(summary, id=None), record)


def restore(record_id, output=None):
    """仅从本机记录恢复。始终使用当前默认位置或这次明确选中的另存目录。"""
    summary, record = _load(record_id)
    if not summary["repeatable"]:
        raise ValueError("这条任务记录不能重新导出")
    request = _fields(record["options"], _OPTIONS)
    if request.get("save_as"):
        if not isinstance(output, str) or not Path(output).is_absolute():
            raise ValueError("请重新选择另存目录")
    else:
        default = paths.layout()["output"]
        if output is not None and Path(output) != Path(default):
            raise ValueError("默认导出目录已变化，请刷新后再确认")
        output = default
    if record["picked"]:
        request["items"] = SavedSelection(record["picked"])
        request["targets"] = record["targets"]
    else:
        request["items"] = [i for i in record["items"] if i["scope"].get("library")]
    if not request["items"]:
        raise ValueError("这条任务记录没有可重跑的原件")
    return dict(request, kind="selection", action="export", output=output)


def clear():
    with profile.database() as db:
        db.execute("DELETE FROM exports")
    return {"ok": True}
