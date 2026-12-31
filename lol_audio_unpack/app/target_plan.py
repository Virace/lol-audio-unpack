"""全选名单的可核实范围，固定基线计划及其跨版本比较。"""

from copy import copy

from ..lookup.resources import selection_issue
from ..messages import error


def available_scope(options, groups, result):
    """精简来源全选时保留可列举的一侧，未列出的另一侧不能判成版本删除。"""
    if not (options.unified and options.all_champions and options.all_maps):
        return options
    available = copy(options)
    available.all_champions = any(not name.startswith("map-") for name in groups)
    available.all_maps = any(name.startswith("map-") for name in groups)
    if not available.all_champions:
        selection_issue(
            result,
            error("champion_archives_missing"),
            target="--all-champions",
            stage="preflight",
        )
    elif not available.all_maps:
        path = options.client.resolve() / "Game/DATA/FINAL/Maps/Shipping"
        selection_issue(
            result,
            error("map_archives_missing", path=str(path)),
            target="--all-maps",
            stage="preflight",
        )
    return available


def collection_plan(options, groups, work, result):
    """保留每个英雄原来的选择，失败的子集不缩小固定快照的范围。"""
    plan = {
        "targets": {
            name: g.scope(options) for name, g in groups.items() if not g.problem
        },
        "locale": options.locale,
        "category": options.category,
    }
    lobby = sorted(task.champion for task, _ in work if task and task.lobby)
    if lobby:
        if all(task.lobby for task, _ in work if task and task.champion):
            plan["lobby"] = True
        else:
            plan["lobby_targets"] = lobby
    # 不把无法解析的点名丢掉并登记成另一份恰好较小的完整计划。
    unresolved = [name for name, group in groups.items() if group.problem]
    unresolved.extend(
        issue["target"] for issue in result.get("issues", ()) if "target" in issue
    )
    if unresolved:
        plan["unresolved_targets"] = sorted(unresolved)
    invalid = {
        task.champion: issue["error_params"]["skins"]
        for task, row in work
        if task and task.all_skins
        for issue in row.get("issues", ())
        if issue["error_code"] == "skin_unavailable"
    }
    if invalid:
        plan["invalid_skins"] = invalid
    return plan


def compare_targets(options, groups, result, previous):
    """全选时按原始目标核对两侧名单，显式点名不推断范围外的变化。"""
    if not options.compare or options.target:
        return

    def selected(names):
        # 单英雄归档用小写，批量保留内部名。与 resolve_target 一样忽略大小写。
        return {
            name.casefold(): name
            for name in names
            if (options.all_maps if name.startswith("map-") else options.all_champions)
        }

    old = selected(previous)
    current = selected(groups)
    if old.keys() != current.keys():
        result["target_changes"] = {
            "previous_only": sorted(old[k] for k in old.keys() - current.keys()),
            "current_only": sorted(current[k] for k in current.keys() - old.keys()),
        }
        result["status"] = "partial"


def unverified_targets(options, groups, result, plan):
    """找出上次全选未能列举的范围，另一侧照常核对。"""
    skipped = set()
    for scope, requested in (
        ("--all-champions", options.all_champions),
        ("--all-maps", options.all_maps),
    ):
        if requested and scope in plan.get("unresolved_targets", ()):
            skipped.update(
                name
                for name in groups
                if name.startswith("map-") == (scope == "--all-maps")
            )
            selection_issue(
                result,
                error("baseline_scope_unverified", scope=scope),
                target=scope,
                stage="preflight",
            )
    return skipped
