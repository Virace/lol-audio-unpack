"""一次仅允许一个写入任务。轮询取汇总，明细只在展开和导出报告时解压。"""

import json
import zlib
from datetime import datetime
from threading import Lock, Thread
from uuid import uuid4

from ..app.report import problem
from . import batch, selection

PAGE = 50
SECTIONS = (
    "relation_issues",
    "missing_media",
    "ownership_issues",
    "unresolved",
    "export_errors",
    "archive_errors",
    "files",
)


def _time():
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def _capture(row, *, complete=False):
    """及时释放每个对象的完整关系图。压缩页只驻留在当前任务内存中。"""
    for section in SECTIONS:
        if section in ("export_errors", "archive_errors", "files") and not complete:
            continue
        records = row.pop(section, None)
        if not records:
            continue
        if section == "relation_issues":
            records = [dict(r, issue=problem(r)) for r in records]
        if section in ("export_errors", "archive_errors", "files"):
            # 顶部任务提示保留少量文件路径，完整清单另按页打开。
            row[section] = records[:8]
        row.setdefault("details", {})[section] = len(records)
        row.setdefault("_pages", {})[section] = [
            zlib.compress(
                json.dumps(
                    records[i : i + PAGE], ensure_ascii=False, default=str
                ).encode(),
                1,
            )
            for i in range(0, len(records), PAGE)
        ]


def _failures(payload, rows):
    """只重试明确失败的对象、原件或输出文件。关系未决不能等同于交付失败。"""
    archive = payload["action"] == "archive"
    field = "archive_errors" if archive else "export_errors"
    keys = ("id", "source") if archive else ("id", "source", "file")
    retry = []
    for row in rows:
        errors = row.get(field)
        if not errors and row.get("status") != "failed" and not row.get("error"):
            continue
        if payload["kind"] == "selection":
            if not row.get("group"):
                continue
            scope = {"group": row["group"]}
        else:
            scope = {"target": row["target"]}
        if errors and not (archive and row.get("error")):
            scope[field] = [{k: entry[k] for k in keys} for entry in errors]
        else:
            # 精确重试可能在重新定位时就失败。再次重试不能退回整个对象。
            for old in payload.get("retry", ()):
                if all(old.get(k) == value for k, value in scope.items()) and old.get(
                    field
                ):
                    scope[field] = old[field]
                    break
        retry.append(scope)
    return retry


class Jobs:
    def __init__(self):
        self.lock = Lock()
        self.current = None
        self.payload = None
        self.pages = []
        self.failures = []
        self.merge_history = {}
        self.log = []

    def snapshot(self):
        with self.lock:
            return self.current

    def _active(self):
        return self.current and self.current["status"] in ("running", "cancelling")

    def start(self, payload):
        if "retry" in payload:
            raise ValueError("失败范围只能来自已完成的任务")
        with self.lock:
            return self._start(payload)

    def _start(self, payload, retry_of=None):
        if self._active():
            raise ValueError("已有任务正在执行，请先查看进度")
        if payload["kind"] not in ("batch", "selection"):
            raise ValueError("未知任务")
        self.payload = payload
        if not payload.get("retry"):
            self.merge_history.clear()
        self.pages = []
        self.failures = []
        self.log = [{"at": _time(), "phase": "submitted"}]
        self.current = {
            "id": uuid4().hex,
            "status": "running",
            "label": payload["label"],
            "progress": {},
        }
        if retry_of:
            self.current["retry_of"] = retry_of
        Thread(target=self._execute, daemon=False).start()
        return self.current

    def control(self, action, task_id):
        with self.lock:
            if not self.current or self.current["id"] != task_id:
                raise ValueError("任务已变化，请刷新")
            if action == "cancel":
                if self.current["status"] == "running":
                    self.log.append({"at": _time(), "phase": "cancelling"})
                    self.current = dict(self.current, status="cancelling")
                return self.current
            if action == "retry-failed":
                if not self.failures:
                    raise ValueError("没有能单独重试的失败项")
                return self._start(
                    dict(self.payload, retry=self.failures, label="重试失败项"), task_id
                )
            if action != "retry":
                raise ValueError("未识别的任务操作")
            return self._start(self.payload, task_id)

    def history(self, task_id):
        with self.lock:
            if not self.current or self.current["id"] != task_id:
                raise ValueError("当前任务已变化，请重新打开记录")
            return self.log.copy()

    def report(self, data):
        """按任务 ID 固定本次结果，避免读取到后来提交的任务。"""
        with self.lock:
            task, pages, payload, log = self.current, self.pages, self.payload, self.log
            if not task or data["id"] != task["id"] or "result" not in task:
                raise ValueError("任务已变化或尚未完成，请重新打开报告")
        result = task["result"]
        rows = result.get("targets", [])
        index = data.get("target")
        if index is not None:
            if type(index) is not int or not 0 <= index < len(rows):
                raise ValueError("报告对象不存在")
            section = data.get("section")
            if section:
                parts = pages[index].get(section, ())
                page = data.get("page", 0)
                if type(page) is not int or not 0 <= page < len(parts):
                    raise ValueError("报告页不存在")
                return {
                    "pages": len(parts),
                    "records": json.loads(zlib.decompress(parts[page])),
                }
            return {
                **rows[index],
                **{
                    key: [
                        item
                        for part in parts
                        for item in json.loads(zlib.decompress(part))
                    ]
                    for key, parts in pages[index].items()
                },
            }
        return {
            "id": task["id"],
            "request": payload,
            "log": log,
            **{k: v for k, v in result.items() if k != "targets"},
        }

    def _progress(self, update):
        with self.lock:
            if update.get("phase") == "finished":
                return
            if self.current["status"] == "cancelling":
                raise KeyboardInterrupt
            if update.get("phase") in ("start", "done"):
                self.log.append({"at": _time(), **update})
            self.current = dict(self.current, progress=dict(update))

    def _execute(self):
        try:
            if self.payload["kind"] == "batch":
                result = batch.execute(
                    self.payload,
                    self._progress,
                    capture=_capture,
                    merge_history=self.merge_history,
                )
            else:
                result = selection.execute(self.payload, self._progress)
            rows = result.get("targets", [])
            failures = _failures(self.payload, rows)
            pages = []
            for row in rows:
                _capture(row, complete=True)
                pages.append(row.pop("_pages", {}))
            state = {"status": result["status"], "result": result}
            if failures:
                state["retryable"] = {
                    "targets": len(failures),
                    "files": sum(
                        len(r.get("export_errors", ()))
                        + len(r.get("archive_errors", ()))
                        for r in failures
                    ),
                }
        except KeyboardInterrupt:
            state = {"status": "cancelled"}
        except Exception as exc:  # noqa: BLE001  工作线程退出前必须发布终态。
            state = {"status": "failed", "error": str(exc)}
        with self.lock:
            if "result" in state:
                self.pages = pages
                self.failures = failures
            self.log.append(
                {
                    "at": _time(),
                    "phase": "finished",
                    "status": state["status"],
                    "error": state.get("error") or state.get("result", {}).get("error"),
                }
            )
            self.current = dict(self.current, **state)
