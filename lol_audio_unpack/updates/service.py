"""工作台、命令行和自动检查共用的更新操作。联网不占用配置锁或数据库写事务。"""

import atexit
import sys
from contextlib import suppress
from http.client import HTTPException
from threading import Thread
from time import monotonic, sleep, time
from uuid import uuid4

from ..app import diagnostics
from ..messages import error, error_fields
from . import history, network
from .check import DAY, Checker, failure, installed, stamp
from .formats import version_order
from .history import transaction as _transaction

_fresh = history.fresh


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
            not data.keys() <= {"revision", "auto_check", "route", "channel"}
            or len(data) < 2
            or type(data.get("auto_check", True)) is not bool
            or ("channel" in data and data["channel"] not in history.CHANNELS)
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
    changes = {}
    if route:
        selected, prefix = route
        new = {"selected": selected, "prefix": prefix or state["route"]["prefix"]}
        if new != state["route"]:
            history.clear(state)
            state["route"] = new
            changes["update.route"] = new
    if "auto_check" in data:
        state["auto_check"] = data["auto_check"]
        changes["update.auto_check"] = data["auto_check"]
    if "channel" in data:
        changes["update.channel"] = data["channel"]
    return changes


def _changed():
    raise error("lau_update_changed", diagnostics.Conflict)


class Updates:
    def __init__(self, install):
        self.install = install
        self.checker = Checker(install)
        self._owned = {}

    def interrupt(self):
        """正常退出时释放本进程未完成的检查。锁忙或异常退出仍由租约兜底。"""
        for token in self._owned.copy():
            self._release(token)

    def _release(self, token):
        channel = self._owned.pop(token, None)
        if channel is None:
            return
        with (
            suppress(OSError, ValueError),
            _transaction(
                self.install, timeout=0, owner=token, channel=channel
            ) as state,
        ):
            if state is not None and state["pending"] == token:
                history.finish(state, "lau_update_failed")

    def _snapshot(self, state, *, allow_downgrade=False):
        checking = bool(state["pending"])
        success = state["success"]
        stale = bool(
            success and not success <= time() < min(state["expires"], success + DAY)
        )
        result = release = asset = details = None
        notes = ""
        code = state["code"]
        if not checking:
            if not code and state["success"] and not stale:
                try:
                    result, release, asset, notes = self.checker.inspect(
                        state, online=False
                    )
                    # 旧工作台将所有 available 展示为新版。只有能明确说明降版的手查入口提供链接。
                    if release and not allow_downgrade and self.downgrade(release):
                        result, release, asset, notes = "no_match", None, None, ""
                except (ValueError, TypeError, KeyError, RecursionError) as exc:
                    code = failure(exc)
            if code:
                result = "offline" if code == "lau_update_offline" else "failed"
                details = error_fields(error(code))
        route = state["route"]
        return {
            "phase": "checking" if checking else "idle",
            "result": result,
            "revision": history.revision(state, stale),
            "last_success_at": stamp(state["success"]),
            "stale": stale,
            "auto_check": state["auto_check"],
            "channel": state["channel"],
            "platform": self.install.platform,
            "package": self.install.package,
            "route": dict(route, options=network.options(route, state["channel"])),
            "reminder": state["reminder"],
            "release": release,
            "asset": asset,
            "error": details,
        }, notes

    def downgrade(self, release):
        return version_order(release["version"]) < version_order(self.install.version)

    def _save_settings(self, data, route):
        def edit(state):
            current = self._snapshot(state)[0]["revision"]
            if data["revision"] != current and not history.concurrent_preferences(
                current, data
            ):
                _changed()
            return _settings(state, data, route)

        try:
            return self._snapshot(history.save_preferences(self.install, edit))[0]
        except diagnostics.Conflict:
            raise
        except OSError, ValueError:
            raise error("lau_update_save_failed") from None

    def request(self, operation, data):
        route = _validate(operation, data)
        if operation == "check-lau-update":
            return self.start()
        if operation == "lau-update-settings":
            return self._save_settings(data, route)
        with _transaction(self.install) as state:
            status, notes = self._snapshot(state)
            if operation == "lau-update-status":
                return status
            if data["revision"] != status["revision"]:
                _changed()
            if not status["release"] or status["release"]["version"] != data["version"]:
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

    def _claim(self, *, automatic=False, channel=None):
        with _transaction(
            self.install, timeout=0 if automatic else 1, channel=channel
        ) as state:
            if state["pending"] or (
                automatic
                and (not state["auto_check"] or time() - state["started"] < DAY)
            ):
                return None, state["pending"], self._snapshot(state)[0]
            token = uuid4().hex
            state.update(pending=token, started=int(time()), revision=token, code=None)
            status = self._snapshot(state)[0]
        self._owned[token] = state["channel"]
        return state, token, status

    def start(self, *, automatic=False, language=None):
        state, token, status = self._claim(automatic=automatic)
        if state is not None:
            try:
                Thread(
                    target=self._run, args=(state, token, language), daemon=True
                ).start()
            except RuntimeError:
                self._release(token)
                raise
        return status

    def check(self, channel=None):
        """终端手查等待同一渠道、线路和安装的本次结果，不读取下一次检查的链接。"""
        work, token, status = self._claim(channel=channel)
        try:
            if work is not None:
                return self._run(work, token, None, cli=True)
            return self._wait(token, status["channel"])
        except (OSError, ValueError) as exc:
            # 失败仍报告最初选择的渠道，不能回退到安装渠道或中途切换的新偏好。
            return dict(status, phase="idle", result="failed", error=error_fields(exc))
        finally:
            if work is not None:
                self._release(token)

    def _wait(self, token, channel):
        deadline = monotonic() + history.LEASE
        while monotonic() < deadline:
            with _transaction(self.install, channel=channel) as state:
                if state["pending"] != token:
                    if state.get("completed") != token or state["pending"]:
                        _changed()
                    return self._snapshot(state, allow_downgrade=True)[0]
            sleep(0.1)
        raise error("lau_update_failed")

    def _run(self, work, token, language, *, cli=False):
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
            with _transaction(
                self.install, owner=token, channel=work["channel"]
            ) as state:
                if state is None or state["pending"] != token:
                    self._owned.pop(token, None)
                    if cli:
                        _changed()
                    return
                history.finish(state, code)
                if not code:
                    for key in ("baselines", "checked", "success", "expires"):
                        state[key] = work[key]
                status = self._snapshot(state, allow_downgrade=cli)[0]
            self._owned.pop(token, None)
            if language and status["auto_check"]:
                self._notify(status, language)
            return status
        except OSError, ValueError:
            if cli:
                raise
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
