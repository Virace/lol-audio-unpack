"""工作台对象进度。按本次选中的来源计齐一位英雄，不从名称推测是否有经典模式。"""

from collections import Counter

from ..messages import message
from .positions import (
    SavedSelection,
    group_positions,
    merged_targets,
    retry_groups,
    submitted_target,
)


def _target(value):
    return value.replace("map:", "map-", 1)


def display_overall(overall):
    unit = overall.get("unit_id")
    if unit not in ("tracks", "objects"):
        return overall
    code = "task_tracks_unit" if unit == "tracks" else "task_objects_unit"
    return dict(overall, unit=message(code))


class Progress:
    def __init__(self, payload):
        self.sources = {}
        self.selection = payload["kind"] == "selection"
        self.current = None
        self.ended = set()
        self.finished = 0
        descriptors = {
            _target(entry["id"]): entry for entry in payload.get("targets", ())
        }
        retry = payload.get("retry")
        if self.selection:
            items = payload["items"]
            counts = (
                items.counts()
                if isinstance(items, SavedSelection)
                else {
                    key: (group.scope, len(group.selected))
                    for key, group in group_positions(items).items()
                }
            )
            for key, wanted in retry_groups(counts, retry):
                scope, size = counts[key]
                if wanted and "export_errors" in wanted:
                    size = len(
                        {(r["id"], r["source"]) for r in wanted["export_errors"]}
                    )
                source = scope.get("champion") or f"map-{scope.get('map')}"
                self.sources[key] = (source, size)
        else:
            selected = {entry["target"] for entry in retry} if retry else descriptors
            for source in descriptors:
                if source in selected:
                    self.sources[source] = (source, 1)
        self.keys = list(self.sources)
        self.display = {}
        for key, (source, _) in self.sources.items():
            item = descriptors.get(source, {})
            self.display[key] = {
                "object_id": item.get("object") or source,
                "object_name": item.get("name") or source,
                "mode": item.get("mode") or "",
            }
        self.remaining = Counter(v["object_id"] for v in self.display.values())
        self.by_item = self.selection and not descriptors
        self.total = (
            sum(n for _, n in self.sources.values())
            if self.by_item
            else len(self.remaining)
        )

    def _finish(self, key):
        if key not in self.sources or key in self.ended:
            return
        self.ended.add(key)
        group = self.display[key]["object_id"]
        self.remaining[group] -= 1
        if self.by_item:
            self.finished += self.sources[key][1]
        elif not self.remaining[group]:
            self.finished += 1

    def advance(self, event):
        if event["phase"] == "start":
            if self.selection:
                # 查询异常时可能没有 done，下一组开始即表明前一组已结束。
                self._finish(self.current)
                self.current = self.keys[event["index"] - 1]
            else:
                self.current = event["target"]
        if event["phase"] == "done":
            self._finish(self.current)
        return self.snapshot()

    def snapshot(self):
        return display_overall(
            {
                "total": self.total,
                "completed": self.finished,
                "unit_id": "tracks" if self.by_item else "objects",
                **self.display.get(self.current, {}),
            }
        )

    def finalize(self, rows):
        for row in rows:
            key = row.get("group") if self.selection else submitted_target(row)
            if key in self.display:
                row.update(self.display[key])
                if row["status"] != "cancelled":
                    self._finish(key)
        if not self.selection and (merged := merged_targets(rows)):
            # 受理时还没有同版名单，收尾时按已核实的同一目标计一次。
            sources = {merged.get(key, key) for key in self.sources}
            owners = {key: self.display[key]["object_id"] for key in sources}
            self.total = len(set(owners.values()))
            pending = {owner for key, owner in owners.items() if key not in self.ended}
            self.finished = self.total - len(pending)
        return self.snapshot()
