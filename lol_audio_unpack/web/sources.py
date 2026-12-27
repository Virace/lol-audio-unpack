"""发现和校验本机英雄联盟客户端，先展示版本和可用音频语言。"""

import json
import os
import sys
from contextlib import ExitStack
from pathlib import Path
from threading import Thread

from ..app import Request, diagnostics, paths, portraits
from ..app.library import encode, fingerprint
from ..app.tasks import targets
from ..lookup.catalog import Catalog
from ..lookup.game_files import GamePath
from ..lookup.name_tables import hero_text, name_stamps
from ..lookup.query import audio_locale, game_versions
from ..lookup.resources import Client
from ..messages import error, known_error_code
from . import cache
from .manifest_input import invalid
from .manifest_sessions import check_cancelled, manifest_root
from .source_stamp import client_stamp


def _registered_paths():
    if sys.platform == "darwin":
        for base in (Path("/Applications"), Path.home() / "Applications"):
            yield str(base / "League of Legends.app")
    elif os.name == "nt":
        import winreg

        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, r"Software\Tencent\LOL"
            ) as key:
                path = winreg.QueryValueEx(key, "InstallPath")[0]
        except OSError:
            pass
        else:
            yield path
    if os.name == "nt" and (program_data := os.environ.get("ProgramData")):
        index = Path(program_data) / "Riot Games/RiotClientInstalls.json"
        try:
            data = json.loads(index.read_bytes())
        except OSError, ValueError:
            data = {}
        registered = data.get("associated_client") if isinstance(data, dict) else None
        if isinstance(registered, dict):
            yield from registered


def discover():
    """只查启动器登记与 macOS 常规应用位置，不扫描磁盘。"""
    found = {}
    for raw in _registered_paths():
        if not isinstance(raw, str):
            continue
        try:
            path = paths.client_root(paths.local_path(os.path.normpath(raw)))
        except OSError, ValueError:
            continue
        found.setdefault(path, str(path))
    return list(found.values())


def build_label(builds):
    version = builds.get("content") or builds.get("code")
    return version.split("+")[0] if version else "本地资源"


def map_label(number, name):
    """本机名单与离线库各用自己的地图名，模式资料只补充本机检索。"""
    return "公共资源 (Common)" if number == 0 else name or f"地图 {number}"


def map_entry(number, name, mode=None, names=None):
    """在线与离线共用地图字段，旧版工作台从原有字段读取英文模式名。"""
    label = map_label(number, name)
    entry = {"id": f"map:{number}", "name": label, "number": number, "group": "map"}
    if number and isinstance(mode, str) and mode and mode != label:
        entry["title"] = mode
    if number and names:
        entry["localized"] = names
        english = names.get("en", {})
        for source, field in (("name", "name_en"), ("title", "title_en")):
            if value := english.get(source):
                entry[field] = value
    return entry


def _map(number, catalog):
    if not catalog or not number:
        return map_entry(number, None)
    return map_entry(
        number,
        catalog.map_rows.get(number, {}).get("name"),
        catalog.modes.get(number, {}).get("gameModeName"),
        catalog.map_names(number),
    )


def _map_entries(root, maps, locale, catalog):
    groups = targets(Request(client=root, all_maps=True), None)
    for number in sorted(int(x[4:]) for x in groups):
        if not isinstance(maps, GamePath):
            yield _map(number, catalog)
            continue
        name = f"Map{number}" if number else "Common"
        voice = maps.tree.files.get((maps / f"{name}.{locale}.wad.client").path)
        if voice is None:
            continue
        entry = _map(number, catalog)
        if number:
            # 只取清单声明的文件大小，避免为显示流量提示预读分片。
            base = maps.tree.files.get((maps / f"{name}.wad.client").path)
            if base and base.size and voice.size:
                total = base.size + voice.size
                if 0 < total < 2**53:
                    entry["wad_bytes"] = total
        yield entry


def hero_entry(row, builds, source_locale=None):
    name, title = hero_text(row, source_locale, builds)
    entry = {
        "id": row["alias"],
        "name": name,
        "title": title,
        "group": "champion",
    }
    if "id" in row:
        entry["number"] = row["id"]
    for field in ("name_en", "title_en", "localized"):
        if field in row:
            entry[field] = row[field]
    if "special" in row:
        entry.update(
            name=f"{name} · 经典",
            special=row["special"],
            prime_alias=row["prime_alias"],
            prime_id=row["prime_id"],
        )
    return entry


def _catalog(client, root, locale):
    if isinstance(root, GamePath):
        try:
            return Catalog.for_source(client, root, locale)
        except (OSError, EOFError, KeyError, ValueError, TypeError) as exc:
            if not root.tree.has_metadata or known_error_code(exc) == "unavailable":
                raise
            # 配对的主名单不可用时必须保留原来源，不能装作用户只提供了 GAME。
            raise invalid("LCU") from exc
    if not any(
        (base / "Plugins/rcp-be-lol-game-data").is_dir()
        for base in (root, root / "LeagueClient")
    ):
        return None
    try:
        return Catalog(client, root, locale)
    except FileNotFoundError:
        return None


def _root(path):
    if not isinstance(path, str) or not path.strip():
        raise error("client_path_required")
    return paths.client_root(paths.local_path(path))


def edition_label(builds):
    code = builds.get("code", "").casefold()
    if "publictencent" in code:
        return "腾讯国服"
    if "publicriot" in code:
        return "Riot 客户端"
    if code.endswith(".code.public"):
        return "Riot 客户端（推测）"
    return "区服未识别"


def _locales(game):
    champions = game / "DATA/FINAL/Champions"
    maps = game / "DATA/FINAL/Maps/Shipping"
    return sorted(
        {
            p.name.split(".")[1]
            for folder in (champions, maps)
            for p in folder.glob("*.??_??.wad.client")
            if p.is_file()
            and folder.joinpath(p.name.split(".")[0] + ".wad.client").is_file()
        }
    )


def inspect_client(path):
    root = _root(path)
    game = root / "Game"
    with ExitStack() as stack:
        client = Client(stack)
        builds = game_versions(game, client)
        client.check()
    return {
        "path": str(root),
        "version": build_label(builds) if builds else "版本未知",
        "edition": edition_label(builds),
        "locales": _locales(game),
        "builds": builds,
    }


def candidates(*preferred):
    rows = {}
    for path in dict.fromkeys([*preferred, *discover()]):
        if not path:
            continue
        try:
            info = inspect_client(path)
        except OSError, ValueError, KeyError:
            continue
        rows[Path(info["path"])] = info
    return list(rows.values())


def open_source(path, locale=None):
    root = _root(path)
    source = open_game(root, locale, _locales(root / "Game"))
    return dict(source, scope={"client": str(root), "locale": source["locale"]})


def open_game(root, locale, locales):
    """按已核验的文件树组装名单，路径和清单各自在外层提供打开凭据。"""
    game = root / "Game"
    champions = game / "DATA/FINAL/Champions"
    maps = game / "DATA/FINAL/Maps/Shipping"
    if locale is not None and not isinstance(locale, str):
        raise error("audio_locale_invalid", requested="")
    locale = audio_locale(locale or None, locales, required=True)
    with ExitStack() as stack:
        client = Client(stack)
        builds = game_versions(game, client)
        stamp = client_stamp(root, locale, client)
        entries = []
        catalog = None
        if champions.is_dir():
            catalog = _catalog(client, root, locale)
            if catalog is None:
                # 精简客户端可没有资料包。只采用有根包的内部名，不推断其他皮肤。
                for package in sorted(champions.glob("*.wad.client")):
                    alias = package.name.removesuffix(".wad.client")
                    if alias.isalnum() and package.is_file():
                        entries.append(
                            {"id": alias, "name": alias, "group": "champion"}
                        )
            else:
                # 经典模式的共用关系只能逐个读取英雄详情核实。CDN 首屏限于有配套 WAD 的英雄。
                rows = (
                    catalog.heroes if isinstance(root, GamePath) else catalog.search("")
                )
                entries.extend(
                    hero_entry(catalog.with_english(row), builds, catalog.locale)
                    for row in rows
                )
        if maps.is_dir() and any(maps.glob("*.wad.client")):
            entries.extend(_map_entries(root, maps, locale, catalog))
        name_locales = catalog.name_locales if catalog else {"source": None}
        # 同版本重装语言包后重新确认客户端时，不能沿用旧名单和详情。
        files = [(str(p), token) for p, token in name_stamps(root, locale)]
        name_stamp = fingerprint(encode([files, name_locales, entries]))
        client.check()
    if not entries:
        raise error("client_audio_missing")
    version = build_label(builds) if builds else "版本未知"
    edition = "Riot CDN" if isinstance(root, GamePath) else edition_label(builds)
    return {
        "label": f"{edition} · {version} · {locale}",
        "builds": builds,
        "source_stamp": stamp,
        "entries": entries,
        "locale": locale,
        "locales": locales,
        "metadata_locale": catalog.language if catalog else None,
        "name_locales": name_locales,
        "name_stamp": name_stamp,
    }


def classic_champions(data):
    """只接受已打开的清单。明确查询全部或一个普通英雄，结果供确认前合并。"""
    scope = data.get("scope")
    if not isinstance(scope, dict) or scope.keys() != {
        "source_ref",
        "source_stamp",
        "locale",
    }:
        raise error("invalid_workbench_request")
    if data.keys() == {"scope", "all"} and data["all"] is True:
        champion = None
    elif data.keys() == {"scope", "champion"}:
        champion = data["champion"]
        if (
            not isinstance(champion, str)
            or not champion.isascii()
            or not champion.isalnum()
        ):
            raise error("invalid_workbench_request")
    else:
        raise error("invalid_workbench_request")
    root = manifest_root(scope)
    if not root.tree.has_metadata:
        return {"entries": [], "missing": [], "metadata": False}
    key = root.tree.session, scope["locale"], champion
    entries = cache.classic_champions.get(key)
    if entries is not None:
        return {"entries": entries, "missing": [], "metadata": True}
    with ExitStack() as stack:
        client = Client(stack)
        catalog = _catalog(client, root, scope["locale"])
        rows, missing = catalog.classic_champions(client, champion, check_cancelled)
        entries = [
            hero_entry(catalog.with_english(row), root.tree.builds, catalog.locale)
            for row in rows
        ]
        client.check()
    # 最后一条核实后仍可能因切换来源中断连接，不能复用迟到的结果。
    check_cancelled()
    if not missing:
        cache.classic_champions.put(key, entries)
    return {"entries": entries, "missing": missing, "metadata": True}


def details(scope):
    root = manifest_root(scope) or Path(scope["client"])
    alias = scope.get("champion")
    if not alias:
        return {"skins": [], "abilities": {}}
    with ExitStack() as stack:
        client = Client(stack)
        catalog = _catalog(client, root, scope.get("locale"))
        if catalog is None:
            return {"skins": [{"skin": 0, "name": "原皮肤"}], "abilities": {}}
        hero = catalog.find(alias)
        result = catalog.localized_details(hero)
        client.check()
        return result


def cache_portraits(setup, source):
    """只在客户端已成功打开后补图。与迁移共用锁，避免在搬移过程中重建旧库。"""
    request = diagnostics.request_id()

    def work():
        try:
            with setup.library_read:
                if not setup.moving:
                    root = Path(paths.layout()["library"])
                    portraits.cache(root, Path(source["scope"]["client"]))
        except (ValueError, OSError) as exc:
            diagnostics.background("portrait-cache", request, exc)

    try:
        Thread(target=work, daemon=False).start()
    except RuntimeError as exc:
        diagnostics.background("portrait-cache", request, exc)


def portrait(scope):
    source = manifest_root(scope)
    if source and not source.tree.has_metadata:
        raise error("local_icon_missing", FileNotFoundError)
    number = scope.get("map")
    alias = scope.get("champion", "")
    state = scope.get("state", "default")
    if number is not None:
        if type(number) is not int or number <= 0 or state not in ("default", "active"):
            raise error("map_icon_missing", FileNotFoundError)
        alias = ""
    elif not isinstance(alias, str) or not alias:
        raise error("portrait_missing", FileNotFoundError)
    if scope.get("offline"):
        root = Path(paths.layout()["library"])
        image = portraits.saved(root, alias.casefold(), number, state)
    elif source or scope.get("client"):
        root = source or Path(scope["client"])
        image = portraits.live(root, alias.casefold(), number, state)
    else:
        image = None
    if not image:
        raise error("local_icon_missing", FileNotFoundError)
    return image
