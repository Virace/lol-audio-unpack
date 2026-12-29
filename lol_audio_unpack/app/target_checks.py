"""交付前只读所选目标的名单和文件属性。包头、声明和正文留到实际处理。"""

from ..lookup.catalog import Catalog
from ..lookup.resources import ARCHIVE_ERRORS, check_archive, selection_issue
from ..lookup.selection import champion_archives, selected_skins
from ..messages import error, known_error_code
from .report import stop_reason


def _archives(args, hero):
    root = args.client
    if hero:
        name = hero.get("prime_alias", hero["alias"])
        paths = champion_archives(root, name, args.locale)
    else:
        paths = _map_archives(root, args.map, args.locale)
    for path in paths:
        yield path, True
    # 与 discover 一致。单图只在来源含有 Common 时才会打开它。
    if args.map:
        for path in _map_archives(root, 0, args.locale):
            yield path, False


def _map_archives(root, number, locale):
    folder = root / "Game/DATA/FINAL/Maps/Shipping"
    name = f"Map{number}" if number else "Common"
    yield folder / f"{name}.wad.client"
    if locale:
        yield folder / f"{name}.{locale}.wad.client"


def check_map(root, number: int, locale: str | None = None) -> None:
    """地图名单沿用交付的主包、配音包预检，不读取地图 WAD。"""
    for path in _map_archives(root, number, locale):
        check_archive(path)


class ArchiveChecks:
    """同批普通和经典英雄可共用包。只复用已确认的包级故障，不扩大条目错误。"""

    def __init__(self):
        self._checked = {}
        self._failed = {}

    def check(self, args, hero, row):
        for path, required in _archives(args, hero):
            if path not in self._checked:
                try:
                    check_archive(path)
                except (OSError, ValueError) as exc:
                    self._checked[path] = exc
                else:
                    self._checked[path] = None
            if exc := self._checked[path]:
                if not required and known_error_code(exc) == "game_archive_missing":
                    continue
                _archive_problem(args, hero, row, exc)
                break

    def remember(self, row):
        for issue in (row, *row.get("issues", ())):
            code = issue.get("error_code")
            if code not in ARCHIVE_ERRORS:
                continue
            archive = issue["error_params"]["archive"]
            _, first = self._failed.setdefault(archive, (code, row["target"]))
            if first != row["target"]:
                issue["shared_with"] = first

    def skip_failed(self, args, catalog, row):
        """预检无法发现坏包头。实际解析失败后，后续依赖同包的目标不再重试。"""
        if not self._failed or args.category == "Lobby":
            return
        hero = catalog.find(args.champion) if args.champion else None
        for path, required in _archives(args, hero):
            if path.name in self._failed:
                code, _ = self._failed[path.name]
                if not required and code == "game_archive_missing":
                    continue
                _archive_problem(args, hero, row, error(code, archive=path.name))
                break


def _archive_problem(args, hero, row, exc):
    if not args.lobby or known_error_code(exc) not in ARCHIVE_ERRORS:
        raise exc
    if "id" not in hero:
        # GAME 简表没有可独立处理的选人资源，不能让缺包目标继续进入交付。
        if args.explicit_lobby or args.web_selection:
            selection_issue(
                row,
                error("lobby_metadata_required", champion=hero["alias"]),
                lobby=True,
            )
        raise exc
    # 大厅只读同版资料包，无法打开对局包时也能单独核实。
    selection_issue(row, exc)


def _skins(args, catalog, hero, row):
    if not isinstance(catalog, Catalog):
        # 单 GAME 和精简安装要读 WAD 目录才知道皮肤，不能在这里提前逐包获取。
        return
    try:
        known = catalog.skins(hero)
        if args.skin_ids:
            selected_skins(args, known, row)
    except (OSError, ValueError, EOFError, KeyError, TypeError) as exc:
        if not args.lobby or stop_reason(exc):
            raise
        selection_issue(row, exc)


def preflight(args, client, result, catalog=None, *, checks=None):
    """单目标和批量共用预检。返回本次打开的名单，供实际查询复用。"""
    if args.offline or not args.unified or args.category == "Lobby":
        return catalog
    if not (args.export or args.collect or args.single_delivery or args.web_selection):
        return catalog
    result["stage"] = "preflight"
    hero = None
    if args.champion:
        catalog = catalog or Catalog.for_source(
            client, args.client.resolve(), args.locale, include_missing=True
        )
        hero = catalog.find(args.champion)
        _skins(args, catalog, hero, result)
    (checks or ArchiveChecks()).check(args, hero, result)
    for issue in result.get("issues", ()):
        issue["stage"] = "preflight"
    result.pop("stage")
    return catalog
