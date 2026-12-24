"""按英雄的实际 ID 和客户端语言定位大厅原始 OGG。"""

from functools import partial
from pathlib import Path

from ..messages import current_language, error
from .labels import label
from .resources import Client, Clip

PARTS = (
    ("choose", "champion-choose-vo", label("choose")),
    ("ban", "champion-ban-vo", label("ban")),
    ("sfx", "champion-sfx-audios", label("sfx")),
)


def asset_paths(root, locale):
    for folder in (root, root / "LeagueClient"):
        resources = folder / "Plugins/rcp-be-lol-game-data"
        for language in dict.fromkeys(("default", locale)):
            if language:
                yield from sorted(resources.glob(f"{language}-assets*.wad"))


def _read(entry):
    data = entry.read()
    if not data.startswith(b"OggS"):
        raise error("lobby_ogg_invalid")
    return data


def append_lobby(options, client, result, hero, locations):
    """大厅无 Wwise 媒体 ID。按逻辑英雄编号和实际 OGG 路径区分三类来源。"""
    locale = result["locale"]
    if not locale:
        raise error("lobby_locale_required")
    voice = "default" if locale.lower() == "en_us" else locale
    assets = client.lobby = Client(client.stack)
    for path in asset_paths(options.client.resolve(), voice):
        assets.add(path)
        # 名单与大厅可能读取同一份资料包，始终保留第一次打开时的身份。
        if client.stamps.setdefault(path, assets.stamps[path]) != assets.stamps[path]:
            raise error("source_changed", RuntimeError)
    # 只有 GAME 时缺少大厅资料和英雄数字 ID。附带查询保留对局声音并报告缺项。
    number = hero.get("id")
    ids = [number] if number is not None else []
    if hero.get("prime_id"):
        ids.append(hero["prime_id"])
    for kind, folder, title in PARTS:
        language = "default" if kind == "sfx" else voice
        for actual in ids:
            path = f"plugins/rcp-be-lol-game-data/global/{language}/v1/{folder}/{actual}.ogg"
            try:
                entry = assets.unique(path)
            except FileNotFoundError:
                continue
            if entry.record.size:
                break
        else:
            result.setdefault("lobby_missing", []).append(
                label(kind, current_language())
            )
            result.setdefault("lobby_missing_kinds", []).append(kind)
            continue
        result["sources"].append(entry.origin)
        origin = dict(entry.origin)
        origin.update(
            lobby=kind,
            title=title,
            champion_id=number,
            asset_id=actual,
            type="SFX" if kind == "sfx" else "VO",
            bytes=entry.record.size,
        )
        origin["source"] = f"{Path(origin['wad']).name}/{path}"
        if "skin_ids" in result:
            origin["skins"] = result["skin_ids"]
        locations.setdefault(number, []).append(Clip(origin, partial(_read, entry)))
    if not locations:
        raise error("lobby_audio_missing", champion=hero["alias"], locale=locale)
