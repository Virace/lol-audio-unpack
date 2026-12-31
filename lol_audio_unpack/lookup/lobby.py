"""按英雄的实际 ID 和客户端语言定位大厅原始 OGG。"""

from collections import defaultdict
from functools import partial
from pathlib import Path

from ..failures import stop_reason
from ..messages import current_language, error
from .labels import label
from .resources import (
    Client,
    Clip,
    open_archive,
    remember_archive_error,
    selection_issue,
)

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


def _borrow(assets, catalog, path):
    """资料目录与补充的大厅包都由批次持有，目标只借用它们的读取窗口。"""
    if code := catalog.lobby_errors.get(path):
        raise error(code, archive=path.name)
    owner = catalog.archives
    if path not in owner.files:
        if owner.lobby is None:
            owner.lobby = Client(owner.stack)
            owner.lobby.stamps = owner.stamps
        owner = owner.lobby
        if path not in owner.files:
            open_archive(owner, path)
    assets.borrow(owner, path)


def _assets(options, voice, kinds, client, catalog):
    """同一批次按来源复用已打开的资料包，局部故障不阻断另一种语言的包。"""
    assets = client.lobby = Client(client.stack)
    failures = {}
    languages = {
        "default" if kind == "sfx" else voice
        for kind, _, _ in PARTS
        if not kinds or kind in kinds
    }
    for path in asset_paths(options.client.resolve(), voice):
        language = path.name.partition("-")[0]
        if language not in languages:
            continue
        if catalog is None:
            assets.add(path)
        else:
            try:
                _borrow(assets, catalog, path)
            except (OSError, EOFError, ValueError) as exc:
                remember_archive_error(
                    catalog.archives, path, exc, catalog.lobby_errors
                )
                failures[language] = exc
                continue
        # 名单与大厅可能读取同一份资料包，始终保留第一次打开时的身份。
        if client.stamps.setdefault(path, assets.stamps[path]) != assets.stamps[path]:
            raise error("source_changed", RuntimeError)
    return assets, failures


def _selected_asset(assets, ids, folder, language):
    for actual in ids:
        path = (
            f"plugins/rcp-be-lol-game-data/global/{language}/v1/{folder}/{actual}.ogg"
        )
        try:
            entry = assets.unique(path)
        except FileNotFoundError:
            continue
        if entry.record.size:
            return actual, path, entry
    return None


def append_lobby(options, client, result, hero, locations, *, catalog=None):
    """大厅无 Wwise 媒体 ID。按逻辑英雄编号和实际 OGG 路径区分三类来源。"""
    locale = result["locale"]
    if not locale:
        raise error("lobby_locale_required")
    voice = "default" if locale.lower() == "en_us" else locale
    kinds = options.lobby_kinds
    if catalog and options.source:
        # 来源只用于缩小待查类别。最终仍需按完整来源字符串唯一匹配真实位置。
        kinds = (
            tuple(
                kind
                for kind, folder, _ in PARTS
                if (not kinds or kind in kinds) and f"/v1/{folder}/" in options.source
            )
            or kinds
        )
    assets, failures = _assets(options, voice, kinds, client, catalog)
    # 只有 GAME 时缺少大厅资料和英雄数字 ID。附带查询保留对局声音并报告缺项。
    number = hero.get("id")
    ids = [number] if number is not None else []
    if hero.get("prime_id"):
        ids.append(hero["prime_id"])
    missing = defaultdict(list)
    for kind, folder, title in PARTS:
        if kinds and kind not in kinds:
            continue
        language = "default" if kind == "sfx" else voice
        reason = failures.get(language)
        try:
            selected = _selected_asset(assets, ids, folder, language)
        except (OSError, EOFError, ValueError) as exc:
            if catalog is None or stop_reason(exc):
                raise
            assets.check_active()
            reason = exc
            selected = None
        if not selected:
            missing[reason].append(kind)
            result.setdefault("lobby_missing", []).append(
                label(kind, current_language())
            )
            result.setdefault("lobby_missing_kinds", []).append(kind)
            continue
        actual, path, entry = selected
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
        if len(missing) == 1 and None not in missing:
            raise next(iter(missing))
        raise error("lobby_audio_missing", champion=hero["alias"], locale=locale)
    if catalog is not None:
        for reason, kinds in missing.items():
            exc = reason or error(
                "lobby_parts_missing",
                champion=hero["alias"],
                parts=[label(k, current_language()) for k in kinds],
            )
            selection_issue(result, exc, lobby=True, lobby_missing_kinds=kinds)
