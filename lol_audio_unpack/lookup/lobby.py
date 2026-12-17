"""按英雄的实际 ID 和客户端语言定位大厅原始 OGG。"""

from functools import partial
from pathlib import Path

from .resources import Client, Clip

PARTS = (
    ("choose", "champion-choose-vo", "选用语音"),
    ("ban", "champion-ban-vo", "禁用语音"),
    ("sfx", "champion-sfx-audios", "选人音效"),
)


def asset_paths(root, locale):
    for folder in (root, root / "LeagueClient"):
        resources = folder / "Plugins/rcp-be-lol-game-data"
        for language in dict.fromkeys(("default", locale)):
            if language:
                yield from sorted(resources.glob(f"{language}-assets*.wad"))


def _read(entry):
    with entry.open() as stream:
        data = stream.read()
    if not data.startswith(b"OggS"):
        raise ValueError("大厅音频缺少 OGG 文件头")
    return data


def append_lobby(options, client, result, hero, locations):
    """大厅无 Wwise 媒体 ID。按逻辑英雄编号和实际 OGG 路径区分三类来源。"""
    locale = result["locale"]
    if not locale:
        raise ValueError("大厅语音需要明确的音频语言")
    voice = "default" if locale.lower() == "en_us" else locale
    assets = client.lobby = Client(client.stack)
    for path in asset_paths(options.client.resolve(), voice):
        assets.add(path)
        # 名单与大厅可能读取同一份资料包，始终保留第一次打开时的身份。
        if client.stamps.setdefault(path, assets.stamps[path]) != assets.stamps[path]:
            raise RuntimeError(f"查询期间来源变化，请重新查询 {path}")
    number = hero["id"]
    ids = [number]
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
            result.setdefault("lobby_missing", []).append(title)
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
        raise ValueError("当前语言和英雄没有可用的大厅音频")
