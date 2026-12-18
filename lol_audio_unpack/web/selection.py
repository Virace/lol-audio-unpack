"""把工作台勾选的媒体位置按来源和查询范围交给应用层。"""

from contextlib import ExitStack
from dataclasses import replace
from pathlib import Path

from ..app.collection import query_offline
from ..app.layout import destinations
from ..app.library import directory
from ..app.paths import layout
from ..app.report import compact, failure, totals
from ..app.run import prepare
from ..lookup.query import select
from ..lookup.resources import Client
from .browse import checked_request, selected_media
from .delivery import (
    ExportLocation,
    export_options,
    export_selection,
    layout_options,
    local_path,
    multiple_heroes,
    output_plan,
)
from .positions import SavedSelection, failed_files, group_positions, retry_groups


def _label(scope):
    name = scope.get("champion") or ("lobby" if scope.get("lobby") else "bank")
    if scope.get("map") is not None:
        name = f"map-{scope['map']}"
    if scope.get("skin_ids"):
        name += "-" + "-".join(map(str, scope["skin_ids"]))
    if scope.get("locale"):
        name += "-" + scope["locale"]
    return name


def preview(payload):
    """用交付时的命名规则预览一条音频，不读原件，不写磁盘。"""
    item = payload["item"]
    number, source = item["id"], item["source"]
    evidence = {}
    request = checked_request(item["scope"], item["stamp"], evidence)
    args = prepare(
        replace(
            request,
            export=Path(layout()["output"]),
            format=payload["format"],
            select_ids=[number],
            **layout_options(payload),
            layout_skin_ids=item["scope"].get("skin_ids", ()),
            preferred_events={(number, source): item.get("preferred")},
        )
    )
    with ExitStack() as stack:
        client = Client(stack)
        result = {}
        if args.offline:
            locations, relations = query_offline(args, result)
        else:
            locations, relations = selected_media(
                args, client, result, [(number, source)], evidence
            )
        pairs = [(number, select(locations, number, source))]
        paths = destinations(args, locations, pairs, relations, None, result)
        client.check()
        return [
            {
                "folder": str(p.parent) if p.parent.parts else "",
                "stem": p.stem,
                "suffix": p.suffix,
            }
            for p in paths
        ]


def _export(group, options, retry, notify, products, primes):
    scope, stamp, selected = group
    evidence = {}
    request = checked_request(scope, stamp, evidence)
    return export_selection(
        replace(
            request,
            **options,
            layout_skin_ids=scope.get("skin_ids", ()),
            preferred_events=selected,
        ),
        set(selected),
        notify,
        retry_files=failed_files(retry),
        products=products,
        evidence=evidence,
        prime_hero=primes.get(request.champion),
    )


def _hero_names(payload, groups, merge):
    if not isinstance(payload["items"], SavedSelection):
        heroes = {
            group.scope["champion"]
            for group in groups.values()
            if group.scope.get("champion")
        }
        return len(heroes) > 1, {}
    # 批量历史重跑时仍使用当时的普通英雄名收纳经典款式。
    targets = payload["targets"]
    primes = {}
    if merge:
        primes = {
            entry["id"]: {"name": entry["name"]}
            for entry in targets
            if entry.get("object")
            and entry["object"] != entry["id"]
            and entry.get("name")
        }
    return multiple_heroes(targets), primes


def execute(payload: dict, on_progress=None, *, merge_history=None, capture=None):
    """每个范围独立复核，取消时保留已经交付的文件和未启动数量。"""
    if payload["action"] != "export":
        raise ValueError("勾选的音频只支持导出")
    root = directory(local_path(payload["output"]))
    items = payload["items"]
    groups = group_positions(items)
    products = output_plan(payload, merge_history)
    prefix_lobby, primes = _hero_names(payload, groups, products.merge)
    if payload.get("filename") and len(groups) != 1:
        raise ValueError("自定义文件名只能用于一个媒体位置")
    options = {
        **export_options(payload),
        "export": root,
        "filename": payload.get("filename") or None,
        "prefix_lobby": prefix_lobby,
    }
    retries = retry_groups(groups, payload.get("retry"))
    rows = []
    location = ExportLocation()
    planned = len(retries)

    def notify(event):
        if on_progress and event["phase"] != "finished":
            on_progress(
                {**event, "target": name, "index": len(rows), "planned": planned}
            )

    cancelled = False
    for key, retry in retries:
        group = groups[key]
        name = _label(group.scope)
        row = {"target": name, "group": key}
        rows.append(row)
        try:
            notify({"phase": "start", "total": planned})
            row.update(_export(group, options, retry, notify, products, primes))
            location.collect(row)
            if capture:
                capture(row)
            compact(row)
            if row["status"] == "cancelled":
                cancelled = True
                break
            notify({"phase": "done", "total": planned})
        except KeyboardInterrupt:
            row.setdefault("status", "cancelled")
            cancelled = True
            break
        except Exception as exc:  # noqa: BLE001  单个来源变化不能丢弃其他目标的结果。
            failure(row, exc)

    status, summary = _summarize(payload, groups, rows, planned, cancelled)
    return {
        **location.location(root),
        "status": status,
        "action": payload["action"],
        "output": root,
        "targets": rows,
        "totals": summary,
    }


def _summarize(payload, groups, rows, planned, cancelled):
    items = payload["items"]
    summary = totals(rows, planned, 0)
    if not payload.get("retry") and not isinstance(items, SavedSelection):
        repeated = len(items) - sum(len(group.selected) for group in groups.values())
        if repeated:
            summary["duplicate_positions"] = repeated
    statuses = set(summary["statuses"])
    status = "ok" if statuses == {"ok"} else "partial"
    if cancelled:
        status = "cancelled"
    elif statuses == {"failed"}:
        status = "failed"
    return status, summary
