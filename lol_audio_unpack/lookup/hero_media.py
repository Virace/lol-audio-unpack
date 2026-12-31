"""同一英雄的主包和所选语言包共查媒体。事件图、声明与物理来源保持独立。"""

from collections import defaultdict
from dataclasses import replace
from functools import cached_property, partial

from ..messages import error, known_error_code
from .events import EventIndex
from .exclusive import MediaIndex
from .game_files import GamePath
from .ownership import read_units, skin_entries
from .resources import audio_container, find_media


class HeroMedia:
    """只在播放引用缺位置时补查。不同皮肤共用目录和重复内容的核对结果。"""

    def __init__(self, options, client, result, references=None, *, groups=()):
        self.options = options
        self.client = client
        self.result = result
        self.references = references
        self.groups = groups
        self.media = MediaIndex(client)
        self.scanned = set()
        self.incomplete_paths = set()
        self.inventory = {}
        self.sources = {}
        self.locations = {}
        self.covered = None
        self.scan_failure = None

    def _scan(self, paths, wanted=None):
        extra = sorted(set(paths) - self.scanned)
        if not extra:
            return
        # 精确事件只需本次缺少的编号。批量查找复用目录，不预读每份 WEM。
        allowed = (
            dict.fromkeys(wanted, frozenset(extra)) if wanted is not None else None
        )
        report = {"sources": []}
        found = {}
        find_media(self.client, extra, found, allowed, report)
        if report.get("unresolved"):
            raise error("selection_incomplete")
        self._include(found, report["sources"], extra)

    def _include(self, found, sources, paths):
        for n, clips in found.items():
            self.inventory.setdefault(n, []).extend(clips)
        self.sources.update((s["path"], s) for s in sources)
        self.scanned.update(paths)

    def _complete(self, missing, wanted):
        # 缩小范围只对已核实的编号有效。同一查询稍后遇到其他缺口仍须走全查。
        if self.covered is None:
            self.covered = set()
            root = self.options.client
            if isinstance(root, GamePath) and (proof := root.tree.supplement):
                verified = proof.resolve(self, missing)
                if verified:
                    found, sources, media = verified
                    self._include(found, sources, (s["path"] for s in sources))
                    self.media.digests.update(media.digests)
                    self.covered = proof.ids
        if not self.covered.issuperset(missing):
            self._scan_others(wanted)

    def _scan_others(self, wanted):
        # 所有跨组候选都需要同一份完整目录。只在本次查询中记住不可用的目录，
        # 当前组已找到的位置和新请求仍按原流程处理。
        if self.scan_failure is not None:
            self.client.check_active()
            raise error("unavailable", **self.scan_failure)
        try:
            extra = self._other_skins - self.scanned
            if self.client.windows and extra:
                self.client.prefetch(
                    (p for p in extra if audio_container(p)), headers=True
                )
            self._scan(extra, wanted)
        except ValueError as exc:
            self.client.check_active()
            if known_error_code(exc) == "unavailable":
                self.scan_failure = exc.error_params
            raise

    @cached_property
    def _other_skins(self):
        if self.references is not None:
            return {claims[0][3] for claims in self.references.values()}
        # 多款点选的首个序号不一定属于当前事件。沿用已读声明，只补查其余皮肤。
        known = {n for numbers, _ in self.groups for n in numbers}
        paths = {p for _, units in self.groups for u in units for p in u.bank_path}
        declarations = [
            path
            for number, path in skin_entries(
                self.client.files.values(),
                self.options.champion,
                skip=None if self.groups else self.options.skin,
            )
            if number not in known
        ]
        # 只有跨组缺件才需要遍历这些 BIN。清单窗口合并相邻片，正文仍逐条解压和核验。
        self.client.prefetch(declarations)
        for path in declarations:
            _, units = read_units(self.client, path)
            paths.update(p for u in units for p in u.bank_path)
        return paths

    def _candidates(self, number, clips):
        if not clips or any(
            c.location.get("recovery_issue") or not c.location["bytes"] for c in clips
        ):
            return None
        if len(clips) > 1:
            if len({c.location["source"] for c in clips}) != len(clips):
                return None
            if len({c.location["bytes"] for c in clips}) != 1:
                return None
        return [self.media.position(number, c) for c in clips]

    def _unique(self, keys):
        if not keys:
            return None
        # 同内容的跨皮肤副本只补一个可重现的位置。原目录已有的位置仍全部保留。
        clip = min(
            (self.media.clips[k] for k in keys), key=lambda c: c.location["source"]
        )
        if len(keys) > 1:
            digests = {self.media.digest(k) for k in keys}
            if len(digests) != 1:
                self.client.retry_media = True
                return None
            # 全查也已逐份核对内容，交付时须保留这次选择的摘要及已有重验回调。
            if clip.span and not clip.span.expected:
                clip.span = replace(clip.span, expected=digests.pop().hex())
        return clip

    def supplement(self, index, skins, missing, allowed, *, wanted=None):
        """优先本组声明，再查该英雄其余目录。未找到或有内容冲突的编号仍报缺口。"""
        if self.incomplete_paths.intersection(index.paths):
            return sorted(missing)
        if self.options.event and wanted is None:
            wanted = missing
        if wanted is not None:
            # 精确查找已经检索过这些编号共同允许的全部目录。
            self.scanned.update(set.intersection(*(allowed[n] for n in missing)))
        self._scan(index.paths, wanted)
        local = {
            n: [
                c
                for c in self.inventory.get(n, ())
                if c.location["path"] in index.paths
            ]
            for n in missing
        }
        if not self.incomplete_paths and (
            outside := {n for n, matches in local.items() if not matches}
        ):
            self._complete(outside, wanted)
        fallback = {} if self.incomplete_paths else self.inventory
        candidates = {
            n: self._candidates(n, matches or fallback.get(n))
            for n, matches in local.items()
        }
        self.media.prefetch(
            key
            for keys in candidates.values()
            if keys and len(keys) > 1
            for key in keys
        )
        absent = []
        for n, keys in candidates.items():
            clip = self._unique(keys)
            if clip is None:
                absent.append(n)
                continue
            path = clip.location["path"]
            allowed[n].add(path)
            if skins:
                members = clip.location.get("skins", ())
                clip.location["skins"] = sorted(set(members).union(skins))
            visible = self.locations.setdefault(n, [])
            if clip not in visible:
                visible.append(clip)
            if path in self.sources:
                self.result["sources"].append(self.sources.pop(path))
        return absent

    def enumerate(self, paths, scopes):
        """目录只枚举一次。先按原始声明选位置，再仅加入选中事件实际引用的文件。"""
        self.result["sources"] = []
        if self.options.unified:
            self.incomplete_paths = find_media(
                self.client, paths, self.locations, None, self.result, partial=True
            )
        else:
            find_media(self.client, paths, self.locations, None, self.result)
        self.scanned.update(paths)
        self.inventory = {n: list(clips) for n, clips in self.locations.items()}
        for clips in self.locations.values():
            for clip in clips:
                if members := paths[clip.location["path"]]:
                    clip.location["skins"] = sorted(members)

        relations = []
        for numbers, index, units in scopes:
            selected = {p for u in units for p in u.bank_path}
            visible = {}
            for n, clips in self.locations.items():
                matches = [c for c in clips if c.location["path"] in selected]
                if matches:
                    visible[n] = matches
            supplement = partial(self.supplement, index, numbers)
            rows = index.relations(units, visible, supplement=supplement)
            if (
                self.options.batch
                or self.options.category
                or index.needs_media(visible)
            ):
                rows = list(rows)
            relations.append((numbers, rows))
        if not self.locations:
            raise error("declared_media_missing")
        return dict(sorted(self.locations.items())), _relations(relations)


def _relations(groups):
    for numbers, rows in groups:
        for row, allowed in rows:
            if numbers:
                row["skins"] = numbers
            yield row, allowed


def grouped_media(pool, groups, event_indexes=None):
    """每组只解析自身的事件图。不同组的同号媒体不自动获得事件关系。"""
    paths = defaultdict(set)
    scopes = []
    loaded = {}
    category = pool.options.category
    for numbers, units in groups:
        filtered = [u for u in units if not category or u.category == category]
        if not filtered:
            if pool.options.unified:
                # 普通分类是对已选内容的筛选，没有该分类的皮肤不产生候选。
                continue
            raise error("skin_category_missing", skins=numbers, category=category)
        for unit in filtered:
            for path in unit.bank_path:
                paths[path].update(numbers)
        index = EventIndex(pool.client, units, loaded)
        if event_indexes is not None:
            event_indexes.append(index)
        scopes.append((numbers, index, filtered))
    if not scopes and category:
        raise error("category_unavailable", requested=category)
    return pool.enumerate(paths, scopes)
