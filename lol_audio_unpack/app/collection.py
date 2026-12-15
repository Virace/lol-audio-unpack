"""显式收藏原始媒体。每个目录记录一次选择，完整清单最后发布。"""

import hashlib
import json
import re
from collections import Counter, defaultdict, deque
from functools import partial
from pathlib import Path

from ..lookup.events import incomplete
from ..lookup.query import select
from ..lookup.resources import ChoiceRequired, Clip
from ..lookup.search import search
from .delivery import output
from .report import relations_report, ticker


def encode(value):
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode()


def store(path, data, check):
    """只能复用内容完全相等的普通文件，不替换已有内容。"""
    if path.is_symlink():
        raise ValueError(f"目标是符号链接 {path}")
    if path.exists():
        if not path.is_file() or path.read_bytes() != data:
            raise FileExistsError(f"已有内容与本次不符，拒绝覆盖 {path}")
        return False
    with output(path, check) as file:
        file.write(data)
    return True


def object_path(root, digest):
    if not re.fullmatch("[0-9a-f]{64}", digest):
        raise ValueError("收藏清单中的 SHA-256 无效")
    path = root / f"{digest}.wem"
    if path.is_symlink():
        raise ValueError(f"收藏引用了符号链接 {path}")
    return path


def read_object(root, item):
    path = object_path(root, item["sha256"])
    data = path.read_bytes()
    if len(data) != item["bytes"] or hashlib.sha256(data).hexdigest() != item["sha256"]:
        raise ValueError(f"收藏文件内容已变化 {path}")
    return data


def manifest_path(root, name, snapshot):
    return root / (f"{name}.{snapshot}.json" if snapshot else f"{name}.json")


def read_manifest(root, snapshot=None):
    path = manifest_path(root, "collection", snapshot)
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"缺少完整收藏清单 {path}，请用原请求继续收藏")
    data = json.loads(path.read_bytes())
    if data["format"] != (2 if "skins" in data["scope"] else 1) or not data["items"]:
        raise ValueError("无法识别收藏清单")
    keys = {(item["id"], item["source"]) for item in data["items"]}
    if len(keys) != len(data["items"]) or any(
        tuple(pair) not in keys for event in data["events"] for pair in event["targets"]
    ):
        raise ValueError("收藏清单有重复记录或引用了范围外媒体")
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
            raise ValueError("收藏清单中存在跨皮肤引用")
    return data


def offline(options, result):
    root = options.client
    manifest = read_manifest(root, options.snapshot)
    scope = manifest["scope"]
    result.update(scope=scope, versions=manifest["versions"], locale=scope["locale"])
    events = manifest["events"]
    items = manifest["items"]
    if options.skin is not None:
        if options.skin not in scope.get("skins", [scope["skin"]]):
            raise ValueError("皮肤不在本次收藏范围内")
        if "skins" in scope:
            items = [i for i in items if options.skin in i["skins"]]
            events = [e for e in events if options.skin in e["skins"]]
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
                result["events"], scope["champion"], options.search, result
            )
        return {}
    targets = None
    if options.event:
        matches = [e for e in events if e["name"] == options.event]
        if len(matches) != 1:
            raise ChoiceRequired("skin", "收藏中未记录该事件或有多份声明")
        event = result["relation"] = matches[0]
        if event.get("play_status", event["status"]) != "complete" or event.get(
            "unresolved_events"
        ):
            raise ValueError(f"收藏中的事件关系未确认 {event['status']}")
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
            path = object_path(root, item["sha256"])
            location["file"] = str(path)
            if not path.is_file() or path.stat().st_size != item["bytes"]:
                result.setdefault("unresolved", []).append(
                    f"收藏文件缺失或长度异常 {path}"
                )
        locations.setdefault(item["id"], []).append(
            Clip(location, partial(read_object, root, item))
        )
    if not locations:
        raise ValueError("本次收藏未包含该事件对应的媒体")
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


def fingerprint(data):
    return hashlib.sha256(data).hexdigest()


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


def batch(options, client, locations, relations, result, on_progress):
    pairs = selected(options, locations)
    pairs.sort(key=lambda pair: (pair[1].location["source"], pair[1].offset))
    keys = {(n, c.location["source"]) for n, c in pairs}
    if len(keys) != len(pairs):
        raise ValueError("同一容器中存在同号记录，无法确定收藏身份")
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
    root = options.collect
    if root:
        plan = {
            "scope": scope,
            "versions": result["versions"],
            "inputs": fingerprint(
                encode({str(p): s for p, s in client.stamps.items()})
            ),
            "members": fingerprint(encode(sorted(keys))),
        }
        client.check()
        if options.snapshot:
            base = read_manifest(root)
            if selection(base["scope"]) != selection(scope):
                raise ValueError("新增快照须与初始收藏范围一致")
        root.mkdir(exist_ok=True)
        if not (root / "selection.json").exists() and any(root.iterdir()):
            raise ValueError(f"收藏目录非空且缺少原始选择，请另选目录 {root}")
        store(
            manifest_path(root, "selection", options.snapshot),
            encode(plan),
            client.check,
        )
    else:
        previous = read_manifest(options.compare, options.snapshot)
        if selection(previous["scope"]) != selection(scope):
            raise ValueError(f"收藏与本次查询范围不同，请核对 {previous['scope']}")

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
        if root:
            created = store(object_path(root, digest), data, client.check)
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
        "format": 2 if "skins" in scope else 1,
        "scope": scope,
        "versions": result["versions"],
        "items": entries,
        "events": events,
    }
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
        or (root and result["missing_media"])
        or stats["unavailable"]
        or result.get("ownership_issues")
        else "ok"
    )
    if root:
        store(
            manifest_path(root, "collection", options.snapshot),
            encode(snapshot),
            client.check,
        )
        result["collection"] = root
    else:
        compare(options.compare, previous, snapshot, result)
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


def compare(root, previous, current, result):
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
            read_object(root, old[key])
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
