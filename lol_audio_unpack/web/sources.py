"""发现和校验本机英雄联盟客户端，先展示版本和可用音频语言。"""

import json
import os
import re
import sys
from contextlib import ExitStack
from pathlib import Path
from threading import Thread

from ..app import Request, diagnostics, paths, portraits
from ..app.portraits import map_modes
from ..app.tasks import targets
from ..lookup.catalog import Catalog
from ..lookup.query import audio_locale, game_versions
from ..lookup.resources import Client
from ..messages import error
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


def _map(number, names, modes):
    label = map_label(number, names.get(number))
    entry = {"id": f"map:{number}", "name": label, "number": number, "group": "map"}
    title = modes.get(number, {}).get("gameModeName")
    if number and isinstance(title, str) and title and title != label:
        entry["title"] = title
    return entry


def hero_entry(row, builds):
    # 国服名单把称号放在 name，英雄名放在 description，两项都留给检索。
    name, title = row["name"], row["description"]
    if (
        title
        and "publictencent" in builds.get("code", "")
        and re.search(r"[\u4e00-\u9fff]", name)
    ):
        name, title = title, name
    entry = {
        "id": row["alias"],
        "number": row["id"],
        "name": name,
        "title": title,
        "group": "champion",
    }
    if "special" in row:
        entry.update(
            name=f"{name} · 经典",
            special=row["special"],
            prime_alias=row["prime_alias"],
            prime_id=row["prime_id"],
        )
    return entry


def _catalog(client, root, locale):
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
    game = root / "Game"
    champions = game / "DATA/FINAL/Champions"
    maps = game / "DATA/FINAL/Maps/Shipping"
    locales = _locales(game)
    if locale is not None and not isinstance(locale, str):
        raise error("audio_locale_invalid", requested="")
    locale = audio_locale(locale or None, locales, required=True)
    with ExitStack() as stack:
        client = Client(stack)
        builds = game_versions(game, client)
        stamp = client_stamp(root, locale, client)
        entries = []
        names = {}
        modes = {}
        metadata_locale = None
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
                metadata_locale = catalog.language
                entries.extend(hero_entry(row, builds) for row in catalog.search(""))
                try:
                    names = {m["id"]: m["name"] for m in catalog.read("maps")}
                except FileNotFoundError:
                    pass
                modes = map_modes(catalog)
        if maps.is_dir() and any(maps.glob("*.wad.client")):
            groups = targets(Request(client=root, all_maps=True), None)
            entries.extend(
                _map(n, names, modes) for n in sorted(int(x[4:]) for x in groups)
            )
        client.check()
    if not entries:
        raise error("client_audio_missing")
    version = build_label(builds) if builds else "版本未知"
    return {
        "scope": {"client": str(root), "locale": locale},
        "label": " · ".join([edition_label(builds), version, locale]),
        "builds": builds,
        "source_stamp": stamp,
        "entries": entries,
        "locale": locale,
        "locales": locales,
        "metadata_locale": metadata_locale,
    }


def details(scope):
    alias = scope.get("champion")
    if not alias:
        return {"skins": [], "abilities": {}}
    root = Path(scope["client"])
    with ExitStack() as stack:
        client = Client(stack)
        catalog = _catalog(client, root, scope.get("locale"))
        if catalog is None:
            return {"skins": [{"skin": 0, "name": "原皮肤"}], "abilities": {}}
        hero = catalog.find(alias)
        skins = [skin.describe() for skin in catalog.skins(hero).values()]
        abilities = catalog.abilities(hero)
        client.check()
        return {"skins": skins, "abilities": abilities}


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
    elif scope.get("client"):
        image = portraits.live(Path(scope["client"]), alias.casefold(), number, state)
    else:
        image = None
    if not image:
        raise error("local_icon_missing", FileNotFoundError)
    return image
