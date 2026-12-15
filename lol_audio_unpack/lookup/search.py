"""在本版原名内筛选技能线索，不改写事件或参与哈希计算。"""

import re

SLOTS = {"大招": "R", "终极技能": "R", "被动": "P", "被动技能": "P", "passive": "P"}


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
    # 限定事件主体和其后的技能标记。FizzPiercingStrike 的 P 属于单词。
    alias = re.escape(champion)
    token = "(?:Passive|P)" if slot == "P" else slot
    pattern = re.compile(
        rf"^(?P<action>Play|Stop)_(?P<kind>vo|sfx)_(?P<subject>(?i:{alias})(?:Skin[0-9]+)?)_"
        rf"(?P<marker>(?i:{alias}){token})(?=[A-Z0-9_]|$)"
    )
    hits = []
    for event in events:
        if match := pattern.match(event["name"]):
            hits.append(dict(event, evidence=match.groupdict()))
    result["search"] = {"slot": slot, "status": "matched" if hits else "no_match"}
    if abilities and slot in abilities:
        result["search"]["ability"] = abilities[slot]
    return hits
