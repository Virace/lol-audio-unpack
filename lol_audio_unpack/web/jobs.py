"""主任务互斥。单条另存独立反馈，不能占用主任务的进度、重试和报告。"""

import json
import zlib
from collections import OrderedDict
from datetime import datetime
from pathlib import Path
from threading import Lock, Thread
from time import monotonic
from uuid import uuid4

from ..app import diagnostics, paths
from ..app.library import encode, fingerprint
from ..app.report import problem
from . import batch, exports_history, selection
from .progress import Progress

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
        if section in ("export_errors", "archive_errors") and not complete:
            continue
        if section in row.get("_pages", {}):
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


def _remember(payload, task, state):
    result = state.get("result", state)
    try:
        state["record_id"] = exports_history.remember(
            payload, result, task={**task, **state}
        )
    except Exception as exc:  # noqa: BLE001  配置磁盘不可写时也要返回真实的交付结果。
        diagnostics.task(task["id"], "history", task["request_id"], error=exc)
        result["history_error"] = "任务记录未能保存，请检查配置目录"


def _overlaps(a, b):
    a, b = Path(a).resolve(), Path(b).resolve()
    return a.is_relative_to(b) or b.is_relative_to(a)


class Jobs:
    def __init__(self, *, allow_processes=False):
        self.allow_processes = allow_processes
        self.lock = Lock()
        self.current = None
        self.payload = None
        self.pages = []
        self.failures = []
        self.merge_history = {}
        self.log = []
        self.receipts = OrderedDict()
        self.side = None

    def snapshot(self):
        with self.lock:
            return self._snapshot()

    def _snapshot(self):
        if not self.current:
            return None
        snapshot = dict(self.current, side_busy=self.side is not None)
        if self._active():
            snapshot["elapsed"] = int(monotonic() - self.started)
        return snapshot

    def _check_submission(self, payload):
        token = payload.get("submission")
        if token is None:
            return None
        if not isinstance(token, str) or not 1 <= len(token) <= 80:
            raise ValueError("提交编号无效")
        if token not in self.receipts:
            return None
        digest, task_id = self.receipts[token]
        if digest != fingerprint(encode(payload)):
            raise diagnostics.Conflict("本次提交内容已变化，请重新确认")
        if task_id == self.current["id"]:
            return self._snapshot()
        raise diagnostics.Conflict("该请求已经受理，请查看任务记录")

    def _register(self, payload, task_id):
        if token := payload.get("submission"):
            self.receipts[token] = fingerprint(encode(payload)), task_id
            if len(self.receipts) > 128:
                self.receipts.popitem(last=False)

    def _active(self):
        return self.current and self.current["status"] in ("running", "cancelling")

    def start(self, payload):
        if "retry" in payload:
            raise ValueError("失败范围只能来自已完成的任务")
        with self.lock:
            return self._check_submission(payload) or self._start(payload)

    def reserve_single(self, payload):
        """在设置锁内确认主任务、写入范围与迁移状态，耗时交付在锁外进行。"""
        with self.lock:
            if self._check_submission(payload):
                raise diagnostics.Conflict("这次另存已提交")
            if (
                not self._active()
                or self.current["status"] != "running"
                or payload.get("alongside") != self.current["id"]
                or self.payload["kind"] != "batch"
                or self.side
            ):
                raise diagnostics.Conflict("任务状态已改变，请核对当前任务后重试")
            if (
                payload.get("kind") != "selection"
                or payload.get("action") != "export"
                or len(payload.get("items", ())) != 1
                or payload.get("save_as") is not True
                or "retry" in payload
                or payload.get("group_event")
                or payload.get("hardlink")
            ):
                raise ValueError(
                    "批量处理期间只支持单条独立另存，请关闭按事件分组和硬链接"
                )
            root = paths.local_path(payload["output"])
            layout = paths.layout()
            if _overlaps(root, layout["library"]) or (
                self.payload.get("output") and _overlaps(root, self.payload["output"])
            ):
                raise diagnostics.Conflict("请另选与批量输出和媒体库互不包含的目录")
            paths.prepare_output(root, needs_library=True)
            self.side = uuid4().hex
            self._register(payload, self.side)

    def save_single(self, payload):
        request_id = diagnostics.request_id()
        task = {"id": self.side, "request_id": request_id, "at": _time()}
        started = monotonic()
        state = {"status": "failed"}
        try:
            with diagnostics.bind(self.side, request_id):
                result = selection.execute(payload)
                state = {"status": result["status"], "result": result}
            diagnostics.task(self.side, "finished", request_id, status=result["status"])
        except KeyboardInterrupt:
            state["status"] = "cancelled"
            raise
        finally:
            state["elapsed"] = int(monotonic() - started)
            _remember(payload, task, state)
            with self.lock:
                self.side = None
        return dict(
            result,
            request_id=request_id,
            task_id=task["id"],
            record_id=state.get("record_id"),
        )

    def _start(self, payload, retry_of=None):
        if self._active() or self.side:
            raise diagnostics.Conflict("已有任务正在执行，请先查看进度")
        if payload["kind"] not in ("batch", "selection"):
            raise ValueError("未知任务")
        if payload["action"] not in ("export", "archive", "audit"):
            raise ValueError("不支持此任务")
        label = payload["label"]
        # 提交回执仍按页面原文判重，首次受理补全的来源凭据仅随执行和重试保留。
        accepted = batch.bind_source(payload) if payload["kind"] == "batch" else payload
        progress = Progress(accepted)
        if payload["action"] == "export":
            paths.prepare_output(
                paths.local_path(payload["output"]), needs_library=True
            )
        self.progress = progress
        self.started = monotonic()
        self.payload = accepted
        if not payload.get("retry"):
            self.merge_history.clear()
        self.pages = []
        self.failures = []
        self.log = [{"at": _time(), "phase": "submitted"}]
        self.current = {
            "id": uuid4().hex,
            "at": self.log[0]["at"],
            "status": "running",
            "label": label,
            "request_id": diagnostics.request_id(),
            "kind": payload["kind"],
            "action": payload["action"],
            "overall": self.progress.snapshot(),
            "progress": {},
        }
        if retry_of:
            self.current["retry_of"] = retry_of
        else:
            self.current["submission"] = payload.get("submission")
            self._register(payload, self.current["id"])
        try:
            Thread(target=self._execute, daemon=False).start()
        except RuntimeError as exc:
            diagnostics.task(
                self.current["id"],
                "start",
                self.current["request_id"],
                status="failed",
                error=exc,
            )
            self.current = dict(
                self.current, status="failed", error="无法启动工作线程，请稍后重试"
            )
            _remember(payload, self.current, self.current)
        return self._snapshot()

    def control(self, action, task_id):
        with self.lock:
            if not self.current or self.current["id"] != task_id:
                raise diagnostics.Conflict("任务已变化，请刷新")
            if action == "cancel":
                if self.current["status"] == "running":
                    self.log.append({"at": _time(), "phase": "cancelling"})
                    self.current = dict(self.current, status="cancelling")
                return self._snapshot()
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

    def detail(self, task_id):
        with self.lock:
            if not self.current or self.current["id"] != task_id:
                raise ValueError("当前任务已变化，请重新打开记录")
            payload, task = self.payload, self._snapshot()
        return exports_history.task_detail(payload, task)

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
                diagnostics.task(
                    self.current["id"],
                    update["phase"],
                    self.current["request_id"],
                    status=update.get("status"),
                )
            self.current = dict(
                self.current,
                progress=dict(update),
                overall=self.progress.advance(update),
            )

    def _execute(self):
        task_id, request_id = self.current["id"], self.current["request_id"]
        with diagnostics.bind(task_id, request_id):
            self._run(task_id, request_id)

    def _run(self, task_id, request_id):
        diagnostics.task(task_id, "started", request_id)
        try:
            if self.payload["kind"] == "batch":
                result = batch.execute(
                    self.payload,
                    self._progress,
                    capture=_capture,
                    merge_history=self.merge_history,
                    allow_processes=self.allow_processes,
                )
            else:
                result = selection.execute(
                    self.payload,
                    self._progress,
                    merge_history=self.merge_history,
                    capture=_capture,
                )
            rows = result.get("targets", [])
            failures = _failures(self.payload, rows)
            if not failures:
                self.merge_history.clear()
            pages = []
            for row in rows:
                _capture(row, complete=True)
                pages.append(row.pop("_pages", {}))
            state = {
                "status": result["status"],
                "result": result,
                "overall": self.progress.finalize(rows),
            }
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
            state = {"status": "failed", "error": str(exc) or type(exc).__name__}
            diagnostics.task(task_id, "execute", request_id, status="failed", error=exc)
        diagnostics.task(task_id, "finished", request_id, status=state["status"])
        state["elapsed"] = int(monotonic() - self.started)
        _remember(self.payload, self.current, state)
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
