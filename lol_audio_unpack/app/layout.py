"""从实际媒体位置和本次声明规划独立文件，目录名不能改变选择范围。"""

import re
from collections import defaultdict
from pathlib import Path

from ..lookup.labels import classify, label
from ..messages import error
from .library import encode, fingerprint
from .manifest import link_events

_INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_DEVICE = re.compile(
    r"(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[0-9¹²³])", re.IGNORECASE
)


def media_kind(location):
    """按容器或大厅的实际类型归类。音乐目录也可能位于 SFX 下。"""
    if location.get("type") in ("VO", "SFX", "MUS"):
        return location["type"]
    parts = location["path"].replace("\\", "/").upper().split("/")
    # 地图常用 MUS_Map11，英雄也会在 SFX 目录中声明 Sona_Skin06_MUS_audio。
    if parts[-1].startswith("MUS_") or "_MUS_AUDIO" in parts[-1]:
        return "MUS"
    for kind in ("VO", "SFX"):
        if kind in parts[:-1] or f"_{kind}_AUDIO" in parts[-1]:
            return kind
    return "other"


def original_format(location):
    return "ogg" if location["path"].lower().endswith(".ogg") else "wem"


def _reserved(name):
    return _DEVICE.fullmatch(name.partition(".")[0].rstrip())


def _filename(name):
    """用户指定的名字只能是单个文件名，扩展名按实际交付格式确定。"""
    stem = re.sub(r"\.(?:wem|ogg|wav)$", "", name, flags=re.IGNORECASE)
    if (
        not stem.strip()
        or stem.endswith((" ", "."))
        or _INVALID.search(stem)
        or _reserved(stem)
        or len(stem.encode("utf-16-le")) > 502
    ):
        raise error("export_filename_invalid")
    return stem


def _event_folder(name, category, used):
    # 路径分隔符、设备名、截断和大小写折叠均可能令不同声明落到同一目录。
    safe = _INVALID.sub("_", name)[:96].rstrip(". ")
    if not safe or _reserved(safe):
        safe = "_" + safe
    if safe != name or safe.casefold() in used:
        safe += "-" + fingerprint(encode([name, category]))[:16]
    if safe.casefold() in used:
        raise error("export_event_collision", event=name)
    used.add(safe.casefold())
    return safe


def _event_groups(options, pairs, relations, unlinked):
    if options.offline:
        # 从库重跑时按位置精确选取，命名仍受当时所选的皮肤声明限制。
        skins = set(options.layout_skin_ids or options.skin_ids)
        events = [
            row
            for row in relations
            if (options.event is None or row["name"] == options.event)
            and (not skins or "skins" not in row or not skins.isdisjoint(row["skins"]))
        ]
    else:
        events = link_events(relations or (), pairs)
    if options.include_version is not None:
        # 同一位置可能关联多个事件。完整查询与库内重跑不保证相同的声明顺序。
        events.sort(key=lambda row: (row["name"], row["category"]))
    folders = {}
    used = {unlinked.casefold()}
    links = defaultdict(dict)
    for event in events:
        key = event["name"], event["category"]
        if key not in folders:
            folders[key] = _event_folder(*key, used)
        for pair in event["targets"]:
            links[tuple(pair)][folders[key]] = key
    return links


def _part(text, limit=64):
    value = _INVALID.sub("_", str(text)).strip(" .")
    if not value or _reserved(value):
        value = "_" + value
    return (
        value
        if len(value) <= limit
        else value[: limit - 9] + "-" + fingerprint(value.encode())[:8]
    )


def patch_version(version):
    """仅缩短纯数字游戏版本，保留无法识别的构建标签。"""
    return re.sub(r"^(\d+\.\d+)(?:\.\d+)+$", r"\1", version)


def version_folder(options, result):
    """只有主动分版交付时才按版本隔开成品，命令行保留原整理规则。"""
    enabled = options.include_version
    if not (options.organized if enabled is None else enabled):
        return None
    builds = result.get("versions", {})
    version = (
        builds.get("content")
        or builds.get("code")
        or label("local_version", options.naming_language)
    ).split("+")[0]
    return _part(patch_version(version) if options.ignore_revision else version)


def _hero_title(options, result, labels, prime):
    hero = prime or labels.get("hero") or result.get("champion") or {}
    title = (
        hero.get("name")
        or options.champion
        or labels.get("champion")
        or label("champion", options.naming_language)
    )
    if (
        "publictencent" in result.get("versions", {}).get("code", "")
        and hero.get("description")
        and re.search(r"[\u4e00-\u9fff]", title)
    ):
        title = hero["description"]
    if hero.get("special"):
        return title + " · " + label("classic", options.naming_language)
    return title


def _folder(options, result, labels, location, prime):
    language = options.naming_language
    folder = Path(_part(result.get("locale") or label("generic", language)))
    map_id = options.map if options.map is not None else labels.get("map")
    if map_id is not None:
        title = (
            label("common_map", language)
            if map_id == 0
            else labels.get("map_name") or f"{label('map_number', language)} {map_id}"
        )
        folder = folder / label("map", language) / _part(title)
    else:
        title = _hero_title(options, result, labels, prime)
        skins = location.get("skins") or options.skin_ids
        if options.offline and options.layout_skin_ids:
            # 同一位置可能后来又被其他皮肤引用，重跑只按当时选中的归属命名。
            skins = set(skins).intersection(options.layout_skin_ids)
            skins = sorted(skins) or options.layout_skin_ids
        if location.get("lobby"):
            skin = label("lobby", language)
        elif len(skins) == 1:
            number = skins[0]
            if number:
                skin = (
                    labels.get("skin_names", {}).get(str(number))
                    or f"{label('skin', language)} {number}"
                )
            else:
                skin = label("base_skin", language)
        else:
            skin = label("shared_audio", language)
        folder /= _part(title)
        if prime:
            folder /= label("classic_rift", language)
        folder /= _part(skin)
    return folder


def _description(location, events, preferred, champion, language):
    # 旧媒体库可能保留了中文标题。大厅类别是稳定的来源事实，不能按标题猜类别。
    if location.get("lobby") in ("choose", "ban", "sfx"):
        return label(location["lobby"], language)
    if location.get("title"):
        return location["title"]
    pair = next((p for p in events if p[0] == preferred), None) or next(
        iter(events), None
    )
    if not pair:
        return Path(location["path"]).stem.removesuffix("_audio")
    name, category = pair
    tag, detail, _ = classify(name, category, champion)
    if tag in ("Q", "W", "E", "R"):
        action = f"{tag} {label('ability', language)}"
    elif tag == "P":
        action = label("passive", language)
    elif tag == "other":
        kind = media_kind(location)
        action = label("sound" if kind == "other" else kind, language)
    elif detail and tag in ("attack", "interaction"):
        action = ""
    else:
        action = label(tag, language)
    return " · ".join(filter(None, (action, label(detail, language), name)))


def _stem(options, result, labels, number, location, events, *, multiple):
    source = location["source"]
    stem = str(number)
    if location.get("lobby") in ("choose", "ban", "sfx"):
        stem += "-" + location["lobby"]
    if multiple:
        stem += "-" + fingerprint(source.encode())[:16]
    if not options.descriptive:
        return stem
    champion = (
        (result.get("champion") or {}).get("prime_alias")
        or (labels.get("hero") or {}).get("prime_alias")
        or options.champion
        or labels.get("champion")
    )
    preferred = (options.preferred_events or {}).get((number, source))
    title = _description(
        location, events.values(), preferred, champion, options.naming_language
    )
    if location.get("lobby") and location.get("title"):
        if options.prefix_lobby and not options.organized:
            title = f"{_hero_title(options, result, labels, None)} · {title}"
        return _part(title)
    return _part(title, 80) + " - " + stem


def needs_source_suffix(options, locations, number):
    """只入库部分来源或后来补齐其他来源时，重跑仍用原任务的判断。"""
    if options.layout_multiple_ids is not None:
        return number in options.layout_multiple_ids
    return len(locations[number]) > 1


def destinations(
    options, locations, pairs, relations, retry_files, result=None, *, prime=None
):
    """在写入前核对全部相对路径。重试只接受从原范围重新推导出的文件。"""
    result = result or {}
    custom = None
    if options.filename is not None:
        if len(pairs) != 1:
            raise error("export_single_position_required")
        custom = _filename(options.filename)
    unlinked = label("unlinked_events", options.naming_language)
    links = (
        _event_groups(options, pairs, relations, unlinked)
        if options.group_event or options.descriptive
        else {}
    )
    labels = result.get("scope") or {}
    if options.organized:
        from .automatic import labels_for

        labels = labels or labels_for(options, result.get("locale"))
    pending = set(retry_files) if retry_files is not None else None
    # 当时完全缺失的媒体尚无文件名，恢复后仅为原先选定的位置和格式规划文件。
    unresolved = {(n, src) for n, src, path in pending or () if not path}
    if unresolved:
        pending = {key for key in pending if key[2]}
    version = version_folder(options, result)
    paths = {}
    for number, clip in pairs:
        if type(number) is not int or not 0 <= number <= 0xFFFFFFFF:
            raise error("export_media_id_invalid")
        location = clip.location
        source = location["source"]
        raw = original_format(location)
        formats = (
            (raw, "wav")
            if options.format == "both"
            else ("wav" if options.format == "wav" else raw,)
        )
        parent = (
            _folder(options, result, labels, location, prime)
            if options.organized
            else Path()
        )
        if version:
            parent /= version
        if options.group_type:
            parent /= media_kind(location)
        events = links.get((number, source), {})
        stem = custom or _stem(
            options,
            result,
            labels,
            number,
            location,
            events,
            multiple=needs_source_suffix(options, locations, number),
        )
        groups = (events or {unlinked: None}) if options.group_event else {"": None}
        for folder, event in groups.items():
            for fmt in formats:
                path = parent / folder / f"{stem}.{fmt}"
                if path in paths:
                    raise error(
                        "export_media_collision", media_id=number, source=source
                    )
                if pending is not None and (number, source) not in unresolved:
                    key = number, source, path.as_posix()
                    if key not in pending:
                        continue
                    pending.remove(key)
                paths[path] = number, clip, event[0] if event else None
    if pending or (retry_files is not None and not paths):
        raise error("export_retry_mismatch")
    return paths
