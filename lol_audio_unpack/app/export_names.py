"""按同一来源选择导出所需的游戏名称，动作等通用文字仍由命名标签语言决定。"""

from ..lookup.labels import label
from ..lookup.name_tables import hero_text
from .catalog_labels import labels_for


class ExportNames:
    """一个对象的路径预览或交付。只记录实际用到的专名，重跑不受库后续补录影响。"""

    def __init__(
        self,
        options,
        result,
        *,
        prime=None,
        catalog=None,
        for_library=False,
        merge=False,
    ):
        self.options = options
        self.result = result
        self.prime = prime
        self.catalog = catalog
        self.for_library = for_library
        self.snapshot = dict(options.layout_names or {})
        # 合并经典模式时用普通英雄名并多一级目录。新记录不依赖页面提交的对象标题。
        self.merged_classic = "prime" in self.snapshot if self.snapshot else bool(prime)
        self.group_classic = merge and options.organized and not self.snapshot
        self.fallback = False
        self.loaded = None

    def _labels(self):
        if self.options.offline:
            return self.result.get("scope") or {}
        if self.loaded is None:
            self.loaded = labels_for(
                self.options,
                self.result.get("locale"),
                for_library=self.for_library,
                name_language=self.options.name_language,
                catalog=self.catalog,
            )
        return self.loaded

    def _title(self, localized, original, english=None):
        language = self.options.name_language
        if language == "audio":
            source = self._labels().get("name_locales", {}).get("source")
            audio = self.result.get("locale")
            if (
                source
                and audio
                and source != audio
                and not (source.startswith("en_") and audio.startswith("en_"))
            ):
                self.fallback = True
            return original
        translated = localized.get(language, {}).get("name")
        if not translated and language == "en":
            # 较早的自动库只保存了英雄的英文补充。
            translated = english
        if not translated:
            self.fallback = True
        return translated or original

    def hero(self):
        key = "prime" if self.merged_classic else "hero"
        if key in self.snapshot:
            return self.snapshot[key]
        labels = self._labels()
        # 仅在本版资料或库内已有普通英雄名称时合并。历史重跑保留首次实际目录。
        if self.group_classic and labels.get("prime"):
            self.merged_classic = True
            key = "prime"
        hero = (
            (labels.get("prime") or self.prime)
            if self.merged_classic
            else labels.get("hero") or self.result.get("champion") or {}
        )
        language = self.options.naming_language
        original, _ = hero_text(
            hero,
            labels.get("name_locales", {}).get("source")
            or self.result.get("metadata_locale"),
            self.result.get("versions"),
        )
        original = (
            original
            or self.options.champion
            or labels.get("champion")
            or label("champion", language)
        )
        title = self._title(hero.get("localized", {}), original, hero.get("name_en"))
        if hero.get("special"):
            title += " · " + label("classic", language)
        self.snapshot[key] = title
        return title

    def skin(self, number):
        key = str(number)
        if key not in self.snapshot:
            labels = self._labels()
            original = labels.get("skin_names", {}).get(key)
            self.snapshot[key] = self._title(
                labels.get("skin_localized", {}).get(key, {}),
                original or f"{label('skin', self.options.naming_language)} {number}",
            )
        return self.snapshot[key]

    def map_title(self, number):
        language = self.options.naming_language
        if number == 0:
            return label("common_map", language)
        if "map" not in self.snapshot:
            labels = self._labels()
            self.snapshot["map"] = self._title(
                labels.get("map_localized", {}),
                labels.get("map_name") or f"{label('map_number', language)} {number}",
            )
        return self.snapshot["map"]
