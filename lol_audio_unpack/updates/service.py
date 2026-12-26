"""按安装保存本体更新偏好、已验签的历史下限和检查状态。网络操作不占用写事务。"""

import atexit
import json
import sqlite3
import sys
from contextlib import closing, contextmanager, suppress
from http.client import HTTPException
from threading import Thread
from time import time
from uuid import uuid4

from ..app import diagnostics, paths, portable
from ..messages import error, error_fields, known_error_code
from . import network
from .check import DAY, Checker, failure, installed, stamp


def _fresh(install):
    return {
        "identity": install.identity,
        "revision": "initial",
        "auto_check": True,
        "route": {"selected": "github", "prefix": None},
        "reminder": {"skipped_version": None, "remind_after": None},
        "pending": None,
        "started": 0,
        "expires": 0,
        "success": 0,
        "code": None,
        "checked": {},
        "baselines": {},
    }


def _clear(state):
    state.update(pending=None, started=0, success=0, expires=0, code=None, checked={})


@contextmanager
def _transaction(install, *, timeout=1, owner=None):
    """只锁定本机状态变更，租约过期或换线后丢弃旧检查，进程意外退出不会永久占用。"""
    try:
        folder = paths.config_dir()
        paths.ensure_config(folder)
        path = folder / "v4-updates.sqlite3"
        if path.is_symlink() or path.is_junction():
            raise OSError
        with closing(portable.connect(path, timeout=timeout)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "CREATE TABLE IF NOT EXISTS updates(id INTEGER PRIMARY KEY, data TEXT NOT NULL)"
            )
            row = db.execute("SELECT data FROM updates WHERE id=1").fetchone()
            state = json.loads(row[0]) if row else _fresh(install)
            # 迟到的结果和退出清理都不能切换安装身份或撤销其他进程的检查。
            if owner is not None and (
                state["pending"] != owner or state["identity"] != install.identity
            ):
                yield None
                return
            if state["identity"] != install.identity:
                _clear(state)
                state.update(identity=install.identity, revision=uuid4().hex)
            if state["pending"] and not 0 <= time() - state["started"] < 60:
                state.update(
                    pending=None, code="lau_update_failed", revision=uuid4().hex
                )
            yield state
            data = json.dumps(state, ensure_ascii=False, separators=(",", ":"))
            if not row or data != row[0]:
                db.execute("INSERT OR REPLACE INTO updates VALUES (1,?)", (data,))
    except (OSError, sqlite3.Error, KeyError, TypeError, ValueError) as exc:
        if known_error_code(exc) in {
            "invalid_workbench_request",
            "lau_update_changed",
            "lau_update_notes_failed",
        }:
            raise
        raise error("lau_update_save_failed") from exc


def _invalid():
    raise error("invalid_workbench_request")


def _route(data):
    if not isinstance(data, dict) or not isinstance(data.get("id"), str):
        _invalid()
    selected = data["id"]
    custom = selected == "custom"
    if data.keys() != ({"id", "prefix"} if custom else {"id"}):
        _invalid()
    try:
        prefix = network.custom_prefix(data["prefix"], resolve=True) if custom else None
        network.base({"selected": selected, "prefix": prefix})
    except ValueError, OSError:
        _invalid()
    return selected, prefix


def _validate(operation, data):
    if operation in ("lau-update-status", "check-lau-update"):
        if data:
            _invalid()
        return None
    if not isinstance(data.get("revision"), str) or not data["revision"]:
        _invalid()
    if operation == "lau-update-settings":
        if (
            not data.keys() <= {"revision", "auto_check", "route"}
            or len(data) < 2
            or type(data.get("auto_check", True)) is not bool
        ):
            _invalid()
        return _route(data["route"]) if "route" in data else None
    fields = {"revision", "version"}
    if operation == "lau-update-reminder":
        fields.add("action")
        if data.get("action") not in ("later", "skip", "reset"):
            _invalid()
    if data.keys() != fields or not isinstance(data["version"], str):
        _invalid()


def _settings(state, data, route):
    if route:
        selected, prefix = route
        new = {"selected": selected, "prefix": prefix or state["route"]["prefix"]}
        if new != state["route"]:
            _clear(state)
            state["route"] = new
    if "auto_check" in data:
        state["auto_check"] = data["auto_check"]
    state["revision"] = uuid4().hex


def _changed():
    raise error("lau_update_changed", diagnostics.Conflict)


class Updates:
    def __init__(self, install):
        self.install = install
        self.checker = Checker(install)
        self._pending_token = None

    def interrupt(self):
        """正常退出时释放本进程未完成的检查。锁忙或异常退出仍由租约兜底。"""
        token = self._pending_token
        if token is None:
            return
        with (
            suppress(OSError, ValueError),
            _transaction(self.install, timeout=0, owner=token) as state,
        ):
            if state is not None:
                state.update(
                    pending=None, code="lau_update_failed", revision=uuid4().hex
                )

    def _snapshot(self, state):
        checking = bool(state["pending"])
        stale = bool(state["success"] and time() >= state["expires"])
        result = release = asset = details = None
        notes = ""
        code = state["code"]
        if not checking:
            if not code and state["success"] and not stale:
                try:
                    result, release, asset, notes = self.checker.inspect(
                        state, online=False
                    )
                except (ValueError, TypeError, KeyError, RecursionError) as exc:
                    code = failure(exc)
            if code:
                result = "offline" if code == "lau_update_offline" else "failed"
                details = error_fields(error(code))
        route = state["route"]
        revision = state["revision"] + ("-stale" if stale else "")
        return {
            "phase": "checking" if checking else "idle",
            "result": result,
            "revision": revision,
            "last_success_at": stamp(state["success"]),
            "stale": stale,
            "auto_check": state["auto_check"],
            "channel": self.install.channel,
            "platform": self.install.platform,
            "package": self.install.package,
            "route": dict(route, options=network.options(route, self.install.channel)),
            "reminder": state["reminder"],
            "release": release,
            "asset": asset,
            "error": details,
        }, notes

    def request(self, operation, data):
        route = _validate(operation, data)
        if operation == "check-lau-update":
            return self.start()
        with _transaction(self.install) as state:
            status, notes = self._snapshot(state)
            if operation == "lau-update-status":
                return status
            if data["revision"] != status["revision"]:
                _changed()
            if operation == "lau-update-settings":
                _settings(state, data, route)
            else:
                if (
                    not status["release"]
                    or status["release"]["version"] != data["version"]
                ):
                    _changed()
                if operation == "lau-update-notes":
                    if not notes:
                        raise error("lau_update_notes_failed")
                    return {"text": notes}
                action = data["action"]
                state["reminder"] = {
                    "skipped_version": data["version"] if action == "skip" else None,
                    "remind_after": stamp(time() + DAY) if action == "later" else None,
                }
                state["revision"] = uuid4().hex
            return self._snapshot(state)[0]

    def start(self, *, automatic=False, language=None):
        with _transaction(self.install, timeout=0 if automatic else 1) as state:
            if state["pending"] or (
                automatic
                and (not state["auto_check"] or time() - state["started"] < DAY)
            ):
                return self._snapshot(state)[0]
            token = uuid4().hex
            state.update(pending=token, started=int(time()), revision=token, code=None)
            status = self._snapshot(state)[0]
            self._pending_token = token
        Thread(target=self._run, args=(state, token, language), daemon=True).start()
        return status

    def _run(self, work, token, language):
        try:
            self.checker.inspect(work, online=True)
            code = None
        except (
            OSError,
            HTTPException,
            ValueError,
            KeyError,
            AttributeError,
            TypeError,
            RecursionError,
        ) as exc:
            # 网络、格式和验证器故障均不得改变业务操作或泄露服务器原文。
            code = failure(exc)
        try:
            with _transaction(self.install, owner=token) as state:
                if state is None or state["pending"] != token:
                    return
                state.update(pending=None, code=code, revision=uuid4().hex)
                if not code:
                    for key in ("baselines", "checked", "success", "expires"):
                        state[key] = work[key]
                status = self._snapshot(state)[0]
                self._pending_token = None
            if language and status["auto_check"]:
                self._notify(status, language)
        except OSError, ValueError:
            return

    def _notify(self, status, language):
        reminder = status["reminder"]
        if (
            status["result"] != "available"
            or not sys.stderr
            or not sys.stderr.isatty()
            or reminder["skipped_version"] == status["release"]["version"]
            or (reminder["remind_after"] or "") > stamp(time())
        ):
            return
        label = "发现新版" if language == "zh" else "Update available"
        print(
            f"\033[33m{label} {self.install.version} -> {status['release']['version']}  {status['asset']['download_url']}\033[0m",
            file=sys.stderr,
            flush=True,
        )

    def automatic(self, language):
        try:
            status = self.start(automatic=True, language=language)
            if language and status["auto_check"]:
                self._notify(status, language)
        except OSError, ValueError, RuntimeError:
            return


def launch(language, *, cli=False):
    install = installed()
    if install:
        updates = Updates(install)
        atexit.register(updates.interrupt)
        if updates.checker.keys:
            # 短命令也能读到已有结果。遇到写锁立即跳过，只有网络请求另起后台线程。
            if cli:
                updates.automatic(language)
            else:
                Thread(target=updates.automatic, args=(language,), daemon=True).start()
        return updates
