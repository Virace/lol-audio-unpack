"""用当前客户端的装备资料解释 Common 中已有播放位置的装备事件。"""

import re
from collections import defaultdict
from contextlib import ExitStack
from functools import lru_cache
from pathlib import Path
from threading import Lock

from ..app import Request
from ..lookup.catalog import Catalog
from ..lookup.resources import Client, identity
from ..messages import error
from .browse import browse, scope_stamp
from .warnings import warning_fields


def _names(default):
    # 只认装备集里的完整名称。模式变体常沿用另一件装备的图标和名称，
    # 因此要求图标也明确指向此 ID，且同名候选只能有一个。
    matches = defaultdict(list)
    for number, item in default.items():
        icon = Path(item["iconPath"]).name
        if item["displayInItemSets"] and icon.partition("_")[0] == str(number):
            word = re.sub(r"[^a-z0-9]", "", item["name"].casefold())
            if word:
                matches[word].append(number)
    return {word: ids[0] for word, ids in matches.items() if len(ids) == 1}


def _identify(event, names):
    match = re.match(r"^(?:play|stop)_(?:sfx|item)_(?:item)?([^_]+)_", event.casefold())
    if not match:
        return None
    subject = match[1]
    if re.fullmatch(r"[1-9][0-9]*", subject):
        return int(subject), False
    if subject in names:
        return names[subject], False
    # 3181SanguineBladeBuff 等旧名可能与本版同编号装备不同。单列供核对。
    if prefix := re.fullmatch(r"([1-9][0-9]*)([a-z][a-z0-9]*)", subject):
        return int(prefix[1]), True
    return None


def _image(catalog, path):
    prefix = "/lol-game-data/assets/"
    if not path.startswith(prefix) or not path.lower().endswith(".png"):
        return None
    asset = "plugins/rcp-be-lol-game-data/global/default/" + path[len(prefix) :]
    try:
        with catalog.archives.unique(asset).open() as stream:
            image = stream.read()
    except FileNotFoundError:
        return None
    if image.startswith(b"\x89PNG\r\n\x1a\n"):
        return image
    return None


@lru_cache(maxsize=1)
def _build(root, locale, stamp, metadata):
    """仅缓存当前来源中匹配到的装备和图标。缓存键覆盖音频及两份资料包。"""
    links = browse(
        {"client": str(root), "locale": locale, "map": 0, "category": "ITEMS_Global"},
        relations=True,
    )
    if links["stamp"] != stamp:
        raise error("source_changed")
    with ExitStack() as stack:
        client = Client(stack)
        catalog = Catalog(client, root, locale)
        local = {row["id"]: row for row in catalog.read("items")}
        if catalog.language == "default":
            assets, default = catalog, local
        else:
            try:
                assets = Catalog(client, root, None)
                default = {row["id"]: row for row in assets.read("items")}
            except FileNotFoundError:
                assets, default = None, {}
        names = _names(default)
        grouped = defaultdict(list)
        total = 0
        for event in links["events"]:
            if event["category"] != "ITEMS_Global" or not event["targets"]:
                continue
            total += 1
            key = _identify(event["name"], names)
            if key and key[0] in local:
                grouped[key].append(event)

        icons = {}
        items = []
        hints = []
        for (number, uncertain), events in sorted(grouped.items()):
            row = local[number]
            if (
                assets
                and number not in icons
                and (image := _image(assets, row["iconPath"]))
            ):
                icons[number] = image
            positions = {tuple(t) for e in events for t in e["targets"]}
            bucket = hints if uncertain else items
            bucket.append(
                {
                    "id": number,
                    "name": row["name"],
                    "english": default.get(number, {}).get("name", ""),
                    "active": row["active"],
                    "events": [e["name"] for e in events],
                    "positions": len(positions),
                    "icon": number in icons,
                }
            )
        client.check()
    return {
        "stamp": stamp,
        "items": items,
        "hints": hints,
        "total": total,
        "matched": sum(len(row["events"]) for row in items),
        "warning_details": links["warning_details"],
    }, icons


_lock = Lock()


def _index(scope):
    if scope.get("offline"):
        raise error("offline_items_unavailable")
    root = Path(scope["client"])
    locale = scope.get("locale")
    if locale and (
        not isinstance(locale, str)
        or not re.fullmatch(r"[a-zA-Z]{2}_[a-zA-Z]{2}", locale)
    ):
        raise error(
            "audio_locale_invalid", requested=locale if isinstance(locale, str) else ""
        )
    with _lock:
        stamp = scope_stamp(Request(client=root, map=0, locale=locale))
        metadata = tuple(
            (p, identity(p.stat()))
            for base in (root, root / "LeagueClient")
            for p in sorted(
                (base / "Plugins/rcp-be-lol-game-data").glob("*-assets*.wad")
            )
            if p.name.partition("-")[0] in {"default", locale}
        )
        return _build(root, locale, stamp, metadata)


def list_items(scope):
    items, _ = _index(scope)
    return {**items, **warning_fields(items["warning_details"])}


def icon(data):
    image = _index(data)[1].get(data["id"])
    if not image:
        raise error("item_icon_missing", FileNotFoundError)
    return image
