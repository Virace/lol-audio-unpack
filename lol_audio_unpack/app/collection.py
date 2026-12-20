"""管理本地媒体库。每个目标目录记录一次选择，完整清单最后发布。"""

from contextlib import nullcontext
from functools import partial
from pathlib import Path

from ..lookup.query import select
from ..lookup.resources import ChoiceRequired, Clip, record_issue, recovery_error
from ..lookup.search import search
from ..messages import error, localized
from . import automatic, file_jobs
from .comparison import compare, verify_originals
from .library import (
    Objects,
    begin_version,
    encode,
    fingerprint,
    read_json,
    resolve_target,
    store,
    target_dir,
    versions,
)
from .manifest import link_events, record_of, scope_of, target_name
from .report import (
    batch_stats,
    delivery_status,
    relations_report,
    ticker,
)


def read_manifest(root, snapshot=None, name=None, *, baseline=False):
    # 早期 V4 目标目录只读，不能把旧文件混入新的共享内容池。
    root = root.absolute()
    legacy = root / (f"collection.{snapshot}.json" if snapshot else "collection.json")
    if not baseline and not snapshot and (root / "library.json").is_file():
        folder = versions(root)
        choices = [
            p
            for p in folder.glob("auto-*")
            if (p / "automatic.json").is_file() and automatic.summary(p)
        ]
        choices.extend(folder.glob("v*"))
        if len(choices) == 1 and automatic.is_automatic(choices[0]):
            root = choices[0]
        elif len(choices) > 1 and any(automatic.is_automatic(p) for p in choices):
            raise error(
                "library_version_required",
                path=str(folder),
                available=[p.name for p in choices],
            )
    if not baseline and not snapshot and automatic.is_automatic(root):
        data = automatic.manifest(root, name)
        expected = 3
        objects = Objects(root.parents[1] / "objects")
    elif legacy.is_file() and root.parent.parent.name != "versions":
        data = read_json(legacy)
        expected = 2 if "skins" in data["scope"] else 1
        objects = Objects(root, flat=True)
    else:
        folder, info = resolve_target(root, snapshot, name)
        data = read_json(folder / "collection.json")
        plan = read_json(folder / "selection.json")
        if (
            data["versions"] != info["versions"]
            or data["versions"] != plan["versions"]
            or data["scope"] != plan["scope"]
            or target_name(data["scope"]).casefold() != folder.name.casefold()
        ):
            raise error("manifest_version_mismatch", path=str(folder))
        expected = 3
        objects = Objects(folder.parents[2] / "objects")
    _validate_manifest(data, expected, name)
    return data, objects


def _validate_manifest(data, expected, name):
    if data["format"] != expected or not data["items"]:
        raise error("manifest_invalid")
    if name and target_name(data["scope"]).casefold() != name.casefold():
        raise error("manifest_target_mismatch", name=name)
    keys = {(item["id"], item["source"]) for item in data["items"]}
    if len(keys) != len(data["items"]) or any(
        tuple(pair) not in keys for event in data["events"] for pair in event["targets"]
    ):
        raise error("manifest_reference_invalid")
    if "skins" in data["scope"]:
        members = {(i["id"], i["source"]): set(i["skins"]) for i in data["items"]}
        scope = set(data["scope"]["skins"])
        if any(not skins or not skins <= scope for skins in members.values()) or any(
            not event["skins"]
            or not set(event["skins"]) <= scope
            or any(
                not set(event["skins"]) <= members[tuple(pair)]
                for pair in event["targets"]
            )
            for event in data["events"]
        ):
            raise error("manifest_skin_mismatch")


def offline(options, result):
    """仅需位置时使用，导出和路径预览用 query_offline 同时取得声明。"""
    return query_offline(options, result)[0]


def query_offline(options, result):
    """位置与命名所用的事件来自同一次读取，避免跨越增量库的两次修订。"""
    name = options.champion if options.map is None else f"map-{options.map}"
    manifest, objects = read_manifest(options.client, options.snapshot, name)
    locations = _offline_locations(options, result, manifest, objects)
    return locations, manifest["events"]


def _offline_locations(options, result, manifest, objects):
    scope = manifest["scope"]
    result.update(scope=scope, versions=manifest["versions"], locale=scope["locale"])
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
        return {}
    targets = _offline_targets(options.event, events, result) if options.event else None
    locations = {}
    for item in items:
        if targets is not None and (item["id"], item["source"]) not in targets:
            continue
        location = dict(item)
        if "recovery_issue" not in item:
            path = objects.path(item["sha256"], lobby=bool(item.get("lobby")))
            location["file"] = str(path)
            if not path.is_file() or path.stat().st_size != item["bytes"]:
                record_issue(result, error("offline_file_size_invalid", path=str(path)))
        locations.setdefault(item["id"], []).append(
            Clip(location, partial(objects.read, item))
        )
    if not locations:
        raise error("offline_media_missing")
    return locations


def _offline_targets(name, events, result):
    matches = [event for event in events if event["name"] == name]
    if not matches:
        raise ChoiceRequired("skin", "offline_event_missing", event=name)
    if len(matches) != 1:
        raise ChoiceRequired("skin", "offline_event_ambiguous", event=name)
    event = result["relation"] = localized(matches[0])
    if event.get("play_status", event["status"]) != "complete" or event.get(
        "unresolved_events"
    ):
        raise error("offline_relation_unknown", status=event["status"])
    if event.get("missing_media"):
        result["missing_media"] = [event]
        result["status"] = "partial"
    return {tuple(pair) for pair in event["targets"]}


def selection(scope):
    """全皮肤是动态选择，两个版本实际列出的成员分别留在各自清单内。"""
    if scope.get("all_skins"):
        return {k: v for k, v in scope.items() if k != "skins"}
    return scope


def _check_selection(saved, requested):
    if saved == requested:
        return
    # 只展示已知字段，避免将旧清单里的其他内容直接抄进错误信息。
    keys = requested.keys() | {"all_skins", "lobby", "skins"}
    missing = object()
    fields = sorted(
        k for k in keys if saved.get(k, missing) != requested.get(k, missing)
    )
    raise error("comparison_scope_mismatch", fields=fields or ["scope"])


def selected(options, locations):
    if options.select_ids:
        return [(n, select(locations, n, options.source)) for n in options.select_ids]
    if any(not clips for clips in locations.values()):
        raise error("selection_media_missing")
    return [(n, clip) for n, clips in locations.items() for clip in clips]


def _schedule(group, hash_job, write, objects, check):
    """在请求线程读 WAD 并确定分目录。只有原件写入和指定的摘要作业可并行。"""
    pending = []
    for number, clip in group:
        data = clip.read()
        pending.append((record_of(number, clip), data, hash_job(fingerprint, data)))

    tasks = []
    schedule = file_jobs.object_jobs(write)
    for record, data, digest in pending:
        record["sha256"] = digest()
        finish = None
        if objects is not None:
            path = objects.path(record["sha256"], lobby=bool(record.get("lobby")))
            finish = schedule(record["sha256"], store, path, data, check)
        tasks.append((record, len(data), finish))
    return tasks


def _register(available, jobs, objects, check, entries, stats, update):
    count = len(available)
    with (
        file_jobs.executor(count, jobs) as hash_job,
        file_jobs.executor(count if objects is not None else 0) as write,
    ):
        for group in file_jobs.blocks(
            available, lambda pair: pair[1].location["bytes"]
        ):
            # 同组可能已有其他原件写完，汇总实际结果后再按输入顺序报告首个错误。
            failure = None
            for record, size, finish in _schedule(
                group, hash_job, write, objects, check
            ):
                if finish is not None:
                    try:
                        created = finish()
                    except (OSError, RuntimeError, ValueError) as exc:
                        failure = failure or exc
                        continue
                    stats["written" if created else "reused"] += 1
                    if created:
                        stats["written_bytes"] += size
                entries.append(record)
                stats["completed"] += 1
                stats["bytes"] += size
            if failure:
                raise failure
            if update:
                update()


def _begin_collection(options, client, result, version, scope, keys):
    """发布本次选择凭据，完整清单在原件都已处理后才可见。"""
    plan = {
        "scope": scope,
        "versions": result["versions"],
        "inputs": fingerprint(encode({str(p): s for p, s in client.stamps.items()})),
        "members": fingerprint(encode(sorted(keys))),
    }
    client.check()
    if version is not None:
        name = result["target"]
        if version.builds != result["versions"]:
            raise error("collection_version_changed")
    else:
        name = target_name(scope)
        version = begin_version(
            options.collect,
            result["versions"],
            {
                "targets": {name: selection(scope)},
                "locale": scope["locale"],
                "ownership": options.ownership,
            },
            options.snapshot,
            client.check,
        )
        result["version_dir"] = version.folder
    folder = target_dir(version.folder, name, create=True)
    store(folder / "selection.json", encode(plan), client.check)
    return folder, version.objects


def batch(options, client, locations, relations, result, on_progress, version):
    pairs = selected(options, locations)
    pairs.sort(key=lambda pair: (pair[1].location["source"], pair[1].offset))
    keys = {(n, c.location["source"]) for n, c in pairs}
    if len(keys) != len(pairs):
        raise error("collection_duplicate_id")
    entries = []
    available = []
    for number, clip in pairs:
        if "recovery_issue" in clip.location:
            if options.select_ids:
                raise recovery_error(clip.location["recovery_issue"])
            entries.append(record_of(number, clip))
        else:
            available.append((number, clip))
    if not available:
        raise error("collection_no_media")
    scope = scope_of(options, result)
    if options.collect:
        folder, objects = _begin_collection(
            options, client, result, version, scope, keys
        )
        checks = nullcontext()
    else:
        previous, objects = read_manifest(
            options.compare, options.snapshot, target_name(scope), baseline=True
        )
        _check_selection(selection(previous["scope"]), selection(scope))
        checks = verify_originals(objects, previous["items"], entries)

    stats = result["batch"] = batch_stats(len(pairs), unavailable=len(entries))
    update = ticker(result, on_progress)
    with checks as errors:
        _register(
            available,
            options.jobs,
            objects if options.collect else None,
            client.check,
            entries,
            stats,
            update,
        )
        events = link_events(relations, pairs)
    snapshot = {
        "format": 3,
        "scope": scope,
        "versions": result["versions"],
        "items": entries,
        "events": events,
    }
    if prime := result.get("champion", {}).get("prime_alias"):
        snapshot["prime_alias"] = prime
    if "ownership" in result:
        snapshot["ownership"] = {
            **result["ownership"],
            "containers": [
                dict(row, wad=Path(row["wad"]).name)
                for row in result["ownership"]["containers"]
            ],
        }
    client.check()
    relations_report(events, result)
    if options.collect:
        store(folder / "collection.json", encode(snapshot), client.check)
        result["collection"] = folder
        result["status"] = delivery_status(result, stats)
    else:
        compare(errors, previous, snapshot, result)
        client.check()
