"""当前客户端内按身份核对的游戏专名。界面翻译不参与音频和来源选择。"""

import json
import re
from functools import cached_property

from .game_files import GamePath
from .resources import Client, identity

_OPTIONAL_ERRORS = (OSError, EOFError, ValueError, RuntimeError, KeyError, TypeError)


def name_stamps(root, locale):
    """仅使含专名的展示缓存失效，不改变播放位置和原件的凭据。"""
    if isinstance(root, GamePath):
        # 清单不可变。长寿命的展示缓存只留双清单身份，不能通过路径持有读取器。
        return ((str(root), root.stamp()),) if root.tree.has_metadata else ()
    stamps = []
    for base in (root, root / "LeagueClient"):
        folder = base / "Plugins/rcp-be-lol-game-data"
        for path in sorted(folder.glob("*-assets*.wad")):
            if path.name.partition("-")[0] in {"default", "zh_CN", "en_US", locale}:
                try:
                    stamps.append((path, identity(path.stat())))
                except OSError:
                    # 可选资料消失时不沿用原来的缓存。
                    stamps.append((path, None))
    return tuple(stamps)


def data_path(language, name):
    return f"plugins/rcp-be-lol-game-data/global/{language}/v1/{name}.json"


def read_json(archives, language, name):
    return json.loads(archives.unique(data_path(language, name)).read())


def map_modes(catalog):
    """同一地图可供多种模式使用，只采用唯一标为默认的那一项。"""
    try:
        groups = catalog.read("map-assets/map-assets")
    except FileNotFoundError, ValueError:
        return {}
    if not isinstance(groups, dict):
        return {}
    modes = {}
    for key, rows in groups.items():
        if not key.isdecimal() or not isinstance(rows, list):
            continue
        defaults = [
            r for r in rows if isinstance(r, dict) and r.get("isDefault") is True
        ]
        if len(defaults) == 1:
            modes[int(key)] = defaults[0]
    return modes


def unique_rows(rows):
    """同一张表内有重号时不猜测归属。"""
    indexed, seen = {}, set()
    for row in rows:
        if not isinstance(row, dict) or type(number := row.get("id")) is not int:
            continue
        if number in seen:
            indexed.pop(number, None)
        else:
            indexed[number] = row
            seen.add(number)
    return indexed


def matches(row, other, *keys):
    if not other or row["id"] != other.get("id"):
        return False
    if any(row.get(key) != other.get(key) for key in keys):
        return False
    a, b = row.get("contentId"), other.get("contentId")
    return not a or not b or str(a).casefold() == str(b).casefold()


def hero_text(row, source_locale, builds=None):
    """简中包用 description 存正式名。只有缺失资料语言的旧库沿用区服与文字判断。"""
    name, title = row.get("name") or "", row.get("description") or ""
    legacy = (
        source_locale is None
        and "publictencent" in (builds or {}).get("code", "")
        and re.search(r"[\u4e00-\u9fff]", name)
    )
    return (
        (title, name)
        if title and (source_locale == "zh_CN" or legacy)
        else (name, title)
    )


def label(name, title=None):
    if not isinstance(name, str) or not name.strip():
        return None
    item = {"name": name}
    if isinstance(title, str) and title.strip() and title != name:
        item["title"] = title
    return item


def spell_rows(data):
    """每个键位只取一条明确的声明。缺失或重号的键位不影响其他技能。"""
    rows = {}
    spells = data.get("spells")
    for spell in spells if isinstance(spells, list) else ():
        if not isinstance(spell, dict) or not isinstance(
            key := spell.get("spellKey"), str
        ):
            continue
        key = key.upper()
        rows[key] = spell if key not in rows else None
    if isinstance(passive := data.get("passive"), dict):
        rows["P"] = passive
    return {
        key: row
        for key, row in rows.items()
        if row and isinstance(row.get("name"), str) and row["name"].strip()
    }


def spell_names(rows, data=None):
    """同一英雄内按键位和客户端图标声明核对，原资料没列出的键位不补入。"""
    if data is None:
        return {key: row["name"] for key, row in rows.items()}
    return {
        key: spell["name"]
        for key, spell in spell_rows(data).items()
        if key in rows
        and spell.get("abilityIconPath") == rows[key].get("abilityIconPath")
    }


class NameTable:
    """资料按需读取，补充语言只在本次请求内共用已打开的包。"""

    def __init__(self, archives, language):
        self.archives = archives
        self.language = language
        self.rows = self.read("champion-summary")
        self.by_id = unique_rows(self.rows)

    def read(self, name):
        return read_json(self.archives, self.language, name)

    @property
    def locale(self):
        return "en_US" if self.language == "default" else self.language

    def hero_label(self, row):
        other = self.by_id.get(row["id"])
        if not matches(row, other, "alias"):
            return None
        return label(*hero_text(other, self.locale))

    @cached_property
    def map_rows(self):
        try:
            return unique_rows(self.read("maps"))
        except _OPTIONAL_ERRORS:
            return {}

    @cached_property
    def modes(self):
        try:
            return map_modes(self)
        except _OPTIONAL_ERRORS:
            return {}

    @cached_property
    def lines(self):
        try:
            return unique_rows(self.read("skinlines"))
        except _OPTIONAL_ERRORS:
            return {}

    @cached_property
    def item_rows(self):
        return unique_rows(self.read("items"))

    def optional_items(self):
        try:
            return self.item_rows
        except _OPTIONAL_ERRORS:
            return {}

    def translated_detail(self, row):
        if not self.hero_label(row):
            return None
        try:
            detail = self.read(f"champions/{row['id']}")
            if isinstance(detail, dict) and matches(row, detail, "alias"):
                return detail
        except _OPTIONAL_ERRORS:
            pass
        return None


class Supplement(NameTable):
    """补充包只提供文字，文件句柄和输入凭据与游戏音频分开。"""

    def read(self, name):
        data = super().read(name)
        self.archives.check()
        return data


def supplement(catalog, language):
    try:
        paths = sorted(catalog.folder.glob(f"{language}-assets*.wad"))
        if not paths:
            return None
        archives = Client(catalog.archives.stack)
        for path in paths:
            archives.add(path)
        other = Supplement(archives, language)
        if any(
            other.hero_label(row) for row in catalog.by_id.values() if row["id"] > 0
        ):
            return other
    except _OPTIONAL_ERRORS:
        # 附加翻译缺失或读取失败不应影响原始来源的正常使用。
        pass
    return None
