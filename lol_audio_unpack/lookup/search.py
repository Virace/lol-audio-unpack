"""在本版原名内筛选技能线索，不改写事件或参与哈希计算。"""

import json
import re
from functools import lru_cache
from pathlib import Path

from ..messages import error, message

SKILL_TERMS = json.loads(Path(__file__).with_name("skill_terms.json").read_bytes())
_SLOTS = {
    " ".join(name.split()).casefold(): slot
    for slot, names in SKILL_TERMS.items()
    for name in (slot, *names)
}


@lru_cache(maxsize=256)
def _skill_pattern(champion):
    # 主体可省略，技能段必须仍以当前英雄名开头。FizzPiercingStrike 的 P 属于单词。
    alias = rf"(?i:{re.escape(champion)})"
    return re.compile(
        rf"^(?P<action>Play|Stop)_(?P<kind>vo|sfx)_"
        rf"(?:(?P<subject>{alias}(?:Skin[0-9]+)?)_)?"
        rf"(?P<marker>{alias}(?P<slot>Passive|[PQWER]))(?=[A-Z0-9_]|$)"
    )


def skill_marker(name, champion):
    """返回原名中的技能段及主体，兼容 Annie_AnnieQ 和 AnnieQ 两种写法。"""
    return _skill_pattern(champion).match(name)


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
    hits = []
    for event in events:
        match = skill_marker(event["name"], champion)
        if match and match["slot"][0] == slot:
            evidence = match.groupdict()
            token = evidence.pop("slot")
            if not evidence["subject"]:
                evidence["subject"] = evidence["marker"].removesuffix(token)
            hits.append(dict(event, evidence=evidence))
    result["search"] = {"slot": slot, "status": "matched" if hits else "no_match"}
    if not hits:
        result["search"]["hint"] = message("ability_no_match")
    if abilities and slot in abilities:
        result["search"]["ability"] = abilities[slot]
    return hits
