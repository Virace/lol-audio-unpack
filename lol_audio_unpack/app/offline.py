"""按已保存的原始位置和归属筛选离线内容，不改变库中用于浏览的关联。"""

from functools import partial
from stat import S_ISREG

from ..failures import stop_reason
from ..lookup.lobby import PARTS
from ..lookup.resources import (
    ChoiceRequired,
    Clip,
    record_issue,
    recovery_error,
    selection_issue,
)
from ..lookup.search import search
from ..messages import error, error_fields, localized


def _members(rows, skins, fallback):
    """单皮肤旧快照的归属在范围里，多皮肤或自动库的归属逐项保存。"""
    for row in rows:
        if row.get("lobby"):
            continue
        original = row.get("skins", (fallback,))
        members = skins.intersection(original)
        if members:
            yield (
                row
                if "skins" in row and len(members) == len(original)
                else dict(row, skins=sorted(members))
            )


def _partial(result, failures, usable):
    if not failures:
        return
    result.setdefault("issues", []).extend(error_fields(exc) for exc in failures)
    if not usable:
        raise failures[0]
    result["status"] = "partial"


def _selection(options, manifest, result):
    """明确选皮肤时从局内位置取交集，选人声音只按实际保存的类别合并。"""
    scope = manifest["scope"]
    requested = set(options.skin_ids)
    if scope["map"] is not None:
        if requested or options.explicit_lobby:
            raise error("offline_champion_required")
        return manifest["items"], manifest["events"]

    items = manifest["items"]
    if options.events is not None or options.event is not None or options.select_ids:
        # 固定快照也保存未关联到原件的事件声明，不能按已保存的原件裁掉这些声明。
        available = set(scope.get("skins", [scope["skin"]])) - {None}
    else:
        # 按 ID 入库时，选择范围中有的皮肤可能根本没有位置入库。
        available = {
            skin
            for item in items
            if not item.get("lobby")
            for skin in item.get("skins", (scope["skin"],))
            if skin is not None
        }
    failures = []
    if missing := requested - available:
        failures.append(
            error(
                "offline_skin_unavailable",
                requested=sorted(missing),
                available=sorted(available),
            )
        )
    skins = requested & available if requested else available
    if options.category == "Lobby":
        skins = set()
    selected = list(_members(items, skins, scope["skin"]))
    events = list(_members(manifest["events"], skins, scope["skin"]))
    lobby = set()
    if options.explicit_lobby or (
        not requested and options.events is None and options.event is None
    ):
        for item in items:
            if kind := item.get("lobby"):
                lobby.add(kind)
                # 自动库把大厅音频挂在每款已收藏皮肤下，只供工作台浏览。
                selected.append({k: v for k, v in item.items() if k != "skins"})
        missing = [kind for kind, _, _ in PARTS if kind not in lobby]
        # 精确点选只要求选中位置可用，缺失的编号与来源由 select 单独报告。
        if (
            options.explicit_lobby
            and missing
            and (not options.select_ids or not selected)
        ):
            failures.append(error("offline_lobby_unavailable", missing=missing))

    result["selected_scope"] = {
        "champion": scope["champion"],
        "skins": sorted(skins),
        "lobby": sorted(lobby),
    }
    _partial(result, failures, events if options.events is not None else selected)
    return selected, events


def _legacy(options, manifest):
    scope = manifest["scope"]
    events = manifest["events"]
    items = manifest["items"]
    if options.skin is not None:
        requested = set(options.skin_ids)
        available = scope.get("skins", [scope["skin"]])
        if not requested.issubset(available):
            raise error(
                "offline_skin_unavailable",
                requested=sorted(requested.difference(available)),
                available=[skin for skin in available if skin is not None],
            )
        if "skins" in scope:
            items = [i for i in items if not requested.isdisjoint(i["skins"])]
            events = [e for e in events if not requested.isdisjoint(e["skins"])]
    return items, events


def _event_targets(options, events, result):
    """合并同名事件中已核实的引用，保留各皮肤的声明与缺项。"""
    name = options.event
    matches = [localized(e) for e in events if e["name"] == name]
    if not matches:
        raise ChoiceRequired("skin", "offline_event_missing", event=name)
    if len(matches) == 1:
        result["relation"] = matches[0]
    elif not options.unified:
        raise ChoiceRequired("skin", "offline_event_ambiguous", event=name)
    else:
        result["event_matches"] = matches
    targets = {}
    failures = []
    for event in matches:
        if event.get("play_status", event["status"]) != "complete" or event.get(
            "unresolved_events"
        ):
            failures.append(error("offline_relation_unknown", status=event["status"]))
            continue
        if event.get("missing_media"):
            result.setdefault("missing_media", []).append(event)
            result["status"] = "partial"
        elif (
            options.unified
            and not options.select_ids
            and not event["targets"]
            and not event.get("control_only")
        ):
            # 固定快照可以保留同名声明而只存其中一条音频，不能借别款的目标充数。
            selection_issue(
                result,
                error("offline_media_missing"),
                skins=event.get("skins", []),
                category=event["category"],
                event=name,
            )
        for pair in event["targets"]:
            # 同一原件可挂在多款皮肤下，这个事件只证明声明中列出的归属。
            targets.setdefault(tuple(pair), set()).update(event.get("skins", ()))
    if failures and not options.unified:
        raise failures[0]
    _partial(result, failures, targets)
    return targets


def _unavailable(exc):
    raise exc


def _check_original(objects, location):
    if "recovery_issue" in location:
        raise recovery_error(location["recovery_issue"])
    path = objects.path(location["sha256"], lobby=bool(location.get("lobby")))
    location["file"] = str(path)
    try:
        info = path.stat()
    except FileNotFoundError:
        info = None
    if not info or not S_ISREG(info.st_mode) or info.st_size != location["bytes"]:
        raise error("offline_file_size_invalid", path=str(path))


def _check_locations(options, result, objects, locations):
    """保留所有位置供消歧和命名，仅检查实际选中的原件，不读取音频正文。"""
    selected = set(options.select_ids)
    first_error = None
    usable = False
    for number, clips in locations.items():
        if selected and (
            number not in selected or (len(clips) > 1 and not options.source)
        ):
            continue
        for clip in clips:
            location = clip.location
            if options.source and options.source != location["source"]:
                continue
            try:
                _check_original(objects, location)
            except (OSError, ValueError) as exc:
                if stop_reason(exc):
                    raise
                if options.export or options.single_delivery:
                    # 失效的原件不能命中成品缓存。由实际交付按位置报告一次失败。
                    if options.export:
                        location.pop("sha256", None)
                    clip.load = partial(_unavailable, exc)
                    continue
                first_error = first_error or exc
                selection_issue(
                    result, exc, id=number, source=location["source"], stage="read"
                )
            else:
                usable = True
    if first_error and not usable:
        raise first_error


def _media(options, result, objects, items, events):
    targets = _event_targets(options, events, result) if options.event else None
    locations = {}
    for item in items:
        members = None
        if targets is not None:
            members = targets.get((item["id"], item["source"]))
            if members is None:
                continue
        location = dict(item)
        if options.unified and members:
            location["skins"] = sorted(members)
        if not options.unified and "recovery_issue" not in item:
            path = objects.path(item["sha256"], lobby=bool(item.get("lobby")))
            location["file"] = str(path)
            if not path.is_file() or path.stat().st_size != item["bytes"]:
                record_issue(result, error("offline_file_size_invalid", path=str(path)))
        locations.setdefault(item["id"], []).append(
            Clip(location, partial(objects.read, item))
        )
    if not locations:
        raise error("offline_media_missing")
    if options.unified:
        _check_locations(options, result, objects, locations)
    return locations


def stored_locations(options, result, manifest, objects):
    """从同一次库读取中取得位置、声明与导出命名所需的关系。"""
    scope = manifest["scope"]
    result.update(scope=scope, versions=manifest["versions"], locale=scope["locale"])
    if options.unified:
        items, events = _selection(options, manifest, result)
    else:
        items, events = _legacy(options, manifest)
    if "ownership" in manifest:
        paths = {item["path"] for item in items}
        result["ownership"] = {
            **manifest["ownership"],
            "containers": [
                r for r in manifest["ownership"]["containers"] if r["path"] in paths
            ],
        }
    if options.events is not None:
        result["events"] = [
            localized(e)
            for e in events
            if options.events.casefold() in e["name"].casefold()
        ]
        if options.search:
            result["events"] = search(
                result["events"],
                manifest.get("prime_alias") or scope["champion"],
                options.search,
                result,
            )
        locations = {}
    else:
        locations = _media(options, result, objects, items, events)
    return locations, events if options.unified else manifest["events"]
