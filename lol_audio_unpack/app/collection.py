"""管理本地媒体库。每个目标目录记录一次选择，完整清单最后发布。"""

from contextlib import nullcontext
from functools import partial
from pathlib import Path

from ..failures import stop_reason
from ..lookup.query import select
from ..lookup.resources import recovery_error
from ..messages import error, error_fields
from . import automatic, file_jobs
from .comparison import check_selection, compare, verify_originals
from .library import (
    Objects,
    begin_version,
    encode,
    fingerprint,
    read_json,
    resolve_target,
    store,
    target_dir,
    version_choices,
    versions,
)
from .manifest import link_events, record_of, scope_of, target_name
from .report import (
    batch_stats,
    delivery_status,
    relations_report,
    ticker,
)


def read_manifest(root, snapshot=None, name=None, *, baseline=False, unified=False):
    root = root.absolute()
    if not baseline and not snapshot and (root / "library.json").is_file():
        folder = versions(root)
        choices = [
            p
            for p in folder.glob("auto-*")
            if (p / "automatic.json").is_file() and automatic.has_media(p)
        ]
        if choices:
            choices.extend(folder.glob("v*"))
        if len(choices) == 1:
            root = choices[0]
        elif choices:
            raise error(
                "library_version_required",
                path=str(folder),
                available=version_choices(choices, unified),
            )
    if not baseline and not snapshot and automatic.is_automatic(root):
        data = automatic.manifest(root, name, unified=unified)
        objects = Objects(root.parents[1] / "objects")
    else:
        folder, info = resolve_target(root, snapshot, name, unified=unified)
        data = read_json(folder / "collection.json")
        plan = read_json(folder / "selection.json")
        if (
            data["versions"] != info["versions"]
            or data["versions"] != plan["versions"]
            or data["scope"] != plan["scope"]
            or target_name(data["scope"]).casefold() != folder.name.casefold()
        ):
            raise error("manifest_version_mismatch", path=str(folder))
        objects = Objects(folder.parents[2] / "objects")
    _validate_manifest(data, name)
    return data, objects


def _validate_manifest(data, name):
    if data["format"] != 3 or not data["items"]:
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
    from .offline import stored_locations

    name = options.champion if options.map is None else f"map-{options.map}"
    manifest, objects = read_manifest(
        options.client, options.snapshot, name, unified=options.unified
    )
    return stored_locations(options, result, manifest, objects)


def selection(scope):
    """全皮肤是动态选择，两个版本实际列出的成员分别留在各自清单内。"""
    if scope.get("all_skins"):
        return {k: v for k, v in scope.items() if k != "skins"}
    return scope


def selected(options, locations, result=None):
    """明确选择逐个定位。失败项保留完整候选，不能借同号的其他来源完成。"""
    if options.unified and result is not None:
        pairs = []
        failure = None
        for number in options.select_ids or locations:
            if not options.select_ids and locations[number]:
                pairs.extend((number, clip) for clip in locations[number])
                continue
            try:
                pairs.append((number, select(locations, number, options.source)))
            except ValueError as exc:
                failure = failure or exc
                result.setdefault("issues", []).append(
                    dict(id=number, stage="selection", **error_fields(exc))
                )
        if failure:
            if not pairs:
                raise failure
            result["status"] = "partial"
        return pairs
    if options.select_ids:
        return [(n, select(locations, n, options.source)) for n in options.select_ids]
    if any(not clips for clips in locations.values()):
        raise error("selection_media_missing")
    return [(n, clip) for n, clips in locations.items() for clip in clips]


def _schedule(group, hash_job, dispatch, objects, check, on_error=None):
    """在请求线程读 WAD 并确定分目录。只有原件写入和指定的摘要作业可并行。"""
    pending = []
    for number, clip in group:
        if dispatch.failure is not None:
            break
        record = record_of(number, clip)
        try:
            data = clip.read()
        except (OSError, EOFError, ValueError, RuntimeError) as exc:
            if on_error is None or stop_reason(exc):
                raise
            on_error(record, "read", exc)
            continue
        pending.append((record, data, hash_job(fingerprint, data)))

    tasks = []
    schedule = file_jobs.object_jobs(dispatch.submit)
    for record, data, digest in pending:
        if dispatch.failure is not None:
            break
        record["sha256"] = digest()
        finish = None
        if objects is not None:
            try:
                path = objects.path(record["sha256"], lobby=bool(record.get("lobby")))
            except (OSError, ValueError) as exc:
                if dispatch.stop(exc):
                    break
                if on_error is None:
                    raise
                on_error(record, "store", exc)
                continue
            # 同摘要的后续写入可能改由当前线程负责，领取时仍需检查整批停止信号。
            finish = schedule(record["sha256"], dispatch.run, store, path, data, check)
        tasks.append((record, len(data), finish))
    return tasks


def _finish_group(tasks, dispatch, entries, stats, on_error):
    # 同组可以有已完成的独立写入；公共故障后只收尾在途结果，未开始项单独计数。
    failure = None
    for record, size, finish in tasks:
        if finish is not None:
            try:
                created = finish()
            except file_jobs.NotStarted:
                continue
            except (OSError, RuntimeError, ValueError) as exc:
                if dispatch.stop(exc):
                    continue
                if on_error is None:
                    failure = failure or exc
                else:
                    on_error(record, "store", exc)
                continue
            stats["written" if created else "reused"] += 1
            if created:
                stats["written_bytes"] += size
        entries.append(record)
        stats["completed"] += 1
        stats["bytes"] += size
    if dispatch.failure is not None:
        raise dispatch.failure
    if failure:
        raise failure


def _register(
    available, jobs, objects, check, entries, stats, update, result=None, dispatch=None
):
    def issue(record, stage, exc):
        result.setdefault("issues", []).append(
            dict(
                id=record["id"],
                source=record["source"],
                stage=stage,
                **error_fields(exc),
            )
        )
        stats["unavailable"] += 1

    on_error = issue if result is not None else None
    count = len(available)
    with (
        file_jobs.executor(count, jobs) as hash_job,
        file_jobs.executor(count if objects is not None else 0) as write,
    ):
        dispatch = dispatch or file_jobs.Dispatch(write)
        for group in file_jobs.blocks(
            available, lambda pair: pair[1].location["bytes"]
        ):
            try:
                tasks = _schedule(group, hash_job, dispatch, objects, check, on_error)
                _finish_group(tasks, dispatch, entries, stats, on_error)
            except (Exception, KeyboardInterrupt) as exc:
                reason = dispatch.stop(exc)
                if (
                    reason
                    and stats["completed"] + stats["unavailable"] < stats["total"]
                ):
                    stats["unavailable"] += 1
                if isinstance(exc, KeyboardInterrupt) or reason:
                    stats["unstarted"] = (
                        stats["total"] - stats["completed"] - stats["unavailable"]
                    )
                raise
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
            unified=options.unified,
        )
        result["version_dir"] = version.folder
    if options.unified and result.get("issues"):
        # 已知选择不完整时只保存可用原件。不能用残缺的成员摘要锁死后续重跑。
        return None, version.objects
    folder = target_dir(version.folder, name, create=True)
    store(folder / "selection.json", encode(plan), client.check)
    return folder, version.objects


def _members(options, locations, result):
    pairs = selected(options, locations, result)
    pairs.sort(key=lambda pair: (pair[1].location["source"], pair[1].offset))
    keys = {(n, c.location["source"]) for n, c in pairs}
    if len(keys) != len(pairs):
        raise error("collection_duplicate_id")
    entries = []
    available = []
    for number, clip in pairs:
        if "recovery_issue" in clip.location:
            if options.select_ids:
                exc = recovery_error(clip.location["recovery_issue"])
                if not options.unified:
                    raise exc
                result.setdefault("issues", []).append(
                    dict(
                        id=number,
                        source=clip.location["source"],
                        stage="read",
                        **error_fields(exc),
                    )
                )
            entries.append(record_of(number, clip))
        else:
            available.append((number, clip))
    if not available:
        raise error("collection_no_media")
    return pairs, keys, entries, available


def _scope(options, result):
    scope = scope_of(options, result)
    if options.unified and options.champion:
        # 比较的是原选择。某一款失败后不能把另一个编号当作当初的完整范围。
        if options.all_skins:
            scope.update(skin=None, all_skins=True)
        elif len(options.skin_ids) > 1:
            scope.update(skin=None, skins=list(options.skin_ids))
    return scope


def batch(options, client, locations, relations, result, on_progress, version):
    scope = _scope(options, result)
    if options.compare:
        previous, objects = read_manifest(
            options.compare,
            options.snapshot,
            target_name(scope),
            baseline=True,
            unified=options.unified,
        )
        check_selection(options, selection(previous["scope"]), selection(scope))
    pairs, keys, entries, available = _members(options, locations, result)
    dispatch = None
    if options.collect:
        folder, objects = _begin_collection(
            options, client, result, version, scope, keys
        )
        checks = nullcontext()
    else:
        # 同一比较任务的两侧共享停止信号，设备已失联时不再开启下一份原件。
        dispatch = file_jobs.Dispatch(partial)
        checks = verify_originals(objects, previous["items"], entries, dispatch)

    missing = sum(
        issue.get("stage") == "selection" for issue in result.get("issues", ())
    )
    stats = result["batch"] = batch_stats(
        len(pairs) + missing, unavailable=len(entries) + missing
    )
    update = ticker(result, on_progress)
    try:
        with checks as errors:
            _register(
                available,
                options.jobs,
                objects if options.collect else None,
                client.check,
                entries,
                stats,
                update,
                result if options.unified else None,
                dispatch,
            )
            events = link_events(relations, pairs)
        client.check()
    except Exception as exc:
        if options.unified and options.compare and stop_reason(exc):
            # 当前侧摘要只是比较的输入。旧库失联时本组尚未给出任何可用的对照结果。
            checked = stats["completed"] + stats["unavailable"]
            if "unstarted" not in stats and checked < stats["total"]:
                checked += 1
            stats.update(
                completed=0, unavailable=checked, unstarted=stats["total"] - checked
            )
        raise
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
    relations_report(events, result)
    if options.collect:
        if options.unified and result.get("issues"):
            result["baseline_complete"] = False
        else:
            store(folder / "collection.json", encode(snapshot), client.check)
            result["collection"] = folder
        result["status"] = delivery_status(result, stats)
    else:
        compare(errors, previous, snapshot, result, unified=options.unified)
        if options.unified and not stats["completed"]:
            result["status"] = "failed"
        client.check()
