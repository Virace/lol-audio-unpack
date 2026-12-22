"""在本版原名内筛选技能线索，不改写事件或参与哈希计算。"""

import json
from pathlib import Path

from lol_audio_event_semantics import skill_markers

from ..messages import error, message

SKILL_TERMS = json.loads(Path(__file__).with_name("skill_terms.json").read_bytes())
_SLOTS = {
    " ".join(name.split()).casefold(): slot
    for slot, names in SKILL_TERMS.items()
    for name in (slot, *names)
}


def search(events, champion, keyword, result, abilities=None):
    if not champion:
        raise error("ability_champion_required")
    # 常用词要完整命中。游戏资料中的技能名沿用忽略空格的匹配方式。
    word = " ".join(keyword.split()).casefold()
    slot = _SLOTS.get(word)
    if abilities:
        compact = word.replace(" ", "")
        matches = [
            key
            for key, name in abilities.items()
            if key in SKILL_TERMS and "".join(name.split()).casefold() == compact
        ]
        if len(matches) == 1:
            slot = matches[0]
    if not slot:
        result["search"] = {"status": "unknown", "hint": message("ability_unknown")}
        return []
    # 分类为 P 的事件未必带有技能段。检索只接受原名中的标记，保留声明顺序和重数。
    scope = {"kind": "champion", "alias": champion}
    markers = skill_markers(
        [
            {"raw_event_name": e["name"], "category": e["category"], "scope": scope}
            for e in events
        ]
    )
    hits = []
    for event, marker in zip(events, markers, strict=True):
        if not marker or marker["slot"][0] != slot:
            continue
        evidence = {
            "action": marker["action"],
            "kind": marker["kind"],
            "subject": marker["subject"]
            or marker["marker"].removesuffix(marker["slot"]),
            "marker": marker["marker"],
        }
        hits.append(dict(event, evidence=evidence))
    result["search"] = {"slot": slot, "status": "matched" if hits else "no_match"}
    if not hits:
        result["search"]["hint"] = message("ability_no_match")
    if abilities and slot in abilities:
        result["search"]["ability"] = abilities[slot]
    return hits
