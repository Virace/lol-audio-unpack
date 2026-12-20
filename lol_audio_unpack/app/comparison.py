"""逐个核实旧库原件，并按来源、皮肤和事件声明对照两个观察点。"""

from collections import Counter, defaultdict
from contextlib import contextmanager

from ..lookup.events import incomplete
from ..messages import error, error_fields, localized
from . import file_jobs
from .report import has_incomplete_results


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
            row.update(previous=localized(old[0]), current=localized(new[0]))
        differences.append(row)
    result["event_counts"] = dict(counts)


def _check_group(objects, group):
    # 每路只持有一个旧文件的正文。相同内容的多个位置仍逐项核实。
    errors = {}
    for item in group:
        if "recovery_issue" in item:
            continue
        try:
            objects.read(item)
        except (OSError, ValueError) as exc:
            errors[item["id"], item["source"]] = error_fields(exc)
    return errors


@contextmanager
def verify_originals(objects, items, unresolved):
    """在读取当前来源的同时核实旧库。正常退出后才能使用按位置汇总的错误。"""
    if unresolved:
        # 当前侧已无法唯一恢复时，与旧侧核实出的内容无从比较。
        skip = {(item["id"], item["source"]) for item in unresolved}
        items = [item for item in items if (item["id"], item["source"]) not in skip]
    with file_jobs.executor(len(items), file_jobs.READ_WORKERS) as submit:
        checks = [
            submit(_check_group, objects, group)
            for group in file_jobs.blocks(items, lambda item: item.get("bytes", 0))
        ]
        errors = {}
        yield errors
        for finish in checks:
            errors.update(finish())


def compare(errors, previous, current, result):
    """只对照已核验的原始媒体。旧侧独有的条目不推断为删除。"""
    old = {(r["id"], r["source"]): r for r in previous["items"]}
    new = {(r["id"], r["source"]): r for r in current["items"]}
    before = event_links(previous["events"])
    after = event_links(current["events"])
    result["previous_versions"] = previous["versions"]
    compare_events(previous["events"], current["events"], result)
    result["previous_relation_issues"] = [
        localized(e) for e in previous["events"] if incomplete(e)
    ]
    result["previous_missing_media"] = [
        localized(e) for e in previous["events"] if e.get("missing_media")
    ]
    # 已知引用缺媒体时，该声明未核实；只有播放关系本身不完整才影响同皮肤的其他位置。
    issues = result["previous_relation_issues"] + result["relation_issues"]
    uncertain = {skin for event in issues for skin in event.get("skins", [None])}
    changes = result["changes"] = []
    for key in sorted(old.keys() | new.keys()):
        row = {"id": key[0], "source": key[1]}
        changes.append(row)
        failure = errors.get(key)
        if "recovery_issue" in old.get(key, {}) or "recovery_issue" in new.get(key, {}):
            failure = error_fields(error("comparison_media_unrecoverable"))
        if failure is not None:
            # 旧库原件由后台线程核对，提示语言由本次请求决定。
            row.update(content="unverified", **localized(failure))
            continue
        if key not in old:
            row["content"] = "new"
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
    unavailable = result.get("batch", {}).get("unavailable", 0)
    result["status"] = (
        "partial" if has_incomplete_results(result, unavailable) else "ok"
    )
