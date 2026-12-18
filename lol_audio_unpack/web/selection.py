"""把工作台勾选的媒体位置按来源和查询范围交给应用层。"""

from dataclasses import replace
from pathlib import Path

from ..app.library import directory, encode, fingerprint
from ..app.report import compact, failure, totals
from .batch import export_selection, layout_options, multiple_heroes, output_plan
from .browse import checked_request, selected_media
from .exports_history import SavedSelection


def _groups(items):
    if isinstance(items, SavedSelection):
        return items.groups()
    groups = {}
    for item in items:
        scope, stamp = item["scope"], item["stamp"]
        number, source = item["id"], item["source"]
        if type(number) is not int or not 0 <= number <= 0xFFFFFFFF:
            raise ValueError("媒体 ID 无效")
        if not isinstance(source, str) or not source or not stamp:
            raise ValueError("每条音频需要明确的来源和查询凭据")
        group = fingerprint(encode([scope, stamp]))
        _, _, selected = groups.setdefault(group, (scope, stamp, {}))
        selected.setdefault((number, source), item.get("preferred"))
    if not groups:
        raise ValueError("请先勾选要保存的音频")
    return groups


def _label(scope):
    name = scope.get("champion") or ("lobby" if scope.get("lobby") else "bank")
    if scope.get("map") is not None:
        name = f"map-{scope['map']}"
    if scope.get("skin_ids"):
        name += "-" + "-".join(map(str, scope["skin_ids"]))
    if scope.get("locale"):
        name += "-" + scope["locale"]
    return name


def _retries(groups, retry):
    if retry is None:
        return [(key, None) for key in groups]
    if not retry:
        raise ValueError("没有待重试的目标")
    if any(row["group"] not in groups for row in retry):
        raise ValueError("待重试的来源与原选择不符")
    return [(row["group"], row) for row in retry]


def preview(payload):
    """用交付时的命名规则预览一条音频，不读原件，不写磁盘。"""
    from contextlib import ExitStack

    from ..app.collection import offline
    from ..app.layout import destinations
    from ..app.paths import layout
    from ..app.run import prepare
    from ..lookup.query import select
    from ..lookup.resources import Client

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
            locations, relations = offline(args, result), None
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


def _export(payload, request, root, selected, retry, notify, products, evidence, prime):
    pairs = set(selected)
    files = None
    if retry and "export_errors" in retry:
        files = {
            (item["id"], item["source"], item["file"])
            for item in retry["export_errors"]
        }
        subset = {(number, source) for number, source, _ in files}
        if not subset <= pairs:
            raise ValueError("待重试的媒体位置与原选择不符")
        pairs = subset
    options = replace(
        request,
        export=root,
        format=payload["format"],
        hardlink=bool(payload.get("hardlink")),
        **layout_options(payload),
        preferred_events=selected,
        sample_format=payload.get("sample_format", "pcm16"),
        filename=payload.get("filename") or None,
    )
    return export_selection(
        options,
        pairs,
        notify,
        retry_files=files,
        products=products,
        evidence=evidence,
        prime_hero=prime,
    )


def execute(payload: dict, on_progress=None, *, merge_history=None, capture=None):
    """每个范围独立复核，取消时保留已经交付的文件和未启动数量。"""
    action = payload["action"]
    if action != "export":
        raise ValueError("勾选的音频只支持导出")
    root = Path(payload["output"])
    if not root.is_absolute() or ".." in root.parts or root.drive.startswith("\\\\"):
        raise ValueError("请指定完整的输出目录")
    directory(root)
    items = payload["items"]
    groups = _groups(items)
    products = output_plan(payload, merge_history)
    prefix_lobby = (
        multiple_heroes(payload["targets"])
        if isinstance(items, SavedSelection)
        else len({s["champion"] for s, _, _ in groups.values() if s.get("champion")})
        > 1
    )
    # 批量历史重跑时仍使用当时的普通英雄名收纳经典款式。
    primes = {}
    if isinstance(items, SavedSelection) and products.merge:
        primes = {
            entry["id"]: {"name": entry["name"]}
            for entry in payload["targets"]
            if entry.get("object")
            and entry["object"] != entry["id"]
            and entry.get("name")
        }
    if payload.get("filename") and len(groups) != 1:
        raise ValueError("自定义文件名只能用于一个媒体位置")
    retries = _retries(groups, payload.get("retry"))
    rows = []
    folders = set()
    planned = len(retries)

    def notify(event):
        if on_progress and event["phase"] != "finished":
            on_progress(
                {**event, "target": name, "index": len(rows), "planned": planned}
            )

    cancelled = False
    for key, retry in retries:
        scope, stamp, selected = groups[key]
        name = _label(scope)
        row = {"target": name, "group": key}
        rows.append(row)
        try:
            notify({"phase": "start", "total": planned})
            evidence = {}
            request = checked_request(scope, stamp, evidence)
            request.layout_skin_ids = scope.get("skin_ids", ())
            request.prefix_lobby = prefix_lobby
            row.update(
                _export(
                    payload,
                    request,
                    root,
                    selected,
                    retry,
                    notify,
                    products,
                    evidence,
                    primes.get(request.champion),
                )
            )
            if len(folders) < 2:
                folders.update(Path(f["file"]).parent for f in row.get("files", ()))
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

    summary = totals(rows, planned, 0)
    if not payload.get("retry") and not isinstance(items, SavedSelection):
        repeated = len(items) - sum(len(chosen) for _, _, chosen in groups.values())
        if repeated:
            summary["duplicate_positions"] = repeated
    statuses = set(summary["statuses"])
    status = "ok" if statuses == {"ok"} else "partial"
    if cancelled:
        status = "cancelled"
    elif statuses == {"failed"}:
        status = "failed"
    # 从单条或同目录导出直接定位到文件所在目录，避免用户再逐层寻找。
    return {
        "folder": root / next(iter(folders)) if len(folders) == 1 else root,
        "status": status,
        "action": action,
        "output": root,
        "targets": rows,
        "totals": summary,
    }
