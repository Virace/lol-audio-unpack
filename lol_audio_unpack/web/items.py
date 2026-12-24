"""用当前客户端的装备资料解释 Common 中已有播放位置的装备事件。"""

import re
from collections import defaultdict
from contextlib import ExitStack
from pathlib import Path
from threading import Lock

from ..app import Request
from ..app.portraits import IMAGE_LIMIT, image_reference, read_image
from ..lookup.catalog import Catalog
from ..lookup.game_files import GamePath
from ..lookup.name_tables import label, matches, name_stamps
from ..lookup.resources import Client
from ..messages import error, error_fields
from .browse import browse, scope_stamp
from .cache import Recent
from .manifest_sessions import manifest_root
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


def _image(catalog, path, remote):
    if not remote:
        return read_image(catalog, path, ".png")
    # CDN 名单只核实图标位置，实际请求某一行的图标时再读取正文。
    if not (reference := image_reference(path, ".png")):
        return None
    try:
        entry = catalog.archives.unique(reference[0])
    except FileNotFoundError:
        return None
    return path if 0 < entry.record.size <= IMAGE_LIMIT else None


def _localized(row, tables):
    names = {}
    for lang, items in tables.items():
        other = items.get(row["id"])
        if matches(row, other, "iconPath") and (text := label(other.get("name"))):
            names[lang] = text
    return names


def _build(root, scope, stamp):
    links = browse(scope, relations=True)
    if links["stamp"] != stamp:
        raise error("source_changed")
    with ExitStack() as stack:
        client = Client(stack)
        catalog = Catalog(client, root, scope["locale"])
        local = catalog.item_rows
        assets = catalog.default_table
        default = assets.optional_items() if assets else {}
        tables = {
            lang: table.optional_items() for lang, table in catalog.name_tables.items()
        }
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
                and (
                    image := _image(assets, row["iconPath"], isinstance(root, GamePath))
                )
            ):
                icons[number] = image
            positions = {tuple(t) for e in events for t in e["targets"]}
            bucket = hints if uncertain else items
            bucket.append(
                {
                    "id": number,
                    "name": row["name"],
                    "localized": _localized(row, tables),
                    "english": default.get(number, {}).get("name", ""),
                    "active": row["active"],
                    "events": [e["name"] for e in events],
                    "positions": len(positions),
                    "icon": number in icons,
                }
            )
        if assets:
            assets.archives.check()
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
_recent = Recent(1)


def _index(scope):
    source = manifest_root(scope)
    if source and not source.tree.has_metadata:
        stamp = scope_stamp(Request(client=source, map=0, locale=scope["locale"]))
        return {
            "stamp": stamp,
            "items": [],
            "hints": [],
            "total": 0,
            "matched": 0,
            "warning_details": [error_fields(error("manifest_items_missing"))],
        }, {}
    if scope.get("offline"):
        raise error("offline_items_unavailable")
    root = source or Path(scope["client"])
    locale = scope.get("locale")
    if locale and (
        not isinstance(locale, str)
        or not re.fullmatch(r"[a-zA-Z]{2}_[a-zA-Z]{2}", locale)
    ):
        raise error(
            "audio_locale_invalid", requested=locale if isinstance(locale, str) else ""
        )
    request = Request(client=root, map=0, locale=locale, category="ITEMS_Global")
    stamp = scope_stamp(request)
    key = (str(root), locale, stamp, name_stamps(root, locale))
    fields = ("source_ref", "source_stamp") if source else ("client",)
    query = {k: scope[k] for k in fields}
    query.update(locale=locale, map=0, category=request.category)
    with _lock:
        if (found := _recent.get(key)) is None:
            found = _build(root, query, stamp)
            _recent.put(key, found)
        return found


def list_items(scope):
    items, _ = _index(scope)
    return {**items, **warning_fields(items["warning_details"])}


def icon(data):
    image = _index(data)[1].get(data["id"])
    if isinstance(image, str):
        with ExitStack() as stack:
            catalog = Catalog(Client(stack), manifest_root(data), None)
            image = read_image(catalog, image, ".png")
    if not image:
        raise error("item_icon_missing", FileNotFoundError)
    return image
