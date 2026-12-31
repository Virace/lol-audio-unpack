"""主任务互斥。单条另存独立反馈，不能占用主任务的进度、重试和报告。"""

from collections import OrderedDict
from contextlib import ExitStack, contextmanager
from datetime import datetime
from pathlib import Path
from threading import Event, Lock, Thread
from time import monotonic
from uuid import uuid4

from ..app import diagnostics, paths, preflight
from ..app.library import encode, fingerprint
from ..app.request import check_name_language
from ..messages import (
    LANGUAGES,
    current_language,
    error,
    error_fields,
    localized,
    message,
    using_language,
)
from . import batch, exports_history, selection, task_report
from .delivery import bind_formats
from .manifest_sessions import fork_readers, manifest_root
from .positions import (
    RestoredSelection,
    SavedSelection,
    SubmittedSelection,
    group_positions,
    retry_groups,
    submitted_target,
    submitted_targets,
)
from .progress import Progress


def _time():
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def _failures(payload, rows):
    """只重试明确失败的对象、原件或输出文件。关系未决不能等同于交付失败。"""
    archive = payload["action"] == "archive"
    field = "archive_errors" if archive else "export_errors"
    keys = ("id", "source") if archive else ("id", "source", "file")
    identity = "group" if payload["kind"] == "selection" else "target"
    previous = {item[identity]: item for item in payload.get("retry", ())}
    retry = []
    for row in rows:
        errors = row.get(field)
        if row.get("stopped") and not errors:
            # 整批停止时，未开始或未核实的文件不能当作本次明确失败的位置。
            continue
        if not errors and row.get("status") != "failed" and not row.get("error"):
            continue
        if not row.get(identity):
            continue
        name = row[identity] if identity == "group" else submitted_target(row)
        if previous and name not in previous:
            # 原来合并的别名这次没能核实，不能把它单独扩成一次整目标重试。
            continue
        scope = {identity: name}
        old = previous.get(name, {})
        if identity == "target" and (aliases := submitted_targets(old or row)[1:]):
            scope["aliases"] = aliases
        if errors and not (archive and row.get("error") and not row.get("stopped")):
            scope[field] = [{k: entry[k] for k in keys} for entry in errors]
        elif old.get(field):
            # 精确重试可能在重新定位时就失败。再次重试不能退回整个对象。
            scope[field] = old[field]
        ids = row.get("_multiple_ids", old.get("multiple_ids"))
        if identity == "group" and ids is not None:
            scope["multiple_ids"] = ids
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
        result["history_error_code"] = "task_history_unavailable"
        result["history_error"] = message(result["history_error_code"])


def _overlaps(a, b):
    a, b = Path(a).resolve(), Path(b).resolve()
    return a.is_relative_to(b) or b.is_relative_to(a)


def _writes_library(payload):
    if payload["kind"] == "batch":
        return payload["action"] != "audit"
    items = payload["items"]
    if isinstance(items, SavedSelection):
        return False
    retry = {entry["group"] for entry in payload.get("retry", ())}
    return any(
        "library" not in group.scope and (not retry or key in retry)
        for key, group in group_positions(items).items()
    )


@contextmanager
def _storage(payload, expected):
    """任务线程固定提交时的库。切换或迁移不能把同一批原件分到两个库。"""
    if expected is None:
        yield
        return
    with paths.storage_session() as layout:
        if layout["library"] != expected:
            raise error("storage_changed")
        output = (
            paths.local_path(payload["output"])
            if payload["action"] == "export"
            else None
        )
        preflight.check_output(
            output,
            library=Path(expected),
            library_write=_writes_library(payload),
            hardlink=bool(output and payload.get("hardlink")),
        )
        if output:
            output.parent.mkdir(parents=True, exist_ok=True)
        yield


class Jobs:
    def __init__(self, *, allow_processes=False):
        self.allow_processes = allow_processes
        self.lock = Lock()
        self.current = None
        self.payload = None
        self.pages = []
        self.failures = []
        self.merge_history = {}
        self.layout_names = {}
        self.log = []
        self.receipts = OrderedDict()
        self.side = self.side_payload = None
        self.library = self.side_library = None

    def snapshot(self):
        with self.lock:
            task = self._snapshot()
        return task_report.snapshot(task) if task else None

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
            raise error("task_submission_invalid")
        if token not in self.receipts:
            return None
        digest, task_id = self.receipts[token]
        if digest != fingerprint(encode(payload)):
            raise error("task_submission_changed", diagnostics.Conflict)
        if task_id == self.current["id"]:
            return self._snapshot()
        raise error("task_submission_accepted", diagnostics.Conflict)

    def _register(self, payload, task_id):
        if token := payload.get("submission"):
            self.receipts[token] = fingerprint(encode(payload)), task_id
            if len(self.receipts) > 128:
                self.receipts.popitem(last=False)

    def _active(self):
        return self.current and self.current["status"] in ("running", "cancelling")

    def start(self, payload):
        if "retry" in payload:
            raise error("task_retry_untrusted")
        with self.lock:
            task = self._check_submission(payload) or self._start(payload)
        return task_report.snapshot(task)

    def reserve_single(self, payload):
        """在设置锁内确认主任务、写入范围与迁移状态，耗时交付在锁外进行。"""
        with self.lock:
            if self._check_submission(payload):
                raise error("task_save_as_submitted", diagnostics.Conflict)
            if (
                not self._active()
                or self.current["status"] != "running"
                or payload.get("alongside") != self.current["id"]
                or self.payload["kind"] != "batch"
                or self.side
            ):
                raise error("task_state_changed", diagnostics.Conflict)
            if (
                payload.get("kind") != "selection"
                or payload.get("action") != "export"
                or len(payload.get("items", ())) != 1
                or payload.get("save_as") is not True
                or "retry" in payload
                or payload.get("group_event")
                or payload.get("hardlink")
            ):
                raise error("task_single_save_only")
            check_name_language(payload.get("name_language", "audio"))
            root = paths.local_path(payload["output"])
            layout = paths.layout()
            if _overlaps(root, layout["library"]) or (
                self.payload.get("output") and _overlaps(root, self.payload["output"])
            ):
                raise error("task_output_overlap", diagnostics.Conflict)
            paths.prepare_output(root, needs_library=_writes_library(payload))
            self.side_payload = bind_formats(payload)
            self.side_library = layout["library"]
            self.side = uuid4().hex
            self._register(payload, self.side)

    def save_single(self, payload):
        request_id = diagnostics.request_id()
        task = {"id": self.side, "request_id": request_id, "at": _time()}
        started = monotonic()
        state = {"status": "failed"}
        try:
            payload = self.side_payload or payload
            with (
                diagnostics.bind(self.side, request_id),
                _storage(payload, self.side_library),
            ):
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
                self.side = self.side_payload = None
                self.side_library = None
        return dict(
            result,
            request_id=request_id,
            task_id=task["id"],
            record_id=state.get("record_id"),
        )

    def _start(self, payload, retry_of=None):
        if self._active() or self.side:
            raise error("task_busy", diagnostics.Conflict)
        if payload["kind"] not in ("batch", "selection"):
            raise error("task_kind_invalid")
        if payload["action"] not in ("export", "archive", "audit"):
            raise error("task_action_invalid")
        label = payload["label"]
        # 提交回执仍按页面原文判重，首次受理补全的来源凭据仅随执行和重试保留。
        if payload["kind"] == "batch":
            accepted = batch.bind_source(payload)
        else:
            items = payload["items"]
            if not isinstance(items, (SubmittedSelection, RestoredSelection)):
                items = SubmittedSelection(items)
            accepted = dict(payload, items=items)
            if not isinstance(items, SavedSelection):
                groups = group_positions(items)
                for key, _ in retry_groups(groups, payload.get("retry")):
                    manifest_root(groups[key].scope)
        progress = Progress(accepted)
        library = paths.layout()["library"] if payload["action"] != "audit" else None
        if retry_of and library != self.library:
            raise error("storage_changed", diagnostics.Conflict)
        if payload["action"] == "export":
            naming = payload.get("naming_language", current_language())
            check_name_language(payload.get("name_language", "audio"))
            if naming not in LANGUAGES:
                raise error("invalid_language")
            # 后台线程和失败重试共享已确认的命名语言，后续请求仅选择提示语言。
            accepted = dict(bind_formats(accepted), naming_language=naming)
            output = paths.local_path(payload["output"])
            if accepted.get("hardlink"):
                preflight.require_hardlink(
                    preflight.hardlink_status(Path(library), output)
                )
            paths.prepare_output(output, needs_library=_writes_library(accepted))
        self.library = library
        self.progress = progress
        self.started = monotonic()
        self.payload = accepted
        if not retry_of:
            self.layout_names.clear()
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
            "format": accepted.get("format"),
            "naming_language": accepted.get("naming_language"),
            "retry_failed": bool(payload.get("retry")),
            "object_count": len(progress.remaining),
            "count": sum(size for _, size in progress.sources.values()),
            "overall": self.progress.snapshot(),
            "progress": {},
        }
        if accepted["action"] == "export" and "name_language" in accepted:
            self.current["name_language"] = accepted["name_language"]
        if retry_of:
            self.current["retry_of"] = retry_of
        else:
            self.current["submission"] = payload.get("submission")
            self._register(payload, self.current["id"])
        readers = fork_readers()
        self.cancelled = readers.cancelled = Event()
        try:
            Thread(
                target=self._execute, args=(current_language(), readers), daemon=False
            ).start()
        except RuntimeError as exc:
            readers.close()
            diagnostics.task(
                self.current["id"],
                "start",
                self.current["request_id"],
                status="failed",
                error=exc,
            )
            self.current = dict(
                self.current,
                status="failed",
                **error_fields(error("task_thread_unavailable")),
            )
            _remember(accepted, self.current, self.current)
        return self._snapshot()

    def control(self, action, task_id):
        with self.lock:
            if not self.current or self.current["id"] != task_id:
                raise error("task_changed", diagnostics.Conflict)
            if action == "cancel":
                if self.current["status"] == "running":
                    self.cancelled.set()
                    self.log.append({"at": _time(), "phase": "cancelling"})
                    self.current = dict(self.current, status="cancelling")
                task = self._snapshot()
            elif action == "retry-failed":
                if not self.failures:
                    raise error("task_no_failures")
                task = self._start(
                    dict(
                        self.payload,
                        retry=self.failures,
                        label=message("task_retry_failed"),
                    ),
                    task_id,
                )
            elif action == "retry":
                task = self._start(self.payload, task_id)
            else:
                raise error("task_control_invalid")
        return task_report.snapshot(task)

    def history(self, task_id):
        with self.lock:
            if not self.current or self.current["id"] != task_id:
                raise error("task_record_changed")
            return [localized(entry) for entry in self.log]

    def detail(self, task_id):
        with self.lock:
            if not self.current or self.current["id"] != task_id:
                raise error("task_record_changed")
            payload, task = self.payload, self._snapshot()
        return exports_history.task_detail(payload, task)

    def report(self, data):
        """按任务 ID 固定本次结果，避免读取到后来提交的任务。"""
        with self.lock:
            task, pages, payload, log = self.current, self.pages, self.payload, self.log
            if not task or data["id"] != task["id"] or "result" not in task:
                raise error("task_report_unavailable")
        return task_report.report(data, task, pages, payload, log)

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

    def _execute(self, language, readers):
        task_id, request_id = self.current["id"], self.current["request_id"]
        with readers, using_language(language), diagnostics.bind(task_id, request_id):
            self._run(task_id, request_id)

    def _deliver(self):
        options = {
            "capture": task_report.capture,
            "merge_history": self.merge_history,
            "layout_names": self.layout_names,
            "retry": "retry_of" in self.current,
        }
        with _storage(self.payload, self.library):
            if self.payload["kind"] == "batch":
                return batch.execute(
                    self.payload,
                    self._progress,
                    allow_processes=self.allow_processes,
                    **options,
                )
            with ExitStack() as stack:
                if self.allow_processes and self.payload.get("format") in {
                    "wav",
                    "both",
                }:
                    from ..app.file_jobs import Decoders

                    # 只提供按需启动的解码器。每组先扣除 OGG、已核实的成品和未勾选位置。
                    options["decoders"] = Decoders(stack)
                return selection.execute(self.payload, self._progress, **options)

    def _run(self, task_id, request_id):
        diagnostics.task(task_id, "started", request_id)
        try:
            result = self._deliver()
            rows = result.get("targets", [])
            failures = _failures(self.payload, rows)
            if not failures:
                self.merge_history.clear()
            pages = []
            for row in rows:
                if names := row.get("_layout_names"):
                    key = (
                        row["group"]
                        if self.payload["kind"] == "selection"
                        else submitted_target(row)
                    )
                    self.layout_names[key] = names
                task_report.capture(row, complete=True)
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
            state = {"status": "failed", **error_fields(exc)}
            diagnostics.task(task_id, "execute", request_id, status="failed", error=exc)
        diagnostics.task(task_id, "finished", request_id, status=state["status"])
        state["elapsed"] = int(monotonic() - self.started)
        _remember(self.payload, self.current, state)
        with self.lock:
            if "result" in state:
                self.pages = pages
                self.failures = failures
            result = state.get("result", state)
            self.log.append(
                {
                    "at": _time(),
                    "phase": "finished",
                    "status": state["status"],
                    "error": result.get("error"),
                    **{
                        key: result[key]
                        for key in ("error_code", "error_params")
                        if key in result
                    },
                }
            )
            self.current = dict(self.current, **state)
