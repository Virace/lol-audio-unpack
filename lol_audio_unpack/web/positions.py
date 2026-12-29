"""按完整来源和查询凭据组织勾选，供执行、进度与历史记录共用。"""

from typing import NamedTuple

from ..app.library import encode, fingerprint
from ..messages import error


def valid_number(value):
    return type(value) is int and 0 <= value <= 0xFFFFFFFF


def media_position(item, *, exporting=False):
    """工作台始终按编号和完整来源取用，不能沿用命令行单候选的省略规则。"""
    if not isinstance(item, dict):
        raise error("invalid_workbench_request")
    number, source = item.get("id"), item.get("source")
    if not valid_number(number):
        raise error("export_media_id_invalid" if exporting else "media_id_out_of_range")
    if not isinstance(source, str) or not source.strip():
        raise error(
            "selection_source_required" if exporting else "preview_source_required"
        )
    return number, source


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


def submitted_targets(row):
    """同一英雄可能由编号和名称共同点选。重试沿用这批提交键，不添加查找得到的别名。"""
    name = row["target"]
    if not name.startswith("map-") and (inputs := row.get("inputs")):
        return tuple(dict.fromkeys(text.partition(":")[0] for text in inputs))
    return (name, *row.get("aliases", ()))


def submitted_target(row):
    """首个提交键承接合并后的一组进度、文件和名称。"""
    return submitted_targets(row)[0]


def merged_targets(rows):
    """只归并这次执行实际核实为同一目标的提交键。"""
    merged = {}
    for row in rows:
        primary, *others = submitted_targets(row)
        merged.update(dict.fromkeys(others, primary))
    return merged


class RestoredSelection(list):
    """同号后缀和游戏专名只供恢复当时的命名，不写进来源凭据或库内原件。"""

    def __init__(
        self, items=(), multiple_ids=None, layout_names=None, *, keep_ogg=False
    ):
        super().__init__(items)
        self.multiple_ids = multiple_ids or {}
        self.layout_names = layout_names or {}
        # 只有服务从本机历史还原的选择才可沿用旧的目录转码规则。
        self.keep_ogg = keep_ogg

    def remember_layout(self, scope, row, stamp=None):
        """在线选择转为库内选择后，沿用原命名，但以离线分组的身份查询。"""
        key = group_key(scope, stamp)
        if "_multiple_ids" in row:
            self.multiple_ids[key] = row["_multiple_ids"]
        if row.get("_layout_names"):
            self.layout_names[key] = row["_layout_names"]


class SubmittedSelection(list):
    """本次请求的原始行供统计，进度、交付与历史共享同一份按来源核实的选择。"""

    def __init__(self, items):
        super().__init__(items)
        self.by_scope = group_positions(items)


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


def keep_ogg(items):
    """页面提交的目录任务保留 OGG，历史重跑按原记录执行。"""
    return not isinstance(items, RestoredSelection) or items.keep_ogg


def group_positions(items):
    """同一查询内每个位置只交付一次，以首次勾选的事件命名。"""
    if isinstance(items, SubmittedSelection):
        return items.by_scope
    if isinstance(items, SavedSelection):
        return items.groups()
    groups = {}
    for item in items:
        scope, stamp = item["scope"], item["stamp"]
        number, source = media_position(item, exporting=True)
        if not isinstance(stamp, str) or not stamp:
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
