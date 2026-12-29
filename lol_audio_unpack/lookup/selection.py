"""在同版名单中区分点选范围与可用资源，保留独立缺项。"""

from ..failures import stop_reason
from ..messages import error, known_error_code
from .catalog import Catalog
from .game_catalog import GameCatalog
from .resources import ARCHIVE_ERRORS, check_archive, selection_issue


def champion_archives(root, alias, locale):
    folder = root / "Game/DATA/FINAL/Champions"
    yield folder / f"{alias}.wad.client"
    if locale:
        yield folder / f"{alias}.{locale}.wad.client"


def roster(options, catalog):
    """名单和全选沿用同一批可核实的经典关联，单列资料中已知但无法确认的英雄。"""
    keyword = options.champions or ""
    unverified = []
    if options.unified and isinstance(catalog, Catalog):
        rows = catalog.search(keyword, unverified=unverified)
    else:
        rows = catalog.search(keyword)
    return rows, unverified


def _check_list(options, rows, result, *, opened=(), unverified=()):
    """经典关系已由同版详情核实，按物理包汇总缺项，不为列名单打开对局包。"""
    root = options.client.resolve()
    available, missing = [], []
    checked = dict.fromkeys(opened)
    for hero, exc in unverified:
        missing.append(hero)
        key = (
            exc.error_params["archive"]
            if known_error_code(exc) in ARCHIVE_ERRORS
            else hero["alias"]
        )
        checked.setdefault(key, (exc, []))[1].append(hero["alias"])
    for hero in rows:
        physical = hero.get("prime_alias", hero["alias"])
        usable = True
        for path in champion_archives(root, physical, options.locale):
            if path not in checked:
                try:
                    check_archive(path)
                except (ValueError, OSError) as exc:
                    if stop_reason(exc):
                        raise
                    checked[path] = exc, []
                else:
                    checked[path] = None
            if problem := checked[path]:
                problem[1].append(hero["alias"])
                usable = False
        (available if usable else missing).append(hero)
    for problem in checked.values():
        if problem:
            selection_issue(result, problem[0], targets=problem[1])
    return available, missing


def list_champions(options, catalog, result):
    """可用名单只列能定位包的英雄，已知缺包的英雄另列。"""
    rows, unverified = roster(options, catalog)
    result["metadata_locale"] = catalog.language
    if options.unified:
        rows, missing = _check_list(options, rows, result, unverified=unverified)
        if missing:
            result["missing_champions"] = missing
            if not rows:
                result["status"] = "failed"
    result["champions"] = rows


def list_skins(options, client, catalog, hero, result):
    """资料可证实的皮肤仍能列出，缺包会影响后续查找，单独告知。"""
    if options.unified and isinstance(catalog, GameCatalog):
        skins = catalog.skins(hero, client=client)
    else:
        skins = catalog.skins(hero)
    result["skins"] = [s.describe() for s in skins.values()]
    if options.unified:
        _check_list(options, [hero], result, opened=client.files)


def selected_skins(options, skins, result):
    """整位英雄覆盖已点选的有效子集，额外点名的无效序号仍需回报。"""
    requested = set(options.skin_ids)
    numbers = (
        list(skins) if options.all_skins else sorted(requested.intersection(skins))
    )
    if missing := sorted(requested.difference(skins)):
        exc = error("skin_unavailable", skins=missing)
        if not numbers:
            raise exc
        selection_issue(result, exc, skins=missing)
    return numbers


def has_archive_issue(result):
    """已在批量预检中确认不能打开的包，不为另选的大厅音频再次解析。"""
    return any(
        issue["error_code"] in ARCHIVE_ERRORS for issue in result.get("issues", ())
    )
