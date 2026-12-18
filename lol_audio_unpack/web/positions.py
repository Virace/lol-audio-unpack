"""按完整来源和查询凭据组织勾选，供执行、进度与历史记录共用。"""

from typing import NamedTuple

from ..app.library import encode, fingerprint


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


class SavedSelection(list):
    """批量重跑按当时的位置取用，不重新展开整位英雄或后来入库的声音。"""

    def counts(self):
        return {
            fingerprint(encode(scope)): (scope, sum(map(len, sources.values())))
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
            groups[fingerprint(encode(scope))] = SelectionGroup(
                scope, scope["library"], selected
            )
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
            raise ValueError("媒体 ID 无效")
        if not isinstance(source, str) or not source or not stamp:
            raise ValueError("每条音频需要明确的来源和查询凭据")
        key = fingerprint(encode([scope, stamp]))
        if key not in groups:
            groups[key] = SelectionGroup(scope, stamp, {})
        groups[key].selected.setdefault((number, source), item.get("preferred"))
    if not groups:
        raise ValueError("请先勾选要保存的音频")
    return groups


def retry_groups(groups, retry):
    if retry is None:
        return [(key, None) for key in groups]
    if not retry:
        raise ValueError("没有待重试的目标")
    if any(row["group"] not in groups for row in retry):
        raise ValueError("待重试的来源与原选择不符")
    return [(row["group"], row) for row in retry]


def failed_files(retry):
    """缺省时重试原选择。精确重试同时保留位置和文件名，不能扩大到另一种格式。"""
    if retry is None or "export_errors" not in retry:
        return None
    return {
        (item["id"], item["source"], item["file"]) for item in retry["export_errors"]
    }
