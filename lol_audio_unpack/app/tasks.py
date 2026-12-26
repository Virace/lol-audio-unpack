"""把同一英雄的选择合并，每次只持有一个对象的游戏资源。"""

import re
from contextlib import ExitStack
from copy import copy

from ..lookup.catalog import Catalog, is_special_alias
from ..lookup.game_files import GamePath
from ..lookup.query import game_versions
from ..lookup.resources import Client
from ..messages import error
from .library import begin_version, resolve_version, target_dir
from .report import failure, progress, totals


def _map_numbers(root):
    folder = root.resolve() / "Game/DATA/FINAL/Maps/Shipping"
    numbers = set()
    for path in folder.iterdir():
        match = re.fullmatch(
            r"(?:Common|Map([1-9][0-9]*))\.wad\.client", path.name, re.IGNORECASE
        )
        if match and path.is_file():
            numbers.add(int(match[1] or 0))
    if not numbers:
        raise error("map_archives_missing", path=str(folder))
    return numbers


def targets(options, catalog):
    selections = {}
    if options.all_champions:
        selections.update({h["alias"]: None for h in catalog.search("")})
    elif options.target and isinstance(catalog, Catalog):
        catalog.prefetch_classic(text.partition(":")[0] for text in options.target)
    if options.all_maps:
        selections.update({f"map-{n}": [] for n in _map_numbers(options.client)})
    for text in options.target or ():
        name, _, value = text.partition(":")
        if not value.isascii() or not (value.isdigit() or value == "*"):
            raise error("batch_target_invalid", target=text)
        if name.lower() == "map":
            if value == "*":
                raise error("batch_map_number_required")
            selections[f"map-{int(value)}"] = []
            continue
        alias = catalog.find(name)["alias"]
        if value == "*":
            selections[alias] = None
        elif selections.setdefault(alias, set()) is not None:
            selections[alias].add(int(value))
    return {key: sorted(ids) if ids else ids for key, ids in selections.items()}


def request(options, name, numbers, *, reference=None):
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
            raise error("export_subfolder_link", path=str(child))
        task.export = child
    if reference is not None:
        task.compare = target_dir(reference, name)
        if reference != options.compare:
            task.snapshot = None
    return task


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


def ordered_targets(groups, catalog, family_order):
    """合并导出时让同一英雄的两个目标相邻，普通版先交付共用内容。"""
    if not family_order:
        return sorted(groups.items())

    def key(item):
        name = item[0]
        if is_special_alias(name):
            return catalog.find(name)["prime_alias"], 1, name
        return name, 0, name

    return sorted(groups.items(), key=key)


def metadata_stamps(root, client):
    """先登记来源，再沿用此次查询已经读取的文件身份，避免覆盖正在核对的旧值。"""
    game = root / "Game"
    stamps = []
    for kind in ("code", "content"):
        path = game / f"{kind}-metadata.json"
        if path not in client.stamps:
            client.track(path)
        stamps.append(client.stamps[path])
    return stamps


def _reference(options, groups, result):
    if not options.compare:
        return None
    reference, info = resolve_version(options.compare, options.snapshot)
    compare_targets(options, groups, result, info["plan"]["targets"])
    return reference


def _open_targets(options, result, client, check_source):
    root = options.client.resolve()
    if options.collect:
        builds = game_versions(root / "Game", client)
    elif not isinstance(root, GamePath):
        # 清单版本已由检测固定。登记不存在的本机元数据会让批量与单条生成不同的归档身份。
        metadata_stamps(root, client)
    # 受理和执行可能在不同线程。核对此后由 client.check() 持续跟踪的同一组文件。
    if check_source is not None:
        check_source(client)
    catalog = None
    if options.all_champions or any(
        not t.lower().startswith("map:") for t in options.target or ()
    ):
        catalog = Catalog.for_source(client, root, options.locale)
    groups = targets(options, catalog)
    reference = _reference(options, groups, result)
    if options.export:
        options.export.mkdir(exist_ok=True)
    version = None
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
    return groups, catalog, reference, version


def _finish(row, elapsed_ms, on_progress, index, planned):
    row["ms"] = round(elapsed_ms, 3)
    if "ownership" in row:
        row["checked"] = row.pop("ownership")["checked"]
    for key in ("sources", "bins", "query_ms"):
        row.pop(key, None)
    progress(
        on_progress,
        row,
        "done",
        index=index,
        total=planned,
        status=row["status"],
        ms=row["ms"],
        positions=row.get("positions", 0),
    )


def run_targets(
    options,
    result,
    elapsed,
    execute,
    on_progress,
    *,
    family_order=False,
    check_source=None,
):
    """按目标隔离失败，取消时保留当前对象与剩余数量。"""
    with ExitStack() as stack:
        client = Client(stack)
        groups, catalog, reference, version = _open_targets(
            options, result, client, check_source
        )
        current_only = set(result.get("target_changes", {}).get("current_only", ()))
        planned = len(groups)
        rows = result["targets"] = []
        for name, numbers in ordered_targets(groups, catalog, family_order):
            row = {"target": name, "status": "ok"}
            rows.append(row)
            start = elapsed()
            try:
                progress(on_progress, row, "start", index=len(rows), total=planned)
                client.check()
                # 旧计划没有此目标，只报告名单变化。已列入计划却缺清单时仍须报错。
                if name in current_only:
                    row["status"] = "skipped"
                    continue
                task = request(options, name, numbers, reference=reference)
                execute(task, row, elapsed, on_progress, catalog, version)
                client.check()
            except KeyboardInterrupt:
                row["status"] = "cancelled"
                raise
            except Exception as exc:  # noqa: BLE001  单个对象失败不截断其他目标。
                failure(row, exc)
            finally:
                _finish(row, elapsed() - start, on_progress, len(rows), planned)
                if row["status"] == "cancelled" or len(rows) == planned:
                    result["totals"] = totals(rows, planned, client.bytes_read)
                    result["wad_bytes"] = result["totals"]["wad_bytes"]
            if row["status"] not in {"ok", "skipped"}:
                result["status"] = "partial"
        processed = {row["status"] for row in rows} - {"skipped"}
        if not processed and not current_only:
            result["status"] = "skipped"
        elif processed == {"failed"}:
            result["status"] = "failed"
