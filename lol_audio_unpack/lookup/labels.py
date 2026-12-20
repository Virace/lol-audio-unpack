"""按本版声明的分类、主体和动作段提供浏览线索，不改写原名或播放关系。"""

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

from .search import skill_marker

# 自动导出和历史重试也依赖这里的中英文命名。调整显示用词前应核对已有相对路径。
LABELS = json.loads(Path(__file__).with_name("labels.json").read_bytes())
# 旧版的“音乐”是事件标签，不能据此把音效当作 MUS 媒体；“地图”也不指编号前缀。
_LEGACY = {
    texts["zh"]: key
    for key, texts in LABELS.items()
    if key not in {"MUS", "map_number"}
}


def label_id(value: str) -> str:
    """还原已知的旧中文标签，不改写其他值或游戏专名。"""
    return _LEGACY.get(value, value)


def label(value: str, language: str = "zh") -> str:
    """按稳定标识或旧标签取显示名。没有词条时保留原值，例如 SET 编号。"""
    texts = LABELS.get(label_id(value))
    if not texts:
        return value
    return texts.get(language) or texts.get("zh") or texts.get("en") or value


_CHAMPION_GROUPS = {
    "combat": ("attack", "kill", "assist"),
    "ability": ("P", "Q", "W", "E", "R", "ability"),
    "interaction": ("first_encounter", "dialogue", "interaction"),
    "action": ("movement", "idle", "recall", "death", "respawn"),
    "match": ("shop", "item", "ping", "level_up", "interface"),
    "music": ("music",),
}
_MAP_GROUPS = {
    "ui_alerts": ("interface", "announcer", "emote"),
    "gameplay": ("item", "rune", "summoner_spell", "augment", "ultimate_ability"),
    "scene": ("environment", "building", "minion", "map_unit", "music"),
    "mode": ("unit", "arena", "trait", "set_mechanic", "event", "match", "mode"),
}


def _parents(groups):
    return {tag: group for group, tags in groups.items() for tag in tags}


_CHAMPION_PARENT = _parents(_CHAMPION_GROUPS)
_MAP_PARENT = _parents(_MAP_GROUPS)


def group_id(tag: str, champion: str | None) -> str:
    """同一标签在英雄和地图中可归入不同分组，目录与离线库共用此规则。"""
    parents = _CHAMPION_PARENT if champion else _MAP_PARENT
    return parents.get(label_id(tag), "other")


class Hint(NamedTuple):
    tag: str
    detail: str = ""
    target: str = ""


_TFT = {
    "champs": "unit",
    "arenaskin": "arena",
    "traits": "trait",
    "npc": "map_unit",
    "items": "item",
    "mechanic": "set_mechanic",
    "eventspm": "event",
    "global": "match",
}


def _interface(parts, category):
    if "voicechat" in category:
        return Hint("interface", "voice_chat")
    if "pings" in parts or "ping" in parts:
        return Hint("interface", "ping")
    if "attackfail" in parts:
        return Hint("interface", "attack_failed")
    return Hint("interface", "chat" if "chat" in parts else "")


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
        return Hint("announcer")
    if system == "items":
        return Hint("item")
    if category.startswith("misc_emotes"):
        return Hint("emote")
    if system in {"mus", "music"} or parts[1:2] == ["mus"]:
        return Hint("music")
    if system == "env":
        return Hint("building" if "buildings" in category else "environment")
    if system == "npc":
        return Hint("minion" if "minions" in category else "map_unit")
    if system == "mode":
        if fields[1:2] == ["tft"]:
            group = fields[2] if len(fields) > 2 else ""
            if re.fullmatch(r"set\d+", group) and len(fields) > 3:
                return Hint(_TFT.get(fields[3], "mode"), group.upper())
            return Hint(_TFT.get(group, "mode"))
        if subject == "augment" or "augment" in parts:
            return Hint("augment")
        if "ultimates" in fields:
            return Hint("ultimate_ability")
        if subject == "env":
            return Hint("environment")
        return Hint("mode")
    if category == "misc_gameplay_sfx":
        if subject == "perks":
            return Hint("rune")
        if subject.startswith("summoner"):
            return Hint("summoner_spell")
        return Hint("match")
    if category.startswith("misc_event"):
        return Hint("event")
    if category == "misc_global_sfx" and subject == "practicedummy":
        return Hint("map_unit")
    return Hint("other")


# 先匹配完整的动作段，再解释后面的对象。Chat 中引用的 Move、Attack 等仍然属于对话。
_ACTIONS = {
    "firstencounter": ("first_encounter", ""),
    "kill": ("kill", ""),
    "killchampion": ("kill", "champion"),
    "attack": ("attack", ""),
    "attackchampion": ("attack", "champion"),
    "assist": ("assist", ""),
    "taunt": ("interaction", "taunt"),
    "tauntresponse": ("interaction", "taunt_response"),
    "joke": ("interaction", "joke"),
    "jokeresponse": ("interaction", "joke_response"),
    "joketauntresponse": ("interaction", "joke_taunt_response"),
    "masteryresponse": ("interaction", "mastery_response"),
    "laugh": ("interaction", "laugh"),
    "dance": ("interaction", "dance"),
    "interaction": ("interaction", ""),
    "recall": ("recall", ""),
    "respawn": ("respawn", ""),
    "death": ("death", ""),
    "die": ("death", ""),
    "homeguard": ("movement", "homeguard"),
    "firstmove": ("movement", "first_move"),
    "moveorder": ("movement", "move_order"),
    "move": ("movement", ""),
    "ping": ("ping", ""),
    "chat": ("dialogue", ""),
    "shop": ("shop", ""),
    "buyitem": ("item", "buy"),
    "useitem": ("item", "use"),
    "spell": ("ability", ""),
    "levelup": ("level_up", ""),
    "idle": ("idle", ""),
}
_DETAILS = {
    "kill": {
        "Double": "double_kill",
        "Triple": "triple_kill",
        "Quadra": "quadra_kill",
        "Penta": "penta_kill",
        "First": "first_kill",
        "Ace": "ace",
    },
    "movement": {
        "Long": "long_distance",
        "First": "first_move",
        "Standard": "standard",
        "River": "river",
        "Jungle": "jungle",
        "RReady": "ultimate_ready",
    },
    "ping": {
        "AssistMe": "assist_me",
        "Danger": "danger",
        "EnemyMissing": "enemy_missing",
        "OnMyWay": "on_my_way",
        "Target": "target",
    },
    "ability": {"RankUpGeneral": "ability_rank_up"},
    "item": {"GuardianAngelR": "guardian_angel"},
}


@lru_cache(maxsize=4096)
def classify(name, category, champion):
    if not champion:
        return _map(name, category)
    if skill := skill_marker(name, champion):
        return Hint(skill["slot"][0])
    alias = re.escape(champion)
    match = re.match(
        rf"^(?:Play|Stop)_(?:vo|sfx)_{alias}(?:_?Skin\d+|_Base)?_(.+)$",
        name,
        re.IGNORECASE,
    )
    if not match:
        if name.casefold().startswith(("play_sfx_hud_", "stop_sfx_hud_")):
            return Hint("interface")
        if name.lower().startswith(("play_mus_", "stop_mus_", "mus_")):
            return Hint("music")
        return Hint("other")
    body = match[1].removeprefix("Base_")
    if body.partition("_")[0].casefold() in {"hud", "ui"}:
        return Hint("interface")
    if body.casefold().startswith(champion.casefold()):
        body = body[len(champion) :]
        # VO 后也可能是 AllyDeath 等动作。只有名单确认了英雄才能标成对话。
        if name.casefold().startswith("play_vo_") and (
            voice := re.fullmatch(r"VO([A-Za-z]+)_OnBuffCast", body)
        ):
            return Hint("other", target=voice[1])
    if re.fullmatch(r"Idle(?:\d+|(?:In|Out)(?:[235]D)?)(?:_.*)?", body, re.IGNORECASE):
        return Hint("idle")
    # 只在本人动作开头接受 BasicAttackP1、BasicAttackTower 等复合词。
    attack = re.match(r"(?i:BasicAttack|CritAttack)(?=[A-Z0-9_]|$)", body)
    if attack:
        return Hint(
            "attack",
            "critical_strike"
            if attack[0].casefold() == "critattack"
            else "basic_attack",
        )
    if re.match(r"(?:AttackP|RangedAttack\d*)(?:_|$)", body):
        return Hint("attack")
    action = re.fullmatch(r"([A-Za-z]+)(?:[235]D(.*)|_.*)?", body)
    if not action or action[1].casefold() not in _ACTIONS:
        return Hint("other")
    tag, detail = _ACTIONS[action[1].casefold()]
    token = (action[2] or "").split("_")[0]
    if not token or token == "General":
        return Hint(tag, detail or ("generic" if token else ""))
    if tag == "dialogue":
        return Hint(tag, target=token.removesuffix("Near").removesuffix("Far"))
    if token in _DETAILS.get(tag, {}):
        return Hint(tag, _DETAILS[tag][token])
    if tag == "movement" and (first := re.fullmatch(r"First(Ally|Enemy)(.+)", token)):
        return Hint(
            tag,
            "first_move_ally" if first[1] == "Ally" else "first_move_enemy",
            first[2],
        )
    if tag == "ability" and re.match(r"^[PQWER](?=[A-Z0-9]|$)", token):
        return Hint(token[0], "ability_rank_up" if token.endswith("RankOne") else "")
    if tag in {
        "first_encounter",
        "kill",
        "attack",
        "assist",
        "interaction",
        "respawn",
        "movement",
    }:
        return Hint(tag, detail, token)
    return Hint(tag, detail)
