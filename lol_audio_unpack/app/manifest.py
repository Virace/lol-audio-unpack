"""固定基线与增量媒体库共用的选择范围、位置和事件记录。"""

from pathlib import Path


def target_name(scope):
    return scope["champion"] or ("bank" if "bank" in scope else f"map-{scope['map']}")


def scope_of(options, result):
    scope = {
        "champion": options.champion.lower() if options.champion else None,
        "skin": options.skin,
        "map": options.map,
        "locale": result["locale"],
        "category": options.category,
        "event": options.event,
        "ids": sorted(options.select_ids),
        "source": options.source,
    }
    if options.lobby:
        scope["lobby"] = True
    if options.champion is None and options.map is None:
        scope["bank"] = options.client.name
    if "skin_ids" in result:
        scope.update(skin=None, skins=result["skin_ids"])
        if options.all_skins:
            scope["all_skins"] = True
    return scope


def record_of(number, clip):
    record = dict(clip.location, id=number)
    if "wad" in record:
        record["wad"] = Path(record["wad"]).name
    return record


def link_events(relations, pairs):
    """只给实际选择的位置附加关系。未选媒体不进入离线可用列表。"""
    paths = {}
    for number, clip in pairs:
        paths.setdefault(number, []).append(clip.location)
    events = []
    for row, allowed in relations:
        targets = [
            (number, location["source"])
            for number, banks in allowed.items()
            for location in paths.get(number, ())
            if location["path"] in banks
            and ("skins" not in row or row["skins"][0] in location["skins"])
        ]
        events.append(dict(row, targets=targets))
    return events
