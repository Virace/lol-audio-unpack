"""把工作台勾选的媒体位置按来源和查询范围交给应用层。"""

from dataclasses import replace
from pathlib import Path

from ..app.library import directory
from ..app.paths import layout, local_path
from ..app.report import compact, failure, totals
from ..app.run import prepare
from ..messages import error
from .browse import checked_request
from .delivery import (
    ExportLocation,
    export_options,
    export_selection,
    merge_products,
    multiple_heroes,
    output_plan,
    preview_paths,
)
from .positions import (
    RestoredSelection,
    SavedSelection,
    failed_files,
    group_positions,
    media_position,
    retry_groups,
)


def _label(scope):
    if scope.get("map") is not None:
        name = f"map-{scope['map']}"
    else:
        name = scope.get("champion") or scope.get("library")
        if not name:
            raise error("target_required")
    if scope.get("skin_ids"):
        name += "-" + "-".join(map(str, scope["skin_ids"]))
    if scope.get("locale"):
        name += "-" + scope["locale"]
    return name


def preview(payload):
    """用交付时的命名规则预览一条音频，不读原件，不写磁盘。"""
    item = payload["item"]
    number, source = media_position(item, exporting=True)
    evidence = {}
    request = checked_request(item["scope"], item["stamp"], evidence)
    args = prepare(
        replace(
            request,
            export=Path(layout()["output"]),
            select_ids=[number],
            prefix_lobby=payload.get("prefix_lobby") is True,
            **export_options(payload),
            layout_skin_ids=item["scope"].get("skin_ids", ()),
            preferred_events={(number, source): item.get("preferred")},
        )
    )
    return preview_paths(
        args, keys={(number, source)}, evidence=evidence, merge=merge_products(payload)
    )


def _export(group, options, retry, notify, products, primes, decoders):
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
        decoders=decoders,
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


def execute(
    payload: dict,
    on_progress=None,
    *,
    merge_history=None,
    layout_names=None,
    capture=None,
    retry=False,
    decoders=None,
):
    """每个范围独立复核，取消时保留已经交付的文件和未启动数量。"""
    if payload["action"] != "export":
        raise error("selection_export_only")
    root = directory(local_path(payload["output"]))
    items = payload["items"]
    groups = group_positions(items)
    multiple = items.multiple_ids if isinstance(items, RestoredSelection) else {}
    saved_names = items.layout_names if isinstance(items, RestoredSelection) else {}
    products = output_plan(payload, merge_history, retry=retry)
    prefix_lobby, primes = _hero_names(payload, groups, products.merge)
    if payload.get("filename") and len(groups) != 1:
        raise error("export_single_position_required")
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
    for key, failure_scope in retries:
        group = groups[key]
        ids = (failure_scope or {}).get("multiple_ids", multiple.get(key))
        options["layout_multiple_ids"] = frozenset(ids) if ids is not None else None
        options["layout_names"] = (layout_names or {}).get(key, saved_names.get(key))
        name = _label(group.scope)
        row = {"target": name, "group": key}
        rows.append(row)
        try:
            notify({"phase": "start", "total": planned})
            row.update(
                _export(
                    group, options, failure_scope, notify, products, primes, decoders
                )
            )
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
        if row.get("stopped"):
            break

    status, summary = _summarize(payload, groups, rows, planned, cancelled)
    return {
        **location.location(root),
        "status": status,
        "action": payload["action"],
        "output": root,
        "targets": rows,
        "totals": summary,
        **(
            {"stopped": rows[-1]["stopped"]} if rows and rows[-1].get("stopped") else {}
        ),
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
