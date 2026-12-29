"""客户端资料中的英雄与皮肤名单。名单决定需要检查哪些声明。"""

import re
from collections import Counter
from dataclasses import dataclass
from functools import cached_property

from ..failures import stop_reason
from ..messages import error, known_error_code
from .game_files import GamePath
from .labels import label
from .name_tables import (
    NameTable,
    data_path,
    matches,
    name_stamps,
    spell_names,
    spell_rows,
    supplement,
)
from .name_tables import label as name_label
from .ownership import skin_entries
from .resources import ChoiceRequired, Client, open_archive, remember_archive_error

CLASSIC = label("classic_rift")
_CLASSIC_EN = {label(key, "en").casefold() for key in ("classic", "classic_rift")}


def is_special_alias(name: str) -> bool:
    """只放行已知结构的内部名。实际身份须由本版名单和详情核实。"""
    return bool(re.fullmatch(r"jade_[a-z0-9]+", name, re.ASCII | re.IGNORECASE))


def _data_folders(root):
    for base in (root, root / "LeagueClient"):
        folder = base / "Plugins/rcp-be-lol-game-data"
        if folder.is_dir():
            yield folder


def has_metadata(root) -> bool:
    """只在来源明确缺少资料时使用精简名单。已提供但损坏的 LCU 不能被忽略。"""
    if isinstance(root, GamePath):
        return root.tree.has_metadata
    return any(
        path.is_file()
        for folder in _data_folders(root)
        for path in folder.glob("*-assets*.wad")
    )


@dataclass(frozen=True)
class Skin:
    id: int
    name: str
    parent: int | None
    depth: int
    content_id: str | None = None
    prime_id: int | None = None
    prime_content_id: str | None = None

    @property
    def number(self):
        return self.id % 1000

    def matches(self, other):
        return (
            self.id == other.id
            and self.parent == other.parent
            and (
                not self.content_id
                or not other.content_id
                or str(self.content_id).casefold() == str(other.content_id).casefold()
            )
        )

    def linked_skin(self, ordinary):
        """同时核对所属英雄下的完整皮肤 ID 和内容 ID，允许多款关联同一款。"""
        if type(self.prime_id) is not int or not self.prime_content_id:
            return None
        parent = ordinary.get(self.prime_id % 1000)
        if (
            parent
            and parent.id == self.prime_id
            and parent.content_id == self.prime_content_id
        ):
            return parent.number
        return None

    def describe(self):
        return {
            "id": self.id,
            "skin": self.number,
            "name": self.name,
            "parent": self.parent,
        }


class Catalog(NameTable):
    """从资料包查找名单，不将其加入对局音频的候选来源。"""

    @classmethod
    def for_source(cls, client, root, locale, *, include_missing=False):
        """整批任务需要同版名单保留缺包英雄，单 GAME 与精简安装按现有包列举。"""
        if (include_missing or isinstance(root, GamePath)) and not has_metadata(root):
            from .game_catalog import GameCatalog

            return GameCatalog(client, root, locale, include_missing=include_missing)
        return cls(client, root, locale, include_missing=include_missing)

    def __init__(self, client, root, locale, *, include_missing=False):
        folders = list(_data_folders(root))
        if not folders:
            raise error("game_data_folder_missing")
        if len(folders) > 1:
            raise error("game_data_folder_ambiguous")
        self.folder = folder = folders[0]
        self.root = root
        language = "default"
        if locale and not re.fullmatch(r"[a-zA-Z]{2}_[a-zA-Z]{2}", locale):
            raise error("audio_locale_invalid", requested=locale)
        if locale and client.track(folder / f"{locale}-assets.wad"):
            language = locale
        archives = client.catalog = Client(client.stack)
        archives.stamps = client.stamps
        self._metadata_errors = {}
        for path in sorted(folder.glob(f"{language}-assets*.wad")):
            if not include_missing:
                archives.add(path)
                continue
            try:
                open_archive(archives, path)
            except (OSError, EOFError, ValueError) as exc:
                if not remember_archive_error(
                    archives, path, exc, self._metadata_errors
                ):
                    raise
        super().__init__(archives, language)
        # 大厅可复用已核实的坏卷，后续打开的其他语言包不参与资料缺项判断。
        self.lobby_errors = self._metadata_errors.copy()
        self._supplements = {}
        self._skins = {} if include_missing else None
        self._last_detail = None
        self.heroes = []
        self._classic = []
        self._links = {}
        self._ordinary = {}
        self._installed = set()
        # 在筛选安装包之前核对整张名单。没有对应 WAD 的另一条记录也会造成歧义。
        self._aliases = Counter(
            row["alias"].casefold() for row in self.rows if row["id"] > 0
        )
        self._index_heroes(root, locale, include_missing)

    def read(self, name):
        """分卷损坏时仍从可用包查找。必需的名单或详情缺失时保留原始路径。"""
        try:
            return super().read(name)
        except FileNotFoundError as exc:
            if (
                not self._metadata_errors
                or known_error_code(exc) != "wad_entry_missing"
            ):
                raise
            path = data_path(self.language, name)
            if len(self._metadata_errors) > 1:
                # 无法核实该条目在哪一卷，不猜一个包归责。
                raise error(
                    "wad_entry_missing",
                    FileNotFoundError,
                    path=path,
                    unreadable_archives=[p.name for p in self._metadata_errors],
                ) from exc
            archive, code = next(iter(self._metadata_errors.items()))
            raise error(code, archive=archive.name, path=path) from exc

    def _index_heroes(self, root, locale, include_missing):
        game = root / "Game/DATA/FINAL/Champions"
        for row in self.rows:
            alias = row["alias"]
            if row["id"] <= 0:
                continue
            if is_special_alias(alias):
                self._classic.append(row)
            elif alias.isalnum():
                if not include_missing and not (game / f"{alias}.wad.client").is_file():
                    continue
                if (
                    not include_missing
                    and isinstance(root, GamePath)
                    and locale
                    and not (game / f"{alias}.{locale}.wad.client").is_file()
                ):
                    continue
                # 名单冲突时仍能按已安装的包查声明，向按需查询报告未核实的经典别名。
                self._installed.add(alias)
                if not self._unique(row):
                    continue
                self._ordinary[row["id"]] = row
                self.heroes.append(self._summary(row))
        if not self.heroes:
            raise error("champion_archives_missing")

    def _unique(self, row):
        return (
            self.by_id.get(row["id"]) is row
            and self._aliases[row["alias"].casefold()] == 1
        )

    @staticmethod
    def _summary(row):
        # 10.11 的名单只有 name，保留原文，不用其他版本补齐名称或称号。
        summary = {k: row[k] for k in ("id", "alias", "name")}
        if "description" in row:
            summary["description"] = row["description"]
        return summary

    def prefetch_classic(self, aliases):
        """只预读本次要核实的经典详情。缺件、歧义及身份校验仍由逐项读取处理。"""
        if not isinstance(self.root, GamePath) or not self._classic:
            return
        selected = {alias.casefold() for alias in aliases if is_special_alias(alias)}
        if len(selected) < 2:
            return
        self.archives.prefetch(
            data_path(self.language, f"champions/{row['id']}")
            for row in self._classic
            if row["alias"].casefold() in selected
            and row["id"] not in self._links
            and self._unique(row)
        )

    def _classic_candidates(self, client, champion, check):
        if champion is None:
            yield from self._classic
            return
        if champion not in self._installed:
            raise error("champion_not_found", requested=champion)
        if not self._classic:
            return
        path = self.root / "Game/DATA/FINAL/Champions" / f"{champion}.wad.client"
        client.add(path)
        # 与交付使用相同的声明路径。目录只缩小候选，所属关系仍须读详情核实。
        archives = (client.files[path],)
        for row in self._classic:
            check()
            if next(skin_entries(archives, row["alias"]), None):
                yield row

    def classic_champions(self, client, champion, check):
        """仅在明确查询时读取经典名单。单个普通英雄只查其 WAD 中有声明的款式。"""
        rows = list(self._classic_candidates(client, champion, check))
        self.prefetch_classic(row["alias"] for row in rows)
        results, missing = [], {}
        for row in rows:
            check()
            linked = self._available_link(row)
            if linked and (champion is None or linked["prime_alias"] == champion):
                results.append(linked)
            else:
                alias = row["alias"]
                missing.setdefault(alias.casefold(), alias)
        return results, list(missing.values())

    def _available_link(self, row, unverified=None):
        """名单可跳过缺件或冲突，点查保留原始错误。网络中断不能当成缺项。"""
        try:
            return self._linked(row)
        except (FileNotFoundError, EOFError, ValueError, KeyError, TypeError) as exc:
            if known_error_code(exc) == "unavailable" or stop_reason(exc):
                raise
            if unverified is not None:
                unverified.append((self._summary(row), exc))
            return None

    def _linked(self, row):
        # Jade_Wukong 实际使用 MonkeyKing.wad.client，不能用去前缀或 ID 偏移推断。
        if not self._unique(row):
            raise error("prime_champion_unverified", champion=row["alias"])
        if cached := self._links.get(row["id"]):
            return cached.copy()
        detail = self.details(row)
        prime_id = detail.get("relatedPrimeItemId")
        prime = self._ordinary.get(prime_id) if type(prime_id) is int else None
        if (
            prime is None
            or not prime.get("contentId")
            or detail.get("relatedPrimeContentId") != prime["contentId"]
            or not row.get("contentId")
            or detail.get("contentId") != row["contentId"]
        ):
            raise error("prime_champion_unverified", champion=row["alias"])
        linked = dict(
            self._summary(row),
            special=CLASSIC,
            prime_id=prime["id"],
            prime_alias=prime["alias"],
        )
        # 批量排序、命名与交付共用这份名单，只保存本次已核实的关联。
        self._links[row["id"]] = linked.copy()
        return linked

    @cached_property
    def name_stamps(self):
        return name_stamps(self.root, self.language)

    def _table(self, language):
        if language == self.language:
            return self
        if language not in self._supplements:
            self._supplements[language] = supplement(self, language)
        return self._supplements[language]

    @property
    def default_table(self):
        return self._table("default")

    @property
    def name_tables(self):
        tables = {}
        if chinese := self._table("zh_CN"):
            tables["zh"] = chinese
        if self.locale.startswith("en_"):
            tables["en"] = self
        elif english := self.default_table or self._table("en_US"):
            tables["en"] = english
        return tables

    @property
    def name_locales(self):
        return {
            "source": self.locale,
            **{lang: table.locale for lang, table in self.name_tables.items()},
        }

    def hero_names(self, hero):
        row = self.by_id.get(hero["id"])
        if not matches(hero, row, "alias"):
            return {}
        return {
            lang: text
            for lang, table in self.name_tables.items()
            if (text := table.hero_label(row))
        }

    def map_names(self, number):
        row = self.map_rows.get(number)
        names = {}
        if row:
            for lang, table in self.name_tables.items():
                if not matches(row, other := table.map_rows.get(number), "mapStringId"):
                    continue
                mode = table.modes.get(number, {})
                if text := name_label(other.get("name"), mode.get("gameModeName")):
                    names[lang] = text
        return names

    def with_english(self, hero):
        """只给展示和入库的副本补可用译名，并保留旧版使用的英文字段。"""
        result = dict(hero, localized=self.hero_names(hero))
        english = result["localized"].get("en", {})
        for source, field in (("name", "name_en"), ("title", "title_en")):
            if value := english.get(source):
                result[field] = value
        return result

    def search(self, keyword, *, unverified=None):
        word = keyword.casefold()

        def matches(row):
            return any(word in str(v).casefold() for v in row.values())

        results = [hero for hero in self.heroes if matches(hero)]
        # 只有命中关键词的经典英雄才需要读详情以核实共用包。
        for row in self._classic:
            if (
                word not in CLASSIC
                and word not in _CLASSIC_EN
                and not matches(self._summary(row))
            ):
                continue
            if linked := self._available_link(row, unverified):
                results.append(linked)
        return results

    def find(self, name):
        # 两个模式可能共用显示名。只有精确内部名或编号才选择特殊英雄。
        if name.isdigit() or is_special_alias(name):
            special = [
                h
                for h in self._classic
                if name.casefold() in (h["alias"].casefold(), str(h["id"]))
            ]
            if len(special) > 1:
                raise error("prime_champion_unverified", champion=name)
            if len(special) == 1:
                return self._linked(special[0])
        matches = [h for h in self.heroes if name.casefold() == h["alias"].casefold()]
        if not matches:
            matches = [
                h
                for h in self.heroes
                if name.casefold() in {str(v).casefold() for v in h.values()}
            ]
        if not matches:
            raise ChoiceRequired("champions", "champion_not_found", requested=name)
        if len(matches) > 1:
            raise ChoiceRequired(
                "champions",
                "champion_ambiguous",
                requested=name,
                available=[row["alias"] for row in matches],
            )
        return matches[0]

    def details(self, hero):
        # 经典关联、皮肤与技能可连续取同一份详情。仅在本次名单中保留最近一份核实结果。
        if matches(hero, self._last_detail, "alias"):
            return self._last_detail
        data = self.read(f"champions/{hero['id']}")
        if (
            not isinstance(data, dict)
            or type(data.get("id")) is not int
            or data["id"] != hero["id"]
            or not isinstance(data.get("alias"), str)
            or data["alias"].lower() != hero["alias"].lower()
        ):
            raise error("champion_details_mismatch", champion=hero["alias"])
        if self._skins is not None:
            self._last_detail = data
        return data

    def abilities(self, hero):
        return spell_names(spell_rows(self.details(hero)))

    def skins(self, hero):
        # 预检和处理共享同一来源的已核实名单，不在跨请求的全局缓存保存游戏资料。
        if self._skins is None:
            return self.skin_details(hero)[0]
        key = hero["id"], hero["alias"]
        if key not in self._skins:
            try:
                self._skins[key] = self.skin_details(hero)[0]
            except (KeyError, TypeError, AttributeError) as exc:
                raise error(
                    "champion_details_mismatch", champion=hero["alias"]
                ) from exc
        return self._skins[key]

    def skin_details(self, hero):
        """返回已核实的序号映射，以及带原画声明的主款和阶段资料。"""
        return self._skin_details(self.details(hero))

    @staticmethod
    def _skin_details(data, *, translation=False):
        base = data["id"] * 1000
        skins = {}
        rows = []

        def add(row, parent, depth):
            item = Skin(
                row["id"],
                row.get("name", "") if translation else row["name"],
                parent,
                depth,
                row.get("contentId"),
                row.get("relatedPrimeItemId"),
                row.get("relatedPrimeContentId"),
            )
            if not base <= item.id < base + 1000:
                raise error(
                    "skin_id_out_of_range", skin_id=item.id, champion=data["alias"]
                )
            if item.number in skins:
                raise error("skin_id_duplicate", skin_id=item.id)
            skins[item.number] = item
            return item

        for row in data["skins"]:
            skin = add(row, None, 0) if row["id"] == base else add(row, base, 1)
            rows.append(row)
            for chroma in row.get("chromas") or ():
                add(chroma, skin.id, skin.depth + 1)
            quest = row.get("questSkinInfo") or {}
            for index, tier in enumerate(quest.get("tiers") or ()):
                # 首阶段可能复用主款的完整 ID。保留主款的内容 ID 和关联资料。
                if index == 0 and matches(row, tier):
                    continue
                add(tier, skin.id, skin.depth + 1)
                rows.append(tier)
        if 0 not in skins:
            raise error("base_skin_missing", champion=data["alias"])
        return dict(sorted(skins.items())), rows

    def _other_details(self, hero):
        row = self.by_id.get(hero["id"])
        if not matches(hero, row, "alias"):
            return
        for lang, table in self.name_tables.items():
            if table is self:
                yield lang, None
            elif detail := table.translated_detail(row):
                yield lang, detail

    def _localized(self, hero, skins, spells=None):
        """皮肤按完整 ID 和父级核对，译文只加到描述上，不改变原始皮肤声明。"""
        result = {n: dict(skin.describe(), localized={}) for n, skin in skins.items()}
        abilities = {}
        for lang, data in self._other_details(hero):
            if spells is not None:
                abilities[lang] = spell_names(spells, data)
            try:
                other = (
                    self._skin_details(data, translation=True)[0]
                    if data is not None
                    else skins
                )
            except ValueError, KeyError, TypeError, AttributeError:
                continue
            for n, skin in skins.items():
                if (
                    (alt := other.get(n))
                    and skin.matches(alt)
                    and (text := name_label(alt.name))
                ):
                    result[n]["localized"][lang] = text
        return list(result.values()), abilities

    def localized_skins(self, hero, skins):
        return self._localized(hero, skins)[0]

    def localized_details(self, hero):
        data = self.details(hero)
        skins, _ = self._skin_details(data)
        spells = spell_rows(data)
        rows, names = self._localized(hero, skins, spells)
        return {
            "skins": rows,
            "abilities": spell_names(spells),
            "ability_names": names,
        }
