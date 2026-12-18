"""将事件名中的对象线索关联到当前客户端名单，不据此推断实际触发条件。"""

import re

from ..lookup.catalog import Catalog
from ..lookup.labels import classify
from .sources import hero_entry

# 仅解释完整标记，尤其不能把英雄名中的一部分当作系列或阵营。
_GROUPS = {
    "皮肤系列": {
        "AnimaSquad": "幻灵战队",
        "Primordian": "海魔人",
        "StarGuardian": "星之守护者",
        "Project": "源计划",
        "KDA": "K/DA",
        "TrueDamage": "真实伤害",
        "Heartsteel": "心之钢",
        "HighNoon": "西部魔影",
        "Coven": "魔女",
        "DarkStar": "暗星",
        "SpiritBlossom": "灵魂莲华",
    },
    "地区与族群": {
        "Void": "虚空",
        "Targon": "巨神峰",
        "Noxus": "诺克萨斯",
        "Demacia": "德玛西亚",
        "Ionia": "艾欧尼亚",
        "Shurima": "恕瑞玛",
        "ShadowIsles": "暗影岛",
        "Bilgewater": "比尔吉沃特",
        "Zaun": "祖安",
        "Piltover": "皮尔特沃夫",
        "Freljord": "弗雷尔卓德",
        "Ixtal": "以绪塔尔",
        "Yordle": "约德尔人",
        "Darkin": "暗裔",
        "Ascended": "飞升者",
        "Vastaya": "瓦斯塔亚",
    },
    "野怪与建筑": {
        "Baron": "纳什男爵",
        "Dragon": "巨龙",
        "ElderDragon": "远古巨龙",
        "RiftHerald": "峡谷先锋",
        "Herald": "峡谷先锋",
        "Turret": "防御塔",
        "Gromp": "魔沼蛙",
        "RiftScuttler": "河道迅捷蟹",
    },
}
_TOKENS = {
    k.casefold(): (group, value)
    for group, items in _GROUPS.items()
    for k, value in items.items()
}
_ALIASES = {"mundo": "drmundo", "wukong": "monkeyking"}


CHAMPION_GROUPS = {
    "战斗": ("攻击", "击杀", "助攻"),
    "技能": ("P", "Q", "W", "E", "R", "技能"),
    "互动": ("初遇", "对话", "互动"),
    "行动": ("移动", "待机", "回城", "死亡", "复活"),
    "对局": ("商店", "装备", "信号", "升级", "界面"),
    "音乐": ("音乐",),
}
MAP_GROUPS = {
    "界面与提示": ("界面", "系统播报", "表情"),
    "玩法": ("装备", "符文", "召唤师技能", "强化符文", "终极技能"),
    "场景": ("环境", "建筑", "小兵", "地图单位", "音乐"),
    "模式": ("棋子", "棋盘", "羁绊", "赛季机制", "活动", "对局", "模式"),
}


def _related_heroes(token, heroes):
    """仅在已知对象段中拆分完整姓名。遇到多种拆法就放弃，不推断各自角色。"""
    if not heroes or not token.isascii() or not token.isalpha():
        return ()
    # ThreshWithSennaNear 的 With、Near 只用来定界。
    pair = re.fullmatch(r"([A-Za-z]+)With([A-Za-z]+)(?:Near|Far)", token)
    if pair:
        return tuple(k for k in (pair[1].casefold(), pair[2].casefold()) if k in heroes)

    # 只延伸已确认的前缀，每个位置最多保留两种拆法，足以判定歧义。
    text = token.casefold()
    paths = {0: [()]}
    for start in range(len(text)):
        if start not in paths:
            continue
        for key in heroes:
            if not text.startswith(key, start):
                continue
            end = start + len(key)
            stops = [end]
            if text.startswith("or", end) and end + 2 < len(text):
                stops.append(end + 2)
            for stop in stops:
                choices = paths.setdefault(stop, [])
                choices.extend((*p, key) for p in paths[start][: 2 - len(choices)])
    matches = paths.get(len(text), [])
    return matches[0] if len(matches) == 1 else ()


def _names(catalog, builds, tokens):
    heroes = {row["alias"].casefold(): row for row in catalog.heroes} if catalog else {}
    skins, lines = {}, None
    for token in tokens:
        key = token.casefold()
        if key in _TOKENS:
            group, label = _TOKENS[key]
            yield token, {"kind": group, "name": label}
            continue
        match = re.fullmatch(r"([a-z0-9]+?)(?:skin([0-9]+))?", key)
        if not match:
            continue
        alias, number = match.groups()
        hero = heroes.get(_ALIASES.get(alias, alias))
        if not hero:
            if number is None:
                for key in dict.fromkeys(_related_heroes(token, heroes)):
                    display = hero_entry(heroes[key], builds)
                    yield (
                        token,
                        {
                            "kind": "英雄",
                            "name": display["name"],
                            "title": display["title"],
                        },
                    )
            continue
        display = hero_entry(hero, builds)
        info = {"kind": "英雄", "name": display["name"], "title": display["title"]}
        if number is not None:
            # 只读原名点到的英雄详情。缺失或历史编号保留原名，不套用当前原皮。
            if alias not in skins:
                try:
                    skins[alias] = {s["id"]: s for s in catalog.details(hero)["skins"]}
                except ValueError, KeyError, OSError, EOFError:
                    skins[alias] = {}
            skin = skins[alias].get(hero["id"] * 1000 + int(number))
            if not skin:
                continue
            if lines is None:
                try:
                    lines = {s["id"]: s["name"] for s in catalog.read("skinlines")}
                except ValueError, KeyError, OSError, EOFError:
                    lines = {}
            info.update(
                kind="特定皮肤",
                name=skin["name"],
                hero=display["name"],
                number=int(number),
                series=[
                    lines[l["id"]]
                    for l in skin.get("skinLines") or ()
                    if l.get("id") in lines
                ],
            )
        yield token, info


def annotate(events, champion, args, client, catalog, builds):
    pending = {}
    for event in events:
        hint = classify(event["name"], event["category"], champion)
        event["tag"] = hint.tag
        if hint.tag in ("Q", "W", "E", "R", "P"):
            event["slot"] = hint.tag
        if hint.detail:
            event["detail"] = hint.detail
        if hint.target:
            pending.setdefault(hint.target, []).append(event)
    if pending and catalog is None:
        try:
            catalog = Catalog(client, args.client.resolve(), args.locale)
        except ValueError, KeyError, OSError, EOFError:
            # 精简客户端可能没有名单。动作、原名和音频仍可使用。
            catalog = None
    if pending:
        for token, subject in _names(catalog, builds, pending):
            for event in pending[token]:
                if event["tag"] == "其他":
                    if subject["kind"] != "英雄":
                        continue
                    event["tag"] = "对话"
                event.setdefault("subjects", []).append(subject)
    groups = CHAMPION_GROUPS if champion else MAP_GROUPS
    parents = {tag: group for group, tags in groups.items() for tag in tags}
    for event in events:
        event["group"] = parents.get(event["tag"], "其他")
