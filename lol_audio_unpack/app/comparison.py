"""逐个核实旧库原件，并按来源、皮肤和事件声明对照两个观察点。"""

from collections import Counter, defaultdict
from contextlib import contextmanager
from functools import partial

from ..lookup.events import incomplete
from ..lookup.game_files import GamePath
from ..messages import error, error_fields, localized
from . import file_jobs
from .report import has_incomplete_results


def _legacy_command(options, saved):
    """只拼接可还原的旧参数，路径来自当前请求，终端按宿主规则处理引号。"""
    grouped = saved.get("all_skins") or saved.get("skins")
    if (saved.get("event") and grouped) or (
        saved.get("category") == "Lobby" and saved.get("skin") is None and not grouped
    ):
        # 旧路径式的单事件必须指定一款皮肤，纯大厅也总会记入皮肤编号。
        return None
    client = (
        "CLIENT"
        if isinstance(options.client, GamePath)
        else str(options.client.absolute())
    )
    command = ["lau", client]
    if options.map is not None:
        command.extend(("--map", str(options.map)))
    else:
        command.append(options.champion)
        if saved.get("all_skins"):
            command.append("--all-skins")
        else:
            for skin in saved.get("skins", (saved.get("skin"),)):
                if type(skin) is int:
                    command.extend(("--skin", str(skin)))
        if saved.get("lobby"):
            command.append("--lobby")
    for option in ("locale", "category", "event", "source"):
        value = saved.get(option)
        if isinstance(value, str) and value and value.isprintable():
            command.append(f"--{option}={value}")
    for number in saved.get("ids", ()):
        if type(number) is int:
            command.extend(("--select", str(number)))
    command.extend(("--compare", str(options.compare.absolute())))
    if options.snapshot:
        command.extend(("--snapshot", options.snapshot))
    return command


def _event_scope(scope):
    # 同一款皮肤的同名声明可能从一条变成多条，此时归属从范围移到逐条记录。
    if (
        scope.get("event")
        and type(scope.get("skin")) is int
        and "skins" not in scope
        and not scope.get("all_skins")
    ):
        return dict(scope, skin=None, skins=[scope["skin"]])
    return scope


def _event_members(snapshot):
    scope = _event_scope(snapshot["scope"])
    if scope is snapshot["scope"]:
        return snapshot
    return dict(
        snapshot,
        scope=scope,
        items=[dict(row, skins=scope["skins"]) for row in snapshot["items"]],
        events=[dict(row, skins=scope["skins"]) for row in snapshot["events"]],
    )


def check_selection(options, saved, requested):
    """比较前先核对点选意图，过往的默认原皮不能与整位英雄直接比较。"""
    if saved == requested or (
        options.unified
        and options.event
        and _event_scope(saved) == _event_scope(requested)
    ):
        return
    keys = requested.keys() | {"all_skins", "lobby", "skins"}
    missing = object()
    fields = sorted(
        k for k in keys if saved.get(k, missing) != requested.get(k, missing)
    )
    details = {}
    if options.unified:
        if command := _legacy_command(options, saved):
            details["legacy_command"] = command
        details["saved"] = {k: saved.get(k) for k in fields}
        details["requested"] = {k: requested.get(k) for k in fields}
    raise error("comparison_scope_mismatch", fields=fields or ["scope"], **details)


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


def _unverified(issues, old, new, errors):
    """位置失败只影响该位置，缺一款皮肤时不能断言其旧位置或声明已消失。"""
    numbers, skins = set(), set()
    if not issues:
        return numbers, skins
    absent_game = absent_lobby = False
    for issue in issues:
        if "id" in issue:
            if issue.get("source"):
                errors[issue["id"], issue["source"]] = issue
            else:
                numbers.add(issue["id"])
        elif issue.get("lobby"):
            absent_lobby = True
        elif issue.get("skins"):
            skins.update(issue["skins"])
        else:
            absent_game = True
    if absent_game:
        skins.add(None)
    for key in old.keys() - new.keys():
        item = old[key]
        affected = (
            absent_lobby
            if item.get("lobby")
            else (
                absent_game
                or (skins and "skins" not in item)
                or not skins.isdisjoint(item.get("skins", ()))
            )
        )
        if affected or key[0] in numbers:
            errors.setdefault(
                key, error_fields(error("comparison_media_unrecoverable"))
            )
    return numbers, skins


def _uncertain_events(groups, numbers, skins):
    """同一声明组少一款皮肤后会换分组键。两侧都保留为未核实。"""
    if not numbers and not skins:
        return set()
    return {
        key[:3]
        for key, events in groups.items()
        if None in skins
        or (skins and not key[3])
        or not skins.isdisjoint(key[3])
        or any(pair[0] in numbers for event in events for pair in event["targets"])
    }


def compare_events(previous, current, result, numbers=(), skins=frozenset()):
    """按声明对照本次选择内的关系。一个事件未决时，其他声明仍然可以独立核对。"""
    before, after = event_groups(previous), event_groups(current)
    uncertain = _uncertain_events(before, numbers, skins) | _uncertain_events(
        after, numbers, skins
    )
    counts = Counter()
    differences = result["event_changes"] = []
    for key in sorted(before.keys() | after.keys()):
        old, new = before.get(key, []), after.get(key, [])
        if key[:3] in uncertain:
            state = "unverified"
        elif not old:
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


def _check_group(objects, group, dispatch):
    # 每路只持有一个旧文件的正文。相同内容的多个位置仍逐项核实。
    errors = {}
    for item in group:
        if dispatch.failure is not None:
            break
        if "recovery_issue" in item:
            continue
        try:
            objects.read(item)
        except (OSError, ValueError) as exc:
            if dispatch.stop(exc):
                break
            errors[item["id"], item["source"]] = error_fields(exc)
    return errors


@contextmanager
def verify_originals(objects, items, unresolved, dispatch=None):
    """在读取当前来源的同时核实旧库。正常退出后才能使用按位置汇总的错误。"""
    if unresolved:
        # 当前侧已无法唯一恢复时，与旧侧核实出的内容无从比较。
        skip = {(item["id"], item["source"]) for item in unresolved}
        items = [item for item in items if (item["id"], item["source"]) not in skip]
    with file_jobs.executor(len(items), file_jobs.READ_WORKERS) as submit:
        dispatch = dispatch or file_jobs.Dispatch(submit)
        checks = []
        errors = {}
        for group in file_jobs.blocks(items, lambda item: item.get("bytes", 0)):
            finish = submit(_check_group, objects, group, dispatch)
            if submit is partial:
                # 小批量没有后台线程，先查旧件，避免旧盘已失联还通读当前来源。
                errors.update(finish())
            else:
                checks.append(finish)
            if dispatch.failure is not None:
                raise dispatch.failure
        yield errors
        for finish in checks:
            errors.update(finish())
            if dispatch.failure is not None:
                raise dispatch.failure


def compare(errors, previous, current, result, *, unified=False):
    """只对照已核验的原始媒体。旧侧独有的条目不推断为删除。"""
    if unified and previous["scope"]["skin"] != current["scope"]["skin"]:
        previous, current = _event_members(previous), _event_members(current)
    old = {(r["id"], r["source"]): r for r in previous["items"]}
    new = {(r["id"], r["source"]): r for r in current["items"]}
    before = event_links(previous["events"])
    after = event_links(current["events"])
    result["previous_versions"] = previous["versions"]
    errors = errors or {}
    numbers, skins = _unverified(result.get("issues", ()), old, new, errors)
    compare_events(previous["events"], current["events"], result, numbers, skins)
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
    for key in sorted(old.keys() | new.keys() | errors.keys()):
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
        # 无法归到具体皮肤的容器失败也可能改变共享位置的归属和声明组。
        verified = None not in skins and members.isdisjoint(skins)
        complete = verified and members.isdisjoint(uncertain)
        row["relations_changed"] = (
            (before.get(key) != after.get(key)) if complete else None
        )
        if "skins" in current["scope"]:
            row["skins_changed"] = (
                old[key].get("skins") != new[key].get("skins") if verified else None
            )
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
