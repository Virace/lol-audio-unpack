"""管理本地媒体库。每个目标目录记录一次选择，完整清单最后发布。"""

from collections import Counter, defaultdict, deque
from functools import partial
from pathlib import Path

from ..lookup.events import incomplete
from ..lookup.query import select
from ..lookup.resources import ChoiceRequired, Clip
from ..lookup.search import search
from .library import (
    Objects,
    begin_version,
    encode,
    fingerprint,
    read_json,
    resolve_target,
    store,
    target_dir,
)
from .report import relations_report, ticker


def target_name(scope):
    return scope["champion"] or ("bank" if "bank" in scope else f"map-{scope['map']}")


def read_manifest(root, snapshot=None, name=None, *, baseline=False):
    from . import automatic

    # 早期 V4 目标目录只读，不能把旧文件混入新的共享内容池。
    root = root.absolute()
    legacy = root / (f"collection.{snapshot}.json" if snapshot else "collection.json")
    if not baseline and not snapshot and (root / "library.json").is_file():
        from .library import versions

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
            raise ValueError(
                f"请指定版本目录 {folder}，可选 {[p.name for p in choices]}"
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
            raise ValueError(f"媒体库目标与版本清单不一致 {folder}")
        expected = 3
        objects = Objects(folder.parents[2] / "objects")
    if data["format"] != expected or not data["items"]:
        raise ValueError("无法识别媒体库清单")
    if name and target_name(data["scope"]).casefold() != name.casefold():
        raise ValueError(f"指定的对象 {name} 与媒体库清单不符")
    keys = {(item["id"], item["source"]) for item in data["items"]}
    if len(keys) != len(data["items"]) or any(
        tuple(pair) not in keys for event in data["events"] for pair in event["targets"]
    ):
        raise ValueError("媒体库清单有重复记录或引用了范围外媒体")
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
            raise ValueError("媒体库清单中存在跨皮肤引用")
    return data, objects


def offline(options, result):
    name = options.champion if options.map is None else f"map-{options.map}"
    manifest, objects = read_manifest(options.client, options.snapshot, name)
    scope = manifest["scope"]
    result.update(scope=scope, versions=manifest["versions"], locale=scope["locale"])
    events = manifest["events"]
    items = manifest["items"]
    if options.skin is not None:
        requested = set(options.skin_ids)
        if not requested.issubset(scope.get("skins", [scope["skin"]])):
            raise ValueError("皮肤不在本次入库范围内")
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
            e for e in events if options.events.casefold() in e["name"].casefold()
        ]
        if options.search:
            result["events"] = search(
                result["events"],
                manifest.get("prime_alias") or scope["champion"],
                options.search,
                result,
            )
        return {}
    targets = None
    if options.event:
        matches = [e for e in events if e["name"] == options.event]
        if len(matches) != 1:
            raise ChoiceRequired("skin", "媒体库中未记录该事件或有多份声明")
        event = result["relation"] = matches[0]
        if event.get("play_status", event["status"]) != "complete" or event.get(
            "unresolved_events"
        ):
            raise ValueError(f"媒体库中的事件关系未确认 {event['status']}")
        if event.get("missing_media"):
            result["missing_media"] = [event]
            result["status"] = "partial"
        targets = {tuple(pair) for pair in event["targets"]}
    locations = {}
    for item in items:
        if targets is not None and (item["id"], item["source"]) not in targets:
            continue
        location = dict(item)
        if "recovery_issue" not in item:
            path = objects.path(item["sha256"], lobby=bool(item.get("lobby")))
            location["file"] = str(path)
            if not path.is_file() or path.stat().st_size != item["bytes"]:
                result.setdefault("unresolved", []).append(
                    f"媒体库文件缺失或长度异常 {path}"
                )
        locations.setdefault(item["id"], []).append(
            Clip(location, partial(objects.read, item))
        )
    if not locations:
        raise ValueError("本地媒体库中没有该事件对应的媒体")
    return locations


def scope_of(options, result):
    scope = {
        "champion": options.champion.lower() if options.champion else None,
        "skin": options.skin,
        "map": options.map,
        "locale": result["locale"],
        "category": options.category,
        "event": options.event,
        "ids": sorted(options.select_ids),
        "source": options.source,
    }
    if options.lobby:
        scope["lobby"] = True
    if options.champion is None and options.map is None:
        scope["bank"] = options.client.name
    if "skin_ids" in result:
        scope.update(skin=None, skins=result["skin_ids"])
        if options.all_skins:
            scope["all_skins"] = True
    return scope


def selection(scope):
    """全皮肤是动态选择，两个版本实际列出的成员分别留在各自清单内。"""
    if scope.get("all_skins"):
        return {k: v for k, v in scope.items() if k != "skins"}
    return scope


def selected(options, locations):
    if options.select_ids:
        return [(n, select(locations, n, options.source)) for n in options.select_ids]
    if any(not clips for clips in locations.values()):
        raise ValueError("部分候选缺少媒体，不能保存或核对完整范围")
    return [(n, clip) for n, clips in locations.items() for clip in clips]


def link_events(relations, pairs):
    """只给实际选择的位置附加关系。未选媒体不进入离线可用列表。"""
    paths = {}
    for number, clip in pairs:
        paths.setdefault(number, []).append(clip.location)
    events = []
    for row, allowed in relations:
        targets = [
            (number, location["source"])
            for number, banks in allowed.items()
            for location in paths.get(number, ())
            if location["path"] in banks
            and ("skins" not in row or row["skins"][0] in location["skins"])
        ]
        events.append(dict(row, targets=targets))
    return events


def contents(pairs, jobs):
    """游标和写入都由主线程独占。并行计算摘要时限制待交付条数与字节数。"""
    if jobs == 1:
        for number, clip in pairs:
            data = clip.read()
            yield number, clip, data, fingerprint(data)
        return

    from concurrent.futures import ThreadPoolExecutor

    pending = deque()
    buffered = 0
    budget = 32 * 1024 * 1024
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for number, clip in pairs:
            while pending and (
                len(pending) >= jobs or buffered + clip.location["bytes"] > budget
            ):
                n, item, data, future = pending.popleft()
                buffered -= len(data)
                yield n, item, data, future.result()
            data = clip.read()
            pending.append((number, clip, data, pool.submit(fingerprint, data)))
            buffered += len(data)
        while pending:
            number, clip, data, future = pending.popleft()
            yield number, clip, data, future.result()


def batch(options, client, locations, relations, result, on_progress, version):
    pairs = selected(options, locations)
    pairs.sort(key=lambda pair: (pair[1].location["source"], pair[1].offset))
    keys = {(n, c.location["source"]) for n, c in pairs}
    if len(keys) != len(pairs):
        raise ValueError("同一容器中存在同号记录，无法唯一确定入库的媒体")
    entries = []
    available = []
    for number, clip in pairs:
        if "recovery_issue" in clip.location:
            if options.select_ids:
                raise ValueError(f"媒体 {number} 无法唯一恢复，请检查 recovery_issue")
            entries.append(record_of(number, clip))
        else:
            available.append((number, clip))
    if not available:
        raise ValueError("本次选择没有可确定的媒体")
    scope = scope_of(options, result)
    if options.collect:
        plan = {
            "scope": scope,
            "versions": result["versions"],
            "inputs": fingerprint(
                encode({str(p): s for p, s in client.stamps.items()})
            ),
            "members": fingerprint(encode(sorted(keys))),
        }
        client.check()
        if version is not None:
            name = result["target"]
            if version.builds != result["versions"]:
                raise ValueError("入库过程中客户端版本变化，请重新启动任务")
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
        objects = version.objects
    else:
        previous, objects = read_manifest(
            options.compare, options.snapshot, target_name(scope), baseline=True
        )
        if selection(previous["scope"]) != selection(scope):
            raise ValueError(f"入库范围与本次查询范围不同，请核对 {previous['scope']}")

    stats = result["batch"] = {
        "total": len(pairs),
        "unavailable": len(entries),
        "completed": 0,
        "written": 0,
        "reused": 0,
        "bytes": 0,
        "written_bytes": 0,
    }
    update = ticker(result, on_progress)
    for number, clip, data, digest in contents(available, options.jobs):
        record = record_of(number, clip)
        record["sha256"] = digest
        if options.collect:
            created = store(
                objects.path(digest, lobby=bool(record.get("lobby"))),
                data,
                client.check,
            )
            stats["written" if created else "reused"] += 1
            if created:
                stats["written_bytes"] += len(data)
        entries.append(record)
        stats["completed"] += 1
        stats["bytes"] += len(data)
        if update:
            update()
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
    result["status"] = (
        "partial"
        if result["relation_issues"]
        or (options.collect and result["missing_media"])
        or stats["unavailable"]
        or result.get("ownership_issues")
        else "ok"
    )
    if options.collect:
        store(folder / "collection.json", encode(snapshot), client.check)
        result["collection"] = folder
    else:
        compare(objects, previous, snapshot, result)
        client.check()


def record_of(number, clip):
    record = dict(clip.location, id=number)
    if "wad" in record:
        record["wad"] = Path(record["wad"]).name
    return record


def event_links(events):
    links = {}
    for event in events:
        for pair in event["targets"]:
            links.setdefault(tuple(pair), set()).add(
                (
                    event["category"],
                    event["name"],
                    tuple(event["actions"]),
                    event["status"],
                    tuple(event.get("skins", ())),
                )
            )
    return links


def event_groups(events):
    groups = defaultdict(list)
    for event in events:
        key = (
            event["category"],
            event["name"],
            event["hash"],
            tuple(event.get("skins", ())),
        )
        groups[key].append(event)
    return groups


def compare_events(previous, current, result):
    """按声明对照本次选择内的关系。一个事件未决时，其他声明仍然可以独立核对。"""
    before, after = event_groups(previous), event_groups(current)
    counts = Counter()
    differences = result["event_changes"] = []
    for key in sorted(before.keys() | after.keys()):
        old, new = before.get(key, []), after.get(key, [])
        if not old:
            state = "new"
        elif not new:
            state = "previous_only"
        elif (
            len(old) != 1
            or len(new) != 1
            or any(incomplete(e) or e.get("missing_media") for e in old + new)
        ):
            state = "unverified"
        else:
            a, b = old[0], new[0]
            same = a["actions"] == b["actions"] and {
                tuple(pair) for pair in a["targets"]
            } == set(b["targets"])
            state = "same" if same else "changed"
        counts[state] += 1
        if state == "same":
            continue
        row = {"category": key[0], "name": key[1], "hash": key[2], "change": state}
        if key[3]:
            row["skins"] = key[3]
        if state == "changed":
            row.update(previous=old[0], current=new[0])
        differences.append(row)
    result["event_counts"] = dict(counts)


def compare(objects, previous, current, result):
    """只对照已核验的原始媒体。旧侧独有的条目不推断为删除。"""
    old = {(r["id"], r["source"]): r for r in previous["items"]}
    new = {(r["id"], r["source"]): r for r in current["items"]}
    before = event_links(previous["events"])
    after = event_links(current["events"])
    result["previous_versions"] = previous["versions"]
    compare_events(previous["events"], current["events"], result)
    result["previous_relation_issues"] = [
        e for e in previous["events"] if incomplete(e)
    ]
    result["previous_missing_media"] = [
        e for e in previous["events"] if e.get("missing_media")
    ]
    issues = result["previous_relation_issues"] + result["relation_issues"]
    if issues:
        result["status"] = "partial"
    uncertain = {skin for event in issues for skin in event.get("skins", [None])}
    changes = result["changes"] = []
    for key in sorted(old.keys() | new.keys()):
        row = {"id": key[0], "source": key[1]}
        changes.append(row)
        if "recovery_issue" in old.get(key, {}) or "recovery_issue" in new.get(key, {}):
            row.update(content="unverified", error="存在未能唯一恢复的媒体")
            result["status"] = "partial"
            continue
        if key not in old:
            row["content"] = "new"
            continue
        try:
            objects.read(old[key])
        except (OSError, ValueError) as exc:
            row.update(content="unverified", error=str(exc))
            result["status"] = "partial"
            continue
        if key not in new:
            row["content"] = "previous_only"
            continue
        row["content"] = (
            "same" if old[key]["sha256"] == new[key]["sha256"] else "changed"
        )
        members = set(old[key].get("skins", [None])) | set(
            new[key].get("skins", [None])
        )
        complete = members.isdisjoint(uncertain)
        row["relations_changed"] = (
            (before.get(key) != after.get(key)) if complete else None
        )
        if "skins" in current["scope"]:
            row["skins_changed"] = old[key]["skins"] != new[key]["skins"]
        if before.get(key) != after.get(key):
            row["previous_relations"] = sorted(before.get(key, ()))
            row["current_relations"] = sorted(after.get(key, ()))
    result["content_counts"] = dict(Counter(r["content"] for r in changes))
    states = {True: "changed", False: "same", None: "unverified"}
    result["relation_counts"] = dict(
        Counter(
            states[r["relations_changed"]] for r in changes if "relations_changed" in r
        )
    )
