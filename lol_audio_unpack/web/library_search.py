"""只用离线记录解释检索条件。常用词和标签与页面及命令行同源。"""

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

from ..lookup.labels import LABELS, classify, group_id, label
from ..lookup.search import SKILL_TERMS

_TERMS = json.loads(Path(__file__).with_name("search_terms.json").read_bytes())
_HERO_WORDS = json.loads(Path(__file__).with_name("hero_keywords.json").read_bytes())


def target_words(name, title, scope, prime):
    """经典目标优先采用该版本入库时核实的原英雄。别名只补充检索词。"""
    alias = (prime or scope["champion"] or "").casefold()
    key = _HERO_WORDS["classic"].get(alias, alias)
    hero = scope.get("hero") or {}
    return " ".join(
        [
            name,
            title,
            hero.get("name", ""),
            hero.get("description", ""),
            _HERO_WORDS["keywords"].get(key, ""),
            *_TERMS["heroes"].get(key, ()),
            "classic" if prime else "",
            f"map {scope['map']}" if scope["map"] is not None else "",
        ]
    ).casefold()


class Word(NamedTuple):
    kind: str
    value: str

    def matches(self, identifiers, text):
        if self.kind == "text":
            return self.value in text
        if self.kind == "saved":
            return any(key in identifiers for key in _TERMS["saved"][self.value])
        if self.value in _TERMS["related"]:
            return any(key in identifiers for key in _TERMS["related"][self.value])
        return self.value in identifiers


def _vocabulary():
    words = {}
    for table, kind in (("tags", "label"), ("media", "type")):
        for key, names in _TERMS[table].items():
            for term in (*LABELS[key].values(), *names):
                words[term.casefold()] = Word(kind, key)
            if kind == "type":
                words[key.casefold()] = Word(kind, key)
    for slot, names in SKILL_TERMS.items():
        for term in (slot, *names):
            # 终极魔典也有“终极技能”事件。明确写出 R 的查询只匹配英雄技能槽。
            if slot == "R" and not term.startswith("R"):
                words[term.casefold()] = Word("label", "ultimate_ability")
            else:
                words[term.casefold()] = Word("slot", slot)
    for term in _TERMS["saved"]:
        words[term.casefold()] = Word("saved", term)
    return words


_WORDS = _vocabulary()


def _pattern(word):
    # 连写中文可拆成多个条件，英文单词和编号内部绝不拆技能键。
    return (
        (r"(?<![a-z0-9])" if word[0].isascii() else "")
        + re.escape(word)
        + (r"(?![a-z0-9])" if word[-1].isascii() else "")
    )


_TOKENS = re.compile(
    r"(?<!\S)\S*_\S*|"
    + "|".join(_pattern(k) for k in sorted(_WORDS, key=len, reverse=True))
)


class Search(NamedTuple):
    media_id: int | None
    types: frozenset[str]
    words: tuple[Word, ...]

    def remaining(self, version, names):
        """只有普通词能按版本和对象名扣除，不能从英雄名中匹配技能键。"""
        return tuple(
            word
            for word in self.words
            if word.kind != "text"
            or (word.value not in version and word.value not in names)
        )


def parse_search(query: str) -> Search | None:
    """编号先于分词，原名不拆。每次请求只需解析一次，查完不另存原始输入。"""
    query = re.sub(r"[\s+＋]+", " ", query.casefold()).strip()
    if not query:
        return None
    media_id = re.fullmatch(r"(\d{1,10})", query) or re.search(
        r"(?<!\S)id[:：]\s*(\d{1,10})(?!\S)", query
    )
    if media_id:
        query = (query[: media_id.start()] + query[media_id.end() :]).strip()
    words = []
    start = 0
    for match in _TOKENS.finditer(query):
        words.extend(
            Word("text", word) for word in query[start : match.start()].split()
        )
        words.append(_WORDS.get(match[0]) or Word("text", match[0]))
        start = match.end()
    words.extend(Word("text", word) for word in query[start:].split())
    return Search(
        int(media_id[1]) if media_id else None,
        frozenset(word.value for word in words if word.kind == "type"),
        tuple(word for word in words if word.kind != "type"),
    )


class Event(NamedTuple):
    group: str
    tag: str
    detail: str
    text: str

    def matches(self, word):
        return word.matches((self.group, self.tag, self.detail), self.text)

    def caption(self, category):
        # 保留旧收藏的标题格式。页面能按 group、tag 和 detail 重新显示另一种语言。
        title = {"P": "被动技能", "R": "R 技能 · 大招", "other": category}.get(
            self.tag,
            self.tag + " 技能" if self.tag in ("Q", "W", "E") else label(self.tag),
        )
        return " · ".join(filter(None, (title, label(self.detail))))


@lru_cache(maxsize=4096)
def event_terms(name, category, alias, kind):
    """仅缓存两种语言共同的索引。同号位置的类型以实际容器为准。"""
    hint = classify(name, category, alias)
    tag = hint.tag
    group = group_id(tag, alias)
    if tag == "music" and kind == "SFX":
        tag = "music_sfx"
        if group == "music":
            group = tag
    names = [name, category]
    for key in (group, tag, hint.detail):
        names.extend(LABELS[key].values() if key in LABELS else (key,))
    return Event(group, tag, hint.detail, " ".join(names).casefold())
