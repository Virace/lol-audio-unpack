"""按本版声明的分类、主体和动作段提供浏览线索，不改写原名或播放关系。"""

import re
from functools import lru_cache
from typing import NamedTuple

from .search import search


class Hint(NamedTuple):
    tag: str
    detail: str = ""
    target: str = ""


_TFT = {
    "champs": "棋子",
    "arenaskin": "棋盘",
    "traits": "羁绊",
    "npc": "地图单位",
    "items": "装备",
    "mechanic": "赛季机制",
    "eventspm": "活动",
    "global": "对局",
}


def _interface(parts, category):
    if "voicechat" in category:
        return Hint("界面", "语音聊天")
    if "pings" in parts or "ping" in parts:
        return Hint("界面", "信号")
    if "attackfail" in parts:
        return Hint("界面", "攻击失败提示")
    return Hint("界面", "聊天" if "chat" in parts else "")


def _map(name, category):
    # HUD、播报、装备等包含 Attack/Kill 时，动作描述的是该系统的提示。
    category = category.casefold()
    parts = name.casefold().split("_")
    fields = category.split("_")
    system = fields[0]
    subject = parts[2] if len(parts) > 2 else ""
    if (
        "hud" in fields
        or "hud" in parts
        or subject == "ui"
        or parts[2:4] == ["tft", "ui"]
    ):
        return _interface(parts, category)
    if system == "announcer":
        return Hint("系统播报")
    if system == "items":
        return Hint("装备")
    if category.startswith("misc_emotes"):
        return Hint("表情")
    if system in {"mus", "music"} or parts[1:2] == ["mus"]:
        return Hint("音乐")
    if system == "env":
        return Hint("建筑" if "buildings" in category else "环境")
    if system == "npc":
        return Hint("小兵" if "minions" in category else "地图单位")
    if system == "mode":
        if fields[1:2] == ["tft"]:
            group = fields[2] if len(fields) > 2 else ""
            if re.fullmatch(r"set\d+", group) and len(fields) > 3:
                return Hint(_TFT.get(fields[3], "模式"), group.upper())
            return Hint(_TFT.get(group, "模式"))
        if subject == "augment" or "augment" in parts:
            return Hint("强化符文")
        if "ultimates" in fields:
            return Hint("终极技能")
        if subject == "env":
            return Hint("环境")
        return Hint("模式")
    if category == "misc_gameplay_sfx":
        if subject == "perks":
            return Hint("符文")
        if subject.startswith("summoner"):
            return Hint("召唤师技能")
        return Hint("对局")
    if category.startswith("misc_event"):
        return Hint("活动")
    if category == "misc_global_sfx" and subject == "practicedummy":
        return Hint("地图单位")
    return Hint("其他")


# 先匹配完整的动作段，再解释后面的对象。Chat 中引用的 Move、Attack 等仍然属于对话。
_ACTIONS = {
    "firstencounter": ("初遇", ""),
    "kill": ("击杀", ""),
    "killchampion": ("击杀", "英雄"),
    "attack": ("攻击", ""),
    "attackchampion": ("攻击", "英雄"),
    "assist": ("助攻", ""),
    "taunt": ("互动", "嘲讽"),
    "tauntresponse": ("互动", "回应嘲讽"),
    "joke": ("互动", "玩笑"),
    "jokeresponse": ("互动", "回应玩笑"),
    "joketauntresponse": ("互动", "回应玩笑或嘲讽"),
    "masteryresponse": ("互动", "回应熟练度"),
    "laugh": ("互动", "大笑"),
    "dance": ("互动", "跳舞"),
    "interaction": ("互动", ""),
    "recall": ("回城", ""),
    "respawn": ("复活", ""),
    "death": ("死亡", ""),
    "die": ("死亡", ""),
    "homeguard": ("移动", "家园卫士"),
    "firstmove": ("移动", "首次移动"),
    "moveorder": ("移动", "移动指令"),
    "move": ("移动", ""),
    "ping": ("信号", ""),
    "chat": ("对话", ""),
    "shop": ("商店", ""),
    "buyitem": ("装备", "购买"),
    "useitem": ("装备", "使用"),
    "spell": ("技能", ""),
    "levelup": ("升级", ""),
    "idle": ("待机", ""),
}
_DETAILS = {
    "击杀": {
        "Double": "双杀",
        "Triple": "三杀",
        "Quadra": "四杀",
        "Penta": "五杀",
        "First": "首次击杀",
        "Ace": "团灭",
    },
    "移动": {
        "Long": "长距离",
        "First": "首次移动",
        "Standard": "常规",
        "River": "河道",
        "Jungle": "野区",
        "RReady": "大招就绪",
    },
    "信号": {
        "AssistMe": "请求协助",
        "Danger": "危险",
        "EnemyMissing": "敌人消失",
        "OnMyWay": "正在路上",
        "Target": "目标",
    },
    "技能": {"RankUpGeneral": "技能升级"},
    "装备": {"GuardianAngelR": "守护天使"},
}


@lru_cache(maxsize=4096)
def classify(name, category, champion):
    if not champion:
        return _map(name, category)
    alias = re.escape(champion)
    match = re.match(
        rf"^(?:Play|Stop)_(?:vo|sfx)_{alias}(?:_?Skin\d+|_Base)?_(.+)$",
        name,
        re.IGNORECASE,
    )
    if not match:
        if name.casefold().startswith(("play_sfx_hud_", "stop_sfx_hud_")):
            return Hint("界面")
        if name.lower().startswith(("play_mus_", "stop_mus_", "mus_")):
            return Hint("音乐")
        return Hint("其他")
    body = match[1].removeprefix("Base_")
    if body.partition("_")[0].casefold() in {"hud", "ui"}:
        return Hint("界面")
    if body.casefold().startswith(champion.casefold()):
        for slot in "PQWER":
            if search([{"name": name}], champion, slot, {}):
                return Hint(slot)
        body = body[len(champion) :]
        # VO 后也可能是 AllyDeath 等动作。只有名单确认了英雄才能标成对话。
        if name.casefold().startswith("play_vo_") and (
            voice := re.fullmatch(r"VO([A-Za-z]+)_OnBuffCast", body)
        ):
            return Hint("其他", target=voice[1])
    if re.fullmatch(r"Idle(?:\d+|(?:In|Out)(?:[235]D)?)(?:_.*)?", body, re.IGNORECASE):
        return Hint("待机")
    # 只在本人动作开头接受 BasicAttackP1、BasicAttackTower 等复合词。
    attack = re.match(r"(?i:BasicAttack|CritAttack)(?=[A-Z0-9_]|$)", body)
    if attack:
        return Hint("攻击", "暴击" if attack[0].casefold() == "critattack" else "普攻")
    if re.match(r"(?:AttackP|RangedAttack\d*)(?:_|$)", body):
        return Hint("攻击")
    action = re.fullmatch(r"([A-Za-z]+)(?:[235]D(.*)|_.*)?", body)
    if not action or action[1].casefold() not in _ACTIONS:
        return Hint("其他")
    tag, detail = _ACTIONS[action[1].casefold()]
    token = (action[2] or "").split("_")[0]
    if not token or token == "General":
        return Hint(tag, detail or ("通用" if token else ""))
    if tag == "对话":
        return Hint(tag, target=token.removesuffix("Near").removesuffix("Far"))
    if token in _DETAILS.get(tag, {}):
        return Hint(tag, _DETAILS[tag][token])
    if tag == "移动" and (first := re.fullmatch(r"First(Ally|Enemy)(.+)", token)):
        return Hint(
            tag, "首次移动 · " + ("友方" if first[1] == "Ally" else "敌方"), first[2]
        )
    if tag == "技能" and re.match(r"^[PQWER](?=[A-Z0-9]|$)", token):
        return Hint(token[0], "技能升级" if token.endswith("RankOne") else "")
    if tag in {"初遇", "击杀", "攻击", "助攻", "互动", "复活", "移动"}:
        return Hint(tag, detail, token)
    return Hint(tag, detail)
