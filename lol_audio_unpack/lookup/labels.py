"""按本版声明的分类、主体和动作段提供浏览线索，不改写原名或播放关系。"""

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

import lol_audio_event_semantics as semantics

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


class Hint(NamedTuple):
    tag: str
    group: str
    detail: str = ""
    target: str = ""
    slot: str = ""


@lru_cache(maxsize=4096)
def classify(name: str, category: str, champion: str | None) -> Hint:
    """只缓存声明本身的线索。英雄与主款仍由每次查询的客户端名单核实。"""
    row = semantics.parse(
        {
            "raw_event_name": name,
            "category": category,
            "scope": {"kind": "champion", "alias": champion}
            if champion
            else {"kind": "map"},
        }
    )
    if row["excluded"] == "tft" and not champion:
        return _tft_map(name, category)
    return Hint(row["tag"], row["group"], row["detail"], row["target"], row["slot"])


def _map_hint(tag: str, detail: str = "") -> Hint:
    # 云顶专属标签在公共分组里属于 other，工作台和离线库都需保留原来的模式分组。
    if tag in {"unit", "arena", "trait", "set_mechanic"}:
        return Hint(tag, "mode", detail)
    return Hint(tag, semantics.group_id(tag, False), detail)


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
        return _map_hint("interface", "voice_chat")
    if "pings" in parts or "ping" in parts:
        return _map_hint("interface", "ping")
    if "attackfail" in parts:
        return _map_hint("interface", "attack_failed")
    return _map_hint("interface", "chat" if "chat" in parts else "")


def _tft_map(name, category):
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
        return _map_hint("announcer")
    if system == "items":
        return _map_hint("item")
    if category.startswith("misc_emotes"):
        return _map_hint("emote")
    if system in {"mus", "music"} or parts[1:2] == ["mus"]:
        return _map_hint("music")
    if system == "env":
        return _map_hint("building" if "buildings" in category else "environment")
    if system == "npc":
        return _map_hint("minion" if "minions" in category else "map_unit")
    if system == "mode":
        if fields[1:2] == ["tft"]:
            group = fields[2] if len(fields) > 2 else ""
            if re.fullmatch(r"set\d+", group) and len(fields) > 3:
                return _map_hint(_TFT.get(fields[3], "mode"), group.upper())
            return _map_hint(_TFT.get(group, "mode"))
        if subject == "augment" or "augment" in parts:
            return _map_hint("augment")
        if "ultimates" in fields:
            return _map_hint("ultimate_ability")
        if subject == "env":
            return _map_hint("environment")
        return _map_hint("mode")
    if category == "misc_gameplay_sfx":
        if subject == "perks":
            return _map_hint("rune")
        if subject.startswith("summoner"):
            return _map_hint("summoner_spell")
        return _map_hint("match")
    if category.startswith("misc_event"):
        return _map_hint("event")
    if category == "misc_global_sfx" and subject == "practicedummy":
        return _map_hint("map_unit")
    return _map_hint("other")
