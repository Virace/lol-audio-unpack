"""在本版原名内筛选技能线索，不改写事件或参与哈希计算。"""

import re
from functools import lru_cache

SLOTS = {"大招": "R", "终极技能": "R", "被动": "P", "被动技能": "P", "passive": "P"}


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
        raise ValueError("技能查找需要英雄范围，其他来源请用 --events")
    word = re.sub(r"\s+", "", keyword).casefold()
    slot = SLOTS.get(word)
    if re.fullmatch("[qwerp](技能)?", word):
        slot = word[0].upper()
    if abilities:
        matches = [
            key
            for key, name in abilities.items()
            if key in {"Q", "W", "E", "R", "P"}
            and re.sub(r"\s+", "", name).casefold() == word
        ]
        if len(matches) == 1:
            slot = matches[0]
    if not slot:
        result["search"] = {"status": "unknown"}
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
    if abilities and slot in abilities:
        result["search"]["ability"] = abilities[slot]
    return hits
