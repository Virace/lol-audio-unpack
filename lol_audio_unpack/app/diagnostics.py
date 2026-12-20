"""本机工作台诊断。只记录排错所需的标识、阶段及调用位置，不保存请求正文。"""

import json
import logging
import re
import sys
from contextlib import contextmanager
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock, local
from time import perf_counter
from uuid import uuid4

from ..messages import error as user_error
from ..messages import known_error_code, message
from . import paths
from .library import directory

_lock = Lock()
_request = local()
_issue = ""
_terminal_language = "zh"
_LEVELS = {
    "error": logging.ERROR,
    "warning": logging.WARNING,
    "info": logging.INFO,
    "debug": logging.DEBUG,
}
_POLLING = {"task", "migration", "waveform", "preview-save"}
_OPERATIONS = {
    "setup",
    "start",
    "cancel",
    "retry",
    "retry-failed",
    "repeat",
    "save-single",
    "clear-exports",
}
_logger = logging.getLogger(__name__)
_logger.setLevel(logging.WARNING)
_logger.propagate = False


class Conflict(ValueError):
    """正常的任务互斥冲突，可在页面同步状态后重试。"""


def _folder(*, create=False):
    root = paths.config_dir()
    if create:
        root.mkdir(parents=True, exist_ok=True)
    return directory(root / "logs", create=create)


def _warning(error):
    global _issue
    kind = type(error).__name__
    if kind != _issue:
        _issue = kind
        try:
            if sys.stderr:
                print(
                    message(
                        "diagnostics_unavailable",
                        language=_terminal_language,
                        kind=kind,
                    ),
                    file=sys.stderr,
                )
        except OSError, ValueError:
            pass


class _LogFile(RotatingFileHandler):
    def _open(self):
        path = Path(self.baseFilename)
        directory(path.parent)
        if path.is_symlink() or (path.exists() and path.stat().st_nlink != 1):
            raise user_error("log_link")
        return super()._open()

    def handleError(self, record):
        # 日志盘空间不足等错误不能阻止任务发布终态。
        _warning(sys.exception())


def _level(value):
    if not isinstance(value, str) or value not in _LEVELS:
        raise user_error("log_level_invalid")
    return _LEVELS[value]


def configure(language="zh"):
    """兼容旧开关，等用户下次保存时再按等级写入配置。"""
    global _terminal_language
    _terminal_language = language
    _logger.setLevel(logging.WARNING)
    try:
        file = paths.config_dir() / "diagnostics.json"
        if file.is_symlink():
            raise user_error("log_settings_link")
        if file.is_file():
            config = json.loads(file.read_bytes())
            if not isinstance(config, dict):
                raise user_error("log_settings_invalid")
            default = "debug" if config.get("detailed") is True else "warning"
            _logger.setLevel(_level(config.get("level", default)))
    except (OSError, ValueError) as exc:
        _warning(exc)


def settings(data):
    global _issue
    level = _level(data["level"]) if "level" in data else None
    with _lock:
        folder = _folder(create=data.get("prepare") is True or level is not None)
        if level is not None:
            file = folder.parent / "diagnostics.json"
            if file.is_symlink():
                raise user_error("log_settings_link")
            with NamedTemporaryFile(dir=file.parent, delete_on_close=False) as temp:
                temp.write(json.dumps({"level": data["level"]}).encode())
                temp.close()
                Path(temp.name).replace(file)
            _logger.setLevel(level)
            _issue = ""
        return {
            "folder": str(folder),
            "level": logging.getLevelName(_logger.level).lower(),
            "issue": message("diagnostics_unavailable", kind=_issue) if _issue else "",
            "issue_type": _issue,
        }


def begin():
    _request.id = uuid4().hex[:12]
    _request.started = perf_counter()
    return _request.id


def request_id():
    """任务提交时取一次，随后由任务携带到工作线程。"""
    if context := getattr(_request, "task", None):
        return context[1]
    return getattr(_request, "id", None) or uuid4().hex[:12]


@contextmanager
def bind(task_id, request_id):
    """只在当前任务执行期间，把深层已捕获的异常关联回原请求。"""
    previous = getattr(_request, "task", None)
    _request.task = (task_id, request_id)
    try:
        yield
    finally:
        _request.task = previous


def caught(phase, error):
    if context := getattr(_request, "task", None):
        task(context[0], phase, context[1], error=error)


def _exception(error):
    # 异常正文、源码和局部变量均可能含用户路径或媒体内容，只留异常类型与栈帧。
    frames = []
    tb = error.__traceback__
    while tb:
        code = tb.tb_frame.f_code
        frames.append(f"{Path(code.co_filename).name}:{tb.tb_lineno} {code.co_name}")
        tb = tb.tb_next
    info = {"error": type(error).__name__, "stack": frames[-24:]}
    if code := known_error_code(error):
        info["error_code"] = code
    if isinstance(error, OSError):
        info["errno"] = error.errno
    return info


def _write(event, number, error=None, *, level=logging.ERROR, **fields):
    if not _logger.isEnabledFor(level):
        return
    try:
        row = dict(
            at=datetime.now().astimezone().isoformat(timespec="milliseconds"),
            level=logging.getLevelName(level).lower(),
            request_id=number,
            event=event,
            **fields,
        )
        if isinstance(error, BaseException):
            row.update(_exception(error))
        with _lock:
            if not _logger.handlers:
                _logger.addHandler(
                    _LogFile(
                        _folder(create=True) / "workbench.log",
                        maxBytes=2 * 1024 * 1024,
                        backupCount=2,
                        encoding="utf-8",
                        delay=True,
                    )
                )
            _logger.log(level, json.dumps(row, ensure_ascii=False))
    except (OSError, ValueError) as exc:
        _warning(exc)


def http(route, status, error=None):
    if status == 409:
        level = logging.WARNING
    elif status >= 400 or error is not None:
        level = logging.ERROR
    elif route in _POLLING:
        # 连续成功的轮询无助于排错，失败则按上面的异常分支保留。
        return
    else:
        level = logging.INFO if route in _OPERATIONS else logging.DEBUG
    details = {}
    if status == 409 and error is not None and (code := known_error_code(error)):
        details["error_code"] = code
    if _logger.isEnabledFor(logging.DEBUG):
        details["ms"] = round((perf_counter() - _request.started) * 1000, 2)
    _write(
        "conflict" if status == 409 else "request",
        request_id(),
        None if status == 409 else error,
        level=level,
        route=route if re.fullmatch(r"[a-z-]{1,48}", route) else "unknown",
        status=status,
        **details,
    )


def task(task_id, phase, request_id, *, status=None, error=None):
    if error is not None or status == "failed":
        level = logging.ERROR
    elif status == "partial":
        level = logging.WARNING
    elif phase in ("started", "finished"):
        level = logging.INFO
    else:
        level = logging.DEBUG
    _write(
        "task", request_id, error, level=level, task=task_id, phase=phase, status=status
    )


def background(operation, request_id, error):
    _write("background", request_id, error, operation=operation)


def page_error(data):
    """仅接受脚本位置及异常类别，不把浏览器传来的任意正文写入日志。"""
    frames = data.get("frames")
    name = data.get("name")
    if not isinstance(frames, list) or not isinstance(name, str):
        raise user_error("page_report_invalid", TypeError)
    page = data.get("page")
    number = request_id()
    _write(
        "page",
        number,
        page=page if page in ("find", "favorites", "batch") else "unknown",
        kind="promise" if data.get("kind") == "promise" else "error",
        name=name if re.fullmatch("[A-Za-z]{1,32}", name) else "Error",
        stack=[
            f
            for f in frames[:10]
            if isinstance(f, str)
            and re.fullmatch(r"[\w-]{1,48}\.js:\d{1,8}:\d{1,8}", f)
        ],
    )
    return {"request_id": number}
