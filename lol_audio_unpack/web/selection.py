"""把工作台勾选的媒体位置按来源和查询范围交给应用层。"""

from dataclasses import replace
from pathlib import Path

from ..app.library import directory, encode, fingerprint
from ..app.report import compact, failure, totals
from .batch import export_selection
from .browse import checked_request


def _groups(items):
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
        selected[number, source] = item.get("preferred")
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
    from ..lookup.query import query, select
    from ..lookup.resources import Client

    item = payload["item"]
    number, source = item["id"], item["source"]
    request = checked_request(item["scope"], item["stamp"])
    args = prepare(
        replace(
            request,
            export=Path(layout()["output"]),
            format=payload["format"],
            organized=payload["organized"],
            descriptive=True,
            group_type=payload.get("group_type", False),
            group_event=payload.get("group_event", False),
            preferred_events={(number, source): item.get("preferred")},
        )
    )
    with ExitStack() as stack:
        client = Client(stack)
        result = {}
        if args.offline:
            locations, relations = offline(args, result), None
        else:
            locations, relations = query(args, client, result)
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


def _export(payload, request, root, selected, retry, notify):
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
        descriptive=True,
        organized=bool(payload.get("organized")),
        preferred_events=selected,
        group_type=payload.get("group_type", False),
        group_event=payload.get("group_event", False),
        sample_format=payload.get("sample_format", "pcm16"),
        filename=payload.get("filename") or None,
    )
    return export_selection(options, pairs, notify, retry_files=files)


def execute(payload: dict, on_progress=None):
    """每个范围独立复核，取消时保留已经交付的文件和未启动数量。"""
    action = payload["action"]
    if action != "export":
        raise ValueError("勾选的音频只支持导出")
    root = Path(payload["output"])
    if not root.is_absolute() or ".." in root.parts or root.drive.startswith("\\\\"):
        raise ValueError("请指定完整的输出目录")
    directory(root)
    groups = _groups(payload["items"])
    if payload.get("filename") and len(groups) != 1:
        raise ValueError("自定义文件名只能用于一个媒体位置")
    if len(groups) > 1:
        payload = {**payload, "organized": True}
    retries = _retries(groups, payload.get("retry"))
    rows = []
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
            request = checked_request(scope, stamp)
            row.update(_export(payload, request, root, selected, retry, notify))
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
    statuses = set(summary["statuses"])
    status = "ok" if statuses == {"ok"} else "partial"
    if cancelled:
        status = "cancelled"
    elif statuses == {"failed"}:
        status = "failed"
    # 从单条或同目录导出直接定位到文件所在目录，避免用户再逐层寻找。
    folders = {Path(f["file"]).parent for row in rows for f in row.get("files", ())}
    return {
        "folder": root / next(iter(folders)) if len(folders) == 1 else root,
        "status": status,
        "action": action,
        "output": root,
        "targets": rows,
        "totals": summary,
    }
