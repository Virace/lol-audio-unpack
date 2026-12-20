"""本地客户端的英雄与皮肤名单。名单决定需要检查哪些声明。"""

import json
import re
from dataclasses import dataclass

from ..messages import error
from .labels import label
from .resources import ChoiceRequired, Client

CLASSIC = label("classic_rift")
_CLASSIC_EN = {label(key, "en").casefold() for key in ("classic", "classic_rift")}


def is_special_alias(name: str) -> bool:
    """只放行已知结构的内部名。实际身份须由本版名单和详情核实。"""
    return bool(re.fullmatch(r"jade_[a-z0-9]+", name, re.ASCII | re.IGNORECASE))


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


class Catalog:
    """只在本地游戏资料包查找名单，不将其加入游戏音频的候选来源。"""

    def __init__(self, client, root, locale):
        folders = [
            p / "Plugins/rcp-be-lol-game-data"
            for p in (root, root / "LeagueClient")
            if (p / "Plugins/rcp-be-lol-game-data").is_dir()
        ]
        if not folders:
            raise error("game_data_folder_missing")
        if len(folders) > 1:
            raise error("game_data_folder_ambiguous")
        folder = folders[0]
        self.language = "default"
        if locale and not re.fullmatch(r"[a-zA-Z]{2}_[a-zA-Z]{2}", locale):
            raise error("audio_locale_invalid", requested=locale)
        if locale and client.track(folder / f"{locale}-assets.wad"):
            self.language = locale
        archives = client.catalog = Client(client.stack)
        archives.stamps = client.stamps
        for path in sorted(folder.glob(f"{self.language}-assets*.wad")):
            archives.add(path)
        self.archives = archives
        self.heroes = []
        self._classic = []
        self._ordinary = {}
        game = root / "Game/DATA/FINAL/Champions"
        for row in self.read("champion-summary"):
            alias = row["alias"]
            if row["id"] <= 0:
                continue
            if is_special_alias(alias):
                self._classic.append(row)
            elif alias.isalnum() and (game / f"{alias}.wad.client").is_file():
                self._ordinary[row["id"]] = row
                self.heroes.append(self._summary(row))
        if not self.heroes:
            raise error("champion_archives_missing")

    @staticmethod
    def _summary(row):
        return {k: row[k] for k in ("id", "alias", "name", "description")}

    def _linked(self, row):
        # Jade_Wukong 实际使用 MonkeyKing.wad.client，不能用去前缀或 ID 偏移推断。
        detail = self.details(row)
        prime = self._ordinary.get(detail.get("relatedPrimeItemId"))
        if (
            prime is None
            or not prime.get("contentId")
            or detail.get("relatedPrimeContentId") != prime["contentId"]
            or not row.get("contentId")
            or detail.get("contentId") != row["contentId"]
        ):
            raise error("prime_champion_unverified", champion=row["alias"])
        return dict(
            self._summary(row),
            special=CLASSIC,
            prime_id=prime["id"],
            prime_alias=prime["alias"],
        )

    def read(self, name):
        path = f"plugins/rcp-be-lol-game-data/global/{self.language}/v1/{name}.json"
        entry = self.archives.unique(path)
        with entry.open() as stream:
            return json.load(stream)

    def search(self, keyword):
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
            try:
                results.append(self._linked(row))
            except FileNotFoundError, ValueError:
                # 缺资料或原英雄包的条目不加入可用名单，按别名点查仍报告原因。
                continue
        return results

    def find(self, name):
        # 两个模式可能共用显示名。只有精确内部名或编号才选择特殊英雄。
        if name.isdigit() or is_special_alias(name):
            special = [
                h
                for h in self._classic
                if name.casefold() in (h["alias"].casefold(), str(h["id"]))
            ]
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
        data = self.read(f"champions/{hero['id']}")
        if data["id"] != hero["id"] or data["alias"].lower() != hero["alias"].lower():
            raise error("champion_details_mismatch", champion=hero["alias"])
        return data

    def abilities(self, hero):
        data = self.details(hero)
        names = {s["spellKey"].upper(): s["name"] for s in data["spells"]}
        names["P"] = data["passive"]["name"]
        return names

    def skins(self, hero):
        data = self.details(hero)
        base = hero["id"] * 1000
        skins = {}

        def add(row, parent, depth):
            item = Skin(
                row["id"],
                row["name"],
                parent,
                depth,
                row.get("contentId"),
                row.get("relatedPrimeItemId"),
                row.get("relatedPrimeContentId"),
            )
            if not base <= item.id < base + 1000:
                raise error(
                    "skin_id_out_of_range", skin_id=item.id, champion=hero["alias"]
                )
            if item.number in skins:
                raise error("skin_id_duplicate", skin_id=item.id)
            skins[item.number] = item

        for skin in data["skins"]:
            if skin["id"] == base:
                add(skin, None, 0)
            else:
                add(skin, base, 1)
            for chroma in skin.get("chromas") or ():
                add(chroma, skin["id"], skins[skin["id"] % 1000].depth + 1)
        if 0 not in skins:
            raise error("base_skin_missing", champion=hero["alias"])
        return dict(sorted(skins.items()))
