"""把同一英雄的选择合并，每次只持有一个对象的游戏资源。"""

import json
import re
from contextlib import ExitStack
from copy import copy

from ..lookup.catalog import Catalog, is_special_alias
from ..lookup.query import game_versions
from ..lookup.resources import Client
from .library import begin_version, resolve_version, target_dir
from .report import failure, progress, totals


def targets(options, catalog):
    selections = {}
    if options.all_champions:
        selections.update({h["alias"]: None for h in catalog.heroes})
    if options.all_maps:
        folder = options.client.resolve() / "Game/DATA/FINAL/Maps/Shipping"
        numbers = set()
        for path in folder.iterdir():
            match = re.fullmatch(
                r"(?:Common|Map([1-9][0-9]*))\.wad\.client", path.name, re.IGNORECASE
            )
            if match and path.is_file():
                numbers.add(int(match[1] or 0))
        if not numbers:
            raise ValueError(f"未找到地图资源包 {folder}")
        selections.update({f"map-{n}": [] for n in numbers})
    for text in options.target or ():
        name, _, value = text.partition(":")
        if not value.isascii() or not (value.isdigit() or value == "*"):
            raise ValueError(
                f"无效目标 {text}，请使用 英雄:皮肤序号、英雄:* 或 map:编号"
            )
        if name.lower() == "map":
            if value == "*":
                raise ValueError("地图需要明确编号")
            selections[f"map-{int(value)}"] = []
            continue
        alias = catalog.find(name)["alias"]
        if value == "*":
            selections[alias] = None
        elif selections.setdefault(alias, set()) is not None:
            selections[alias].add(int(value))
    return {key: sorted(ids) if ids else ids for key, ids in selections.items()}


def request(options, name, numbers):
    task = copy(options)
    task.target = None
    task.all_champions = False
    task.all_maps = False
    if name.startswith("map-"):
        task.map = int(name[4:])
        task.lobby = False
    else:
        task.champion = name
        task.skin_ids = numbers or []
        task.all_skins = numbers is None
        task.ownership = True
    if options.export and options.organized is None:
        child = options.export / name
        if child.is_symlink() or child.is_junction():
            raise ValueError(f"子目录为链接，拒绝写入 {child}")
        task.export = child
    return task


def compare_targets(options, groups, result, previous):
    """完整枚举时保留旧清单独有的对象，显式子集只核对用户点名的对象。"""
    if not options.compare or options.target:
        return
    names = {
        name
        for name in previous
        if (options.all_maps if name.startswith("map-") else options.all_champions)
        and not is_special_alias(name)
    }
    if names != groups.keys():
        result["target_changes"] = {
            "previous_only": sorted(names - groups.keys()),
            "current_only": sorted(groups.keys() - names),
        }
        result["status"] = "partial"


def _ordered(groups, catalog, family_order):
    """合并导出时让同一英雄的两个目标相邻，普通版先交付共用内容。"""
    if not family_order:
        return sorted(groups.items())

    def key(item):
        name = item[0]
        if is_special_alias(name):
            return catalog.find(name)["prime_alias"], 1, name
        return name, 0, name

    return sorted(groups.items(), key=key)


def run_targets(options, result, elapsed, execute, on_progress, *, family_order=False):
    with ExitStack() as stack:
        client = Client(stack)
        game = options.client.resolve() / "Game"
        if options.collect:
            builds = game_versions(game, client)
        else:
            for kind in ("code", "content"):
                client.track(game / f"{kind}-metadata.json")
        catalog = None
        if options.all_champions or any(
            not t.lower().startswith("map:") for t in options.target or ()
        ):
            catalog = Catalog(client, options.client.resolve(), options.locale)
        groups = targets(options, catalog)
        version = None
        if options.compare:
            old = options.compare / "targets.json"
            if (
                old.is_file()
                and not old.is_symlink()
                and "targets" in (data := json.loads(old.read_bytes()))
            ):
                reference, previous = options.compare, data["targets"]
            else:
                reference, info = resolve_version(options.compare, options.snapshot)
                previous = info["plan"]["targets"]
            compare_targets(options, groups, result, previous)
        if options.export:
            options.export.mkdir(exist_ok=True)
        if options.collect:
            plan = {
                "targets": groups,
                "locale": options.locale,
                "category": options.category,
            }
            if options.lobby:
                plan["lobby"] = True
            version = begin_version(
                options.collect, builds, plan, options.snapshot, client.check
            )
            result["version_dir"] = version.folder

        rows = result["targets"] = []
        for name, numbers in _ordered(groups, catalog, family_order):
            row = {"target": name, "status": "ok"}
            rows.append(row)
            start = elapsed()
            try:
                progress(on_progress, row, "start", index=len(rows), total=len(groups))
                client.check()
                task = request(options, name, numbers)
                if options.compare:
                    task.compare = target_dir(reference, name)
                    if reference != options.compare:
                        task.snapshot = None
                execute(task, row, elapsed, on_progress, catalog, version)
                client.check()
            except KeyboardInterrupt:
                row["status"] = "cancelled"
                raise
            except Exception as exc:  # noqa: BLE001  单个对象失败不截断其他目标。
                failure(row, exc)
            finally:
                row["ms"] = round(elapsed() - start, 3)
                if "ownership" in row:
                    row["checked"] = row.pop("ownership")["checked"]
                for key in ("sources", "bins", "query_ms"):
                    row.pop(key, None)
                progress(
                    on_progress,
                    row,
                    "done",
                    index=len(rows),
                    total=len(groups),
                    status=row["status"],
                    ms=row["ms"],
                    positions=row.get("positions", 0),
                )
                if row["status"] == "cancelled" or len(rows) == len(groups):
                    result["totals"] = totals(rows, len(groups), client.bytes_read)
                    result["wad_bytes"] = result["totals"]["wad_bytes"]
            if row["status"] not in {"ok", "skipped"}:
                result["status"] = "partial"
        processed = {row["status"] for row in rows} - {"skipped"}
        if not processed:
            result["status"] = "skipped"
        elif processed == {"failed"}:
            result["status"] = "failed"
