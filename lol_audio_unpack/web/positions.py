"""按完整来源和查询凭据组织勾选，供执行、进度与历史记录共用。"""

from typing import NamedTuple

from ..app.library import encode, fingerprint
from ..messages import error


class SelectionGroup(NamedTuple):
    """同一次查询的范围和凭据，位置键由媒体 ID 与原始来源共同确定。"""

    scope: dict
    stamp: str
    selected: dict[tuple[int, str], str | None]


def pack_selection(pairs):
    """批量筛选后立即按容器收拢 ID，不保留读取回调或每条声音的目录和声明。"""
    sources = {}
    for number, clip in pairs:
        sources.setdefault(clip.location["source"], []).append(number)
    return sources


def group_key(scope, stamp=None):
    return fingerprint(encode(scope if stamp is None else [scope, stamp]))


class RestoredSelection(list):
    """同号来源的区分后缀属于当时的命名规则，不写进来源凭据或库内原件。"""

    def __init__(self, items=(), multiple_ids=None):
        super().__init__(items)
        self.multiple_ids = multiple_ids or {}


class SavedSelection(RestoredSelection):
    """批量重跑按当时的位置取用，不重新展开整位英雄或后来入库的声音。"""

    def counts(self):
        return {
            group_key(scope): (scope, sum(map(len, sources.values())))
            for scope, sources in self
        }

    def groups(self):
        groups = {}
        for scope, sources in self:
            selected = {
                (number, source): None
                for source, numbers in sources.items()
                for number in numbers
            }
            groups[group_key(scope)] = SelectionGroup(scope, scope["library"], selected)
        return groups


def group_positions(items):
    """同一查询内每个位置只交付一次，以首次勾选的事件命名。"""
    if isinstance(items, SavedSelection):
        return items.groups()
    groups = {}
    for item in items:
        scope, stamp = item["scope"], item["stamp"]
        number, source = item["id"], item["source"]
        if type(number) is not int or not 0 <= number <= 0xFFFFFFFF:
            raise error("export_media_id_invalid")
        if not isinstance(source, str) or not source or not stamp:
            raise error("selection_source_required")
        key = group_key(scope, stamp)
        if key not in groups:
            groups[key] = SelectionGroup(scope, stamp, {})
        groups[key].selected.setdefault((number, source), item.get("preferred"))
    if not groups:
        raise error("selection_required")
    return groups


def retry_groups(groups, retry):
    if retry is None:
        return [(key, None) for key in groups]
    if not retry:
        raise error("retry_targets_empty")
    if any(row["group"] not in groups for row in retry):
        raise error("retry_selection_mismatch")
    return [(row["group"], row) for row in retry]


def failed_files(retry):
    """缺省时重试原选择。精确重试同时保留位置和文件名，不能扩大到另一种格式。"""
    if retry is None or "export_errors" not in retry:
        return None
    return {
        (item["id"], item["source"], item["file"]) for item in retry["export_errors"]
    }
