"""把同一英雄的选择合并，每次只持有一个对象的游戏资源。"""

import re
from contextlib import ExitStack
from copy import copy
from dataclasses import dataclass, field

from ..lookup.catalog import Catalog, is_special_alias
from ..lookup.game_files import GamePath
from ..lookup.query import game_versions
from ..lookup.resources import Client
from ..lookup.selection import roster
from ..messages import error, known_error_code
from .library import begin_version, resolve_version, target_dir
from .report import failure, progress, stop_reason, totals
from .request import choose_content, parse_target
from .target_checks import ArchiveChecks, preflight
from .target_plan import (
    available_scope,
    collection_plan,
    compare_targets,
    unverified_targets,
)

_TARGET_ERRORS = (OSError, ValueError, EOFError, KeyError, TypeError, RuntimeError)


def map_numbers(root, *, include_missing=True):
    """只枚举来源实际声明的地图。仅剩配音包时，新任务也要报告缺失的主包。"""
    folder = root.resolve() / "Game/DATA/FINAL/Maps/Shipping"
    numbers = set()
    if not folder.is_dir():
        return numbers
    for path in folder.iterdir():
        match = re.fullmatch(
            r"(?:Common|Map([1-9][0-9]*))(\.[a-z]{2}_[a-z]{2})?\.wad\.client",
            path.name,
            re.IGNORECASE,
        )
        if match and (include_missing or not match[2]) and path.is_file():
            numbers.add(int(match[1] or 0))
    return numbers


@dataclass
class _Group:
    """整位覆盖皮肤子集时仍保留点名编号，供名单核实并报告无效输入。"""

    whole: bool = False
    skins: set[int] = field(default_factory=set)
    inputs: list[str] = field(default_factory=list)
    problem: Exception | None = None

    def scope(self, options):
        if options.unified and options.category == "Lobby":
            return [] if options.web_selection else sorted(self.skins)
        return None if self.whole else sorted(self.skins)


def _legacy_target(text):
    name, _, value = text.partition(":")
    if not value.isascii() or not (value.isdigit() or value == "*"):
        raise error("batch_target_invalid", target=text)
    if name.lower() == "map":
        if value == "*":
            raise error("batch_map_number_required")
        return "map", int(value)
    return name, None if value == "*" else int(value)


def _groups(options, catalog):
    groups = {}
    if options.all_champions and catalog is not None:
        heroes, unverified = roster(options, catalog)
        groups.update({h["alias"]: _Group(whole=True) for h in heroes})
        for hero, exc in unverified:
            groups.setdefault(hero["alias"], _Group(whole=True, problem=exc))
    elif options.target and isinstance(catalog, Catalog):
        catalog.prefetch_classic(text.partition(":")[0] for text in options.target)
    if options.all_maps:
        numbers = map_numbers(options.client, include_missing=options.unified)
        if not numbers and not (options.unified and groups):
            path = options.client.resolve() / "Game/DATA/FINAL/Maps/Shipping"
            raise error("map_archives_missing", path=str(path))
        groups.update({f"map-{n}": _Group() for n in numbers})
    parse = parse_target if options.unified else _legacy_target
    for text in dict.fromkeys(options.target or ()):
        name, number = parse(text)
        if name == "map":
            group = groups.setdefault(f"map-{number}", _Group())
        else:
            try:
                alias = catalog.find(name)["alias"]
            except _TARGET_ERRORS as exc:
                if not options.unified or stop_reason(exc):
                    raise
                # 工作台重试以提交的英雄名取回全部勾选。终端无法解析的点名逐条报告。
                key = name if options.web_selection else text
                groups.setdefault(key, _Group(problem=exc)).inputs.append(text)
                continue
            group = groups.setdefault(alias, _Group())
            if number is None:
                group.whole = True
            else:
                group.skins.add(number)
        group.inputs.append(text)
    return groups


def targets(options, catalog):
    """给名单和工作台预览返回可处理的范围，执行时另保留解析失败的点名。"""
    groups = _groups(options, catalog)
    usable = {
        name: group.scope(options)
        for name, group in groups.items()
        if not group.problem
    }
    if not usable and groups:
        raise next(iter(groups.values())).problem
    return usable


def request(options, name, numbers, *, reference=None, explicit=()):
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
        if options.unified:
            choose_content(task)
            if task.all_skins and explicit:
                task.skin_ids = sorted(explicit)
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


def ordered_targets(groups, catalog, family_order):
    """合并导出时让同一英雄的两个目标相邻，普通版先交付共用内容。"""
    if not family_order:
        return sorted(groups.items())

    def key(item):
        name, group = item
        if is_special_alias(name) and not (isinstance(group, _Group) and group.problem):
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
        return None, set()
    reference, info = resolve_version(
        options.compare, options.snapshot, unified=options.unified
    )
    plan = info["plan"]
    skipped = unverified_targets(options, groups, result, plan)
    compare_targets(options, groups.keys() - skipped, result, plan["targets"])
    skipped.update(result.get("target_changes", {}).get("current_only", ()))
    return reference, skipped


def _open_targets(options, client, check_source):
    root = options.client.resolve()
    builds = None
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
        try:
            catalog = Catalog.for_source(
                client, root, options.locale, include_missing=options.unified
            )
        except ValueError as exc:
            if not (
                options.unified
                and options.all_maps
                and known_error_code(exc) == "champion_archives_missing"
            ):
                raise
    groups = _groups(options, catalog)
    if not groups:
        raise error("champion_archives_missing")
    return groups, catalog, builds


def _prepare(
    options, groups, catalog, client, reference, skipped, checks, family_order
):
    """在首件交付前查完本次可知的目标。单项失败仍占原来的组和顺序。"""
    work = []
    for name, group in ordered_targets(groups, catalog, family_order):
        row = {"target": name, "status": "ok"}
        if options.unified and group.inputs:
            row["inputs"] = group.inputs
        task = None
        try:
            if group.problem:
                raise group.problem
            # 旧计划没有此目标，只报告名单变化。已列入计划却缺清单时仍须报错。
            if name in skipped:
                row["status"] = "skipped"
            else:
                task = request(
                    options,
                    name,
                    group.scope(options),
                    reference=reference,
                    explicit=group.skins,
                )
                preflight(task, client, row, catalog, checks=checks)
        except _TARGET_ERRORS as exc:
            if stop_reason(exc):
                raise
            failure(row, exc)
            if options.unified:
                row["stage"] = "preflight"
        work.append((task, row))
    return work


def _begin(options, groups, work, builds, client, result):
    if not any(row["status"] in {"ok", "partial"} for _, row in work):
        return None
    client.check()
    if options.export:
        options.export.mkdir(exist_ok=True)
    if options.collect:
        plan = collection_plan(options, groups, work, result)
        version = begin_version(
            options.collect,
            builds,
            plan,
            options.snapshot,
            client.check,
            unified=options.unified,
        )
        result["version_dir"] = version.folder
        return version
    return None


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


def _tally(options, result, rows, planned, catalog_bytes):
    result["totals"] = totals(rows, planned, catalog_bytes)
    result["wad_bytes"] = result["totals"]["wad_bytes"]
    if not options.unified or "version_dir" not in result:
        return
    # 即使可用组都发布了清单，缺失的点名和未派发的目标仍然属于原计划。
    if (
        result.get("issues")
        or len(rows) < planned
        or any("collection" not in row for row in rows)
    ):
        result["baseline_complete"] = False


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
        if options.export:
            from .export_cache import cache_session

            stack.enter_context(cache_session())
        client = Client(stack)
        if options.unified:
            result["stage"] = "preflight"
        groups, catalog, builds = _open_targets(options, client, check_source)
        planned = len(groups)
        rows = result["targets"] = []
        checks = ArchiveChecks()
        try:
            available = available_scope(options, groups, result)
            reference, skipped = _reference(available, groups, result)
            work = _prepare(
                options,
                groups,
                catalog,
                client,
                reference,
                skipped,
                checks,
                family_order,
            )
            version = _begin(options, groups, work, builds, client, result)
            if options.unified:
                result.pop("stage")
            for task, row in work:
                rows.append(row)
                start = elapsed()
                try:
                    progress(on_progress, row, "start", index=len(rows), total=planned)
                    if row["status"] not in {"failed", "skipped"}:
                        client.check()
                        if options.unified:
                            checks.skip_failed(task, catalog, row)
                        execute(task, row, elapsed, on_progress, catalog, version)
                        client.check()
                except KeyboardInterrupt:
                    row["status"] = "cancelled"
                    raise
                except Exception as exc:  # noqa: BLE001  单个对象失败不截断其他目标。
                    failure(row, exc)
                finally:
                    if options.unified:
                        checks.remember(row)
                    _finish(row, elapsed() - start, on_progress, len(rows), planned)
                if row["status"] == "cancelled":
                    result["status"] = "cancelled"
                    return
                if row["status"] not in {"ok", "skipped"}:
                    result["status"] = "partial"
                if row.get("stopped"):
                    result["stopped"] = row["stopped"]
                    break
        finally:
            _tally(options, result, rows, planned, client.bytes_read)
        processed = {row["status"] for row in rows} - {"skipped"}
        if not processed and not skipped:
            result["status"] = "skipped"
        elif processed == {"failed"}:
            result["status"] = "failed"
            if options.unified and all(row.get("stage") == "preflight" for row in rows):
                result["stage"] = "preflight"
