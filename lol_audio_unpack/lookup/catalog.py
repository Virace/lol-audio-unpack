"""本地客户端的英雄与皮肤名单。名单决定需要检查哪些声明。"""

import json
import re
from dataclasses import dataclass

from .resources import ChoiceRequired, Client


@dataclass(frozen=True)
class Skin:
    id: int
    name: str
    parent: int | None
    depth: int

    @property
    def number(self):
        return self.id % 1000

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
        if len(folders) != 1:
            raise ValueError(
                f"需要唯一的本地 rcp-be-lol-game-data 目录，找到 {folders}"
            )
        folder = folders[0]
        self.language = "default"
        if locale and not re.fullmatch(r"[a-zA-Z]{2}_[a-zA-Z]{2}", locale):
            raise ValueError(f"语言名称无效 {locale}")
        if locale and client.track(folder / f"{locale}-assets.wad"):
            self.language = locale
        archives = client.catalog = Client(client.stack)
        archives.stamps = client.stamps
        for path in sorted(folder.glob(f"{self.language}-assets*.wad")):
            archives.add(path)
        self.archives = archives
        self.heroes = []
        game = root / "Game/DATA/FINAL/Champions"
        for row in self.read("champion-summary"):
            alias = row["alias"]
            if not alias.isalnum() or row["id"] <= 0:
                continue
            if (game / f"{alias}.wad.client").is_file():
                self.heroes.append(
                    {k: row[k] for k in ("id", "alias", "name", "description")}
                )
        if not self.heroes:
            raise ValueError("本地名单没有匹配的英雄资源包")

    def read(self, name):
        path = f"plugins/rcp-be-lol-game-data/global/{self.language}/v1/{name}.json"
        entry = self.archives.unique(path)
        with entry.open() as stream:
            return json.load(stream)

    def search(self, keyword):
        word = keyword.casefold()
        return [
            h for h in self.heroes if any(word in str(v).casefold() for v in h.values())
        ]

    def find(self, name):
        matches = [h for h in self.heroes if name.casefold() == h["alias"].casefold()]
        if not matches:
            matches = [
                h
                for h in self.heroes
                if name.casefold() in {str(v).casefold() for v in h.values()}
            ]
        if len(matches) != 1:
            raise ChoiceRequired("champions", f"英雄名称无匹配或不唯一 {name}")
        return matches[0]

    def details(self, hero):
        data = self.read(f"champions/{hero['id']}")
        if data["id"] != hero["id"] or data["alias"].lower() != hero["alias"].lower():
            raise ValueError("英雄详情与名单不符")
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
            item = Skin(row["id"], row["name"], parent, depth)
            if not base <= item.id < base + 1000 or item.number in skins:
                raise ValueError(f"皮肤 ID 超出英雄范围或重复 {item.id}")
            skins[item.number] = item

        for skin in data["skins"]:
            if skin["id"] == base:
                add(skin, None, 0)
            else:
                add(skin, base, 1)
            for chroma in skin.get("chromas") or ():
                add(chroma, skin["id"], skins[skin["id"] % 1000].depth + 1)
        if 0 not in skins:
            raise ValueError("英雄详情中没有基础皮肤")
        return dict(sorted(skins.items()))
