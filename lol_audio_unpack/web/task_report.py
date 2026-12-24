"""任务报告只保存一份明细，按查看者的语言解释错误，实际文件路径始终取自交付回执。"""

import json
import zlib
from pathlib import PurePath, PureWindowsPath

from ..app.report import problem
from ..lookup.labels import label
from ..messages import current_language, error, localized, message
from .progress import display_overall

_PAGE = 50
_SECTIONS = (
    "relation_issues",
    "missing_media",
    "ownership_issues",
    "unresolved",
    "export_errors",
    "archive_errors",
    "files",
)
_TEXT_LISTS = ("ownership_issues", "unresolved")
_ERRORS = ("export_errors", "archive_errors")


def capture(row, *, complete=False):
    """每个对象完成后释放关系图。精确重试要先取得完整失败列表，再压缩逐项报告。"""
    for section in _SECTIONS:
        if section in _ERRORS and not complete:
            continue
        if section in row.get("_pages", {}):
            continue
        records = row.pop(section, None)
        if not records:
            continue
        if section in _TEXT_LISTS:
            # 字符串列表可从结构化错误还原。保留没有错误码的历史说明。
            details = row.pop(section + "_details", ())
            if len(details) == len(records):
                records = details
        if section == "relation_issues":
            records = [dict(r, issue=problem(r)) for r in records]
        if section in _ERRORS or section == "files":
            row[section] = records[:8]
        row.setdefault("details", {})[section] = len(records)
        row.setdefault("_pages", {})[section] = [
            zlib.compress(
                json.dumps(
                    records[i : i + _PAGE], ensure_ascii=False, default=str
                ).encode(),
                1,
            )
            for i in range(0, len(records), _PAGE)
        ]


def _read(section, part):
    records = json.loads(zlib.decompress(part))
    if section == "files":
        return records
    return [localized(item) if isinstance(item, dict) else item for item in records]


def _row(data):
    row = dict(localized(data))
    for field in ("reason", "history_error"):
        if code := row.get(field + "_code"):
            row[field] = message(code)
    if kinds := row.get("lobby_missing_kinds"):
        row["lobby_missing"] = [label(kind, current_language()) for kind in kinds]
    for field in _ERRORS:
        if field in row:
            row[field] = [localized(entry) for entry in row[field]]
    return row


def snapshot(task):
    """两个标签页可同时轮询。只转换返回值，不能改写仍在运行的任务或重试凭据。"""
    task = _row(task)
    if result := task.get("result"):
        result = task["result"] = _row(result)
        if "targets" in result:
            result["targets"] = [_row(row) for row in result["targets"]]
    if overall := task.get("overall"):
        task["overall"] = display_overall(overall)
    return task


def _public_request(payload):
    """报告可以下载分享。保留快照与选择，去掉只用于本机服务的引用。"""

    def without_ref(item):
        if not isinstance(item, dict) or "source_ref" not in item.get("scope", {}):
            return item
        scope = dict(item["scope"])
        del scope["source_ref"]
        public = dict(item, scope=scope)
        public.pop("key", None)
        return public

    result = without_ref(payload)
    if "items" in result:
        result = dict(result, items=[without_ref(item) for item in result["items"]])
    return result


def _shareable(value):
    """只清理分享副本。重试、定位文件和历史重跑仍使用原来的路径和任务凭据。"""
    if isinstance(value, dict):
        public = {
            k: _shareable(v)
            for k, v in value.items()
            if k != "source_ref" and not (k == "key" and "scope" in value)
        }
        # 原说明可能已插入绝对路径，按脱敏后的参数重新生成。
        if "error_params" in public and "error_code" in public:
            return localized(public)
        return public
    if isinstance(value, (list, tuple)):
        return [_shareable(item) for item in value]
    if isinstance(value, (str, PurePath)):
        text = str(value)
        if text.startswith("/") or PureWindowsPath(text).is_absolute():
            return "…"
    return value


def report(data, task, pages, payload, log):
    """分享报告不带本机绝对路径和会话凭据。"""
    return _shareable(_report(data, task, pages, payload, log))


def _report(data, task, pages, payload, log):
    """按页读取结构化明细。下载完整报告时同时保留原有的字符串列表。"""
    result = task["result"]
    if "page" in data and "section" not in data:
        raise error("task_report_page_invalid")
    if "target" not in data:
        if "section" in data:
            raise error("task_report_target_invalid")
        return {
            "id": task["id"],
            "request": _public_request(payload),
            "log": [localized(entry) for entry in log],
            **_row({k: v for k, v in result.items() if k != "targets"}),
        }
    rows = result.get("targets", [])
    index = data["target"]
    if type(index) is not int or not 0 <= index < len(rows):
        raise error("task_report_target_invalid")
    if "section" in data:
        section = data["section"]
        if section not in _SECTIONS:
            raise error("task_report_page_invalid")
        parts = pages[index].get(section, ())
        page = data.get("page", 0)
        if type(page) is not int or not 0 <= page < len(parts):
            raise error("task_report_page_invalid")
        return {"pages": len(parts), "records": _read(section, parts[page])}

    row = _row(rows[index])
    for section, parts in pages[index].items():
        records = [item for part in parts for item in _read(section, part)]
        if section in _TEXT_LISTS and all(isinstance(r, dict) for r in records):
            row[section + "_details"] = records
            records = [r["error"] for r in records]
        row[section] = records
    return row
