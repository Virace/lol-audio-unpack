"""GAME 清单没有大厅资料。名单来自成对的 WAD，皮肤序号来自主包的 BIN 目录。"""

from contextlib import ExitStack
from dataclasses import dataclass

from ..messages import error
from .labels import label
from .ownership import skin_entries
from .resources import ChoiceRequired, Client, check_archive, open_archive


@dataclass(frozen=True, slots=True)
class _GameSkin:
    """只保留已验证的序号，不推测完整皮肤 ID 和炫彩所属主款。"""

    number: int
    id = parent = None

    @property
    def depth(self):
        return 0 if self.number == 0 else 1

    def describe(self):
        name = f"{label('skin')} {self.number}" if self.number else label("base_skin")
        return {"skin": self.number, "name": name}


class GameCatalog:
    """只在选中的英雄需要皮肤名单时才打开主包，并在当前查询内复用序号。"""

    language = locale = None
    name_stamps = ()

    def __init__(self, client, root, locale, *, include_missing=False):
        self.archives = Client(client.stack)
        self.name_locales = {"source": None}
        self.map_rows = {}
        self.modes = {}
        self._client = client
        self._include_missing = include_missing
        self._skins = {}
        self._packages = {}
        self.heroes = []
        folder = root / "Game/DATA/FINAL/Champions"
        for path in folder.glob("*.wad.client"):
            alias = path.name.removesuffix(".wad.client")
            if include_missing and locale:
                # 当前配音只剩一侧时仍可核实内部名，名单和预检另报缺包。
                alias = alias.removesuffix(f".{locale}")
            # TFTChampion 是占位包，原皮没有英雄音频声明。
            if (
                not alias.isascii()
                or not alias.isalnum()
                or alias == "TFTChampion"
                or alias in self._packages
            ):
                continue
            if not path.is_file() or (
                not include_missing
                and not (folder / f"{alias}.{locale}.wad.client").is_file()
            ):
                continue
            self._packages[alias] = folder / f"{alias}.wad.client"
            self.heroes.append({"alias": alias, "name": alias})

    def search(self, keyword):
        word = keyword.casefold()
        return [h for h in self.heroes if word in h["alias"].casefold()]

    def find(self, name):
        matches = [h for h in self.heroes if h["alias"].casefold() == name.casefold()]
        if not matches:
            raise ChoiceRequired("champions", "champion_not_found", requested=name)
        if len(matches) > 1:
            raise ChoiceRequired(
                "champions",
                "champion_ambiguous",
                requested=name,
                available=[h["alias"] for h in matches],
            )
        return matches[0]

    def skins(self, hero, *, client=None):
        alias = hero["alias"]
        if alias not in self._skins:
            package = self._packages[alias]
            with ExitStack() as stack:
                wad = (client or self._client).files.get(package)
                if wad is None:
                    # 单次查询由调用方核对来源并统计读取量。跨目标的名单不长期保留主包。
                    index = client or Client(stack)
                    if self._include_missing:
                        check_archive(package)
                        open_archive(index, package)
                    else:
                        index.add(package)
                    wad = index.files[package]
                skins = {n: _GameSkin(n) for n, _ in skin_entries([wad], alias)}
            if 0 not in skins:
                raise error("base_skin_missing", champion=alias)
            self._skins[alias] = skins
        return self._skins[alias]

    def localized_details(self, hero):
        return {"skins": self.localized_skins(hero, self.skins(hero)), "abilities": {}}

    def localized_skins(self, hero, skins):
        return [skin.describe() for skin in skins.values()]

    def with_english(self, hero):
        return hero

    def hero_names(self, hero):
        return {}

    def map_names(self, number):
        return {}

    def abilities(self, hero):
        return {}
