"""首次确认客户端及存储位置，后续两项单独保存。迁移断点跨服务重启保留。"""

import os
from contextlib import ExitStack, contextmanager
from pathlib import Path
from threading import Lock, Thread

from ..app import diagnostics, migration, paths, preferences
from ..app.library import encode, fingerprint
from ..lookup.query import audio_locale
from ..messages import error, error_fields, known_error_code, localized, message
from . import picker, sources

PLAYBACK_SLOTS = 2


def _storage_issue(exc):
    issue = error_fields(exc)
    if not known_error_code(exc):
        number = diagnostics.request_id()
        diagnostics.background("storage-check", number, exc)
        issue["request_id"] = number
    return issue


def _storage(root, config, *, writable=False):
    """成品目录可在导出时另选。此处只核对要打开的库，输出取同一份设置快照。"""
    layout = paths.validate(
        root, writable=writable, use_output=False, check_output=False
    )
    if config.get("output"):
        layout["output"] = config["output"]
    return layout


def _prepare_default(config):
    """已确认的默认位置随程序移动，首次设置及暂停迁移时不创建。"""
    # 单独配置游戏并不确认工作台的原件库位置。
    if config.get("moving") or "root" not in config or config["root"]:
        return None
    try:
        if not paths.default_root().exists():
            paths.ensure_root(_storage("", config, writable=True))
    except (OSError, ValueError) as exc:
        # 允许用户从工作台改选位置，不能因默认位置不可用而退出服务。
        return _storage_issue(exc)
    return None


def _output(config, default_issue=None):
    """只核对目录和库标记。仅显式保存的路径才是固定的上次位置。"""
    root = config.get("root", "")
    try:
        layout = _storage(root, config)
    except (OSError, ValueError) as exc:
        # 选择无效时仍要给设置页保留输入。
        try:
            layout = paths.layout(root, use_output=False)
            if config.get("output"):
                layout["output"] = config["output"]
        except OSError, ValueError:
            layout = {"root": "", "output": "", "library": ""}
        return layout, _storage_issue(exc)
    if not Path(layout["root"]).is_dir():
        if root:
            return layout, error_fields(error("previous_storage_missing"))
        if default_issue:
            return layout, localized(default_issue)
    return layout, None


def _needs_move(config, target):
    try:
        previous = paths.layout(config.get("root", ""), use_output=False)
    except ValueError:
        return False
    source = Path(previous["library"])
    if paths.same_directory(source, Path(target["library"])):
        return False
    return migration.has_content(source)


def _with_client(config, source):
    """切换时保留此前已确认的路径和语言，版本始终重新读取。"""
    return preferences.with_game(config, source["scope"]["client"], source["locale"])


def _revision(prefs):
    """只检查本次要修改的偏好。另一个窗口切游戏不应阻止本次选库。"""
    return {
        "game": fingerprint(encode([prefs.revision("game"), prefs.revision("locale")])),
        "storage": prefs.revision("root"),
    }


def _check_revision(prefs, data):
    if "settings_revision" not in data:
        return
    previous = data["settings_revision"]
    current = _revision(prefs)
    action = data.get("action")
    keys = {"game", "storage"}
    if action in ("library", "output"):
        keys = {"storage"}
    elif action == "client":
        keys = {"game"}
    if not isinstance(previous, dict) or any(
        previous.get(k) != current[k] for k in keys
    ):
        raise error("setup_changed", diagnostics.Conflict)


def _save(new, previous, data):
    """打开来源可能很慢，锁内再核窗口拿到的修订，旧窗口按实际改动的键保护。"""
    with preferences.edit() as prefs:
        _check_revision(prefs, data)
        prefs.save_storage(new, previous)
        return _revision(prefs)


def _clients(config, preset, *, discover):
    saved = config.get("client")
    remembered = dict(config.get("previous_clients", {}))
    if saved:
        remembered[saved] = config.get("locale")
    locales = {Path(path): code for path, code in remembered.items()}
    offer = preset.describe(saved) if preset else {}
    kind = offer.get("kind")
    current, locale = saved, config.get("locale")
    preferred = None
    if kind == "game":
        current = preset.game or saved
        try:
            preferred = sources.inspect_client(current)
            current = preferred["path"]
            locale = audio_locale(
                preset.locale or locales.get(Path(current)),
                preferred["locales"],
                required=True,
            )
            preferred["locale"] = locale
        except (OSError, ValueError, KeyError) as exc:
            # 原输入交还选择器。缺少配音时也保留已验证的目录和候选。
            offer["error"] = error_fields(exc)
            locale = None
    elif kind in {"cdn", "locale"}:
        current = locale = None
    clients = [preferred] if preferred else []
    if discover:
        clients = sources.candidates(saved, *remembered, inspected=preferred)
        for row in clients:
            path = Path(row["path"])
            code = locales.get(path)
            if row is not preferred and code in row["locales"]:
                row["locale"] = code
            if current and path == Path(current):
                preferred = row
    result = {
        "client": preferred,
        "clients": clients,
        "gamePath": current,
        "explicitGame": kind in {"game", "locale", "cdn"},
        "locale": locale,
        "configured": bool(
            saved and preferred and Path(saved) == Path(preferred["path"])
        ),
    }
    if offer:
        result["preselection"] = offer
    return result


class Setup:
    def __init__(self, preselection=None):
        self.preselection = preselection
        self.lock = Lock()
        # 全库检索和统计单独串行，避免连续搜索占满播放通道。
        self.library_read = Lock()
        config = paths.settings()
        self._default_issue = _prepare_default(config)
        self.state = {"status": "paused"} if config.get("moving") else {}

    @property
    def moving(self):
        return self.state.get("status") in {"paused", "running"}

    def snapshot(self):
        """不同页面可能同时轮询。只按本次请求重绘，不改迁移线程的状态。"""
        state = localized(self.state)
        if code := state.get("message_code"):
            return dict(state, message=message(code))
        return state

    @contextmanager
    def _exclusive(self, server):
        # 试听已持有播放通道，首个有效范围入队时还要取设置锁。
        # 先排空目录和播放，再取设置锁，避免切换库与入队互等。
        with self.library_read, ExitStack() as stack:
            for _ in range(PLAYBACK_SLOTS):
                stack.enter_context(server.playback)
            yield

    def initial(self, server, *, discover=True, accepted=None):
        prefs = preferences.read("storage")
        config = prefs.storage()
        consumed = self.preselection is not None and self.preselection.id == accepted
        preset = None if consumed else self.preselection
        clients = _clients(config, preset, discover=discover)
        if consumed:
            clients["accepted_preselection"] = accepted
        layout, issue = _output(config, self._default_issue)
        if preset and preset.output:
            layout["output"] = preset.output
        try:
            stored = bool(
                layout["library"] and migration.has_content(layout["library"])
            )
        except (OSError, ValueError) as exc:
            # 仍允许打开设置查看原目录。真正改目录时必须再次通过迁移检查。
            stored, issue = False, _storage_issue(exc)
        onboarding = "root" not in config and not stored
        if onboarding and not discover and not clients["explicitGame"]:
            # 旧页面按 gamePath 和 locale 直接打开，首次仍要确认库位置。
            clients["locale"] = None
        return {
            "directories": {"desktop": picker.available(), "separator": os.sep},
            **clients,
            "settings_revision": _revision(prefs),
            "onboarding": onboarding,
            "paths": layout,
            "default": str(paths.default_root()),
            "custom": config.get("root", ""),
            "outputError": issue["error"] if issue else "",
            "output_error": issue,
            "stored": stored,
            "task": server.jobs.snapshot(),
        }

    @staticmethod
    def preview(root):
        """预览与保存使用同一库布局和迁移条件。输入阶段只读，不创建目录。"""
        config = paths.settings()
        target = _storage(root, config, writable=True)
        moving = _needs_move(config, target)
        if moving and Path(target["library"], "library.json").exists():
            raise error("storage_library_exists")
        return {"paths": target, "moving": moving}

    def check_idle(self, server):
        """切换存储或重启开发服务前，确认没有正在提交的任务和原件。"""
        if self.state.get("status") == "running":
            raise error("migration_running")
        task = server.jobs.snapshot() or {}
        if task.get("side_busy"):
            raise error("setup_single_save_busy", diagnostics.Conflict)
        if server.previews.pending:
            raise error("setup_preview_busy")
        if task.get("status") in {"running", "cancelling"}:
            raise error("setup_task_busy", diagnostics.Conflict)

    def update(self, server, data):
        """已有任务时立即拒绝。排空读取期间仍可提交新任务，取得设置锁后必须复核。"""
        self.check_idle(server)
        with self._exclusive(server), self.lock:
            self.check_idle(server)
            result = self._apply(server, data)
            if "paths" in result:
                server.manifests.cache.library_generation = object()
            if source := result.get("source"):
                sources.cache_portraits(self, source)
            return result

    def _apply(self, server, data):
        prefs = preferences.read("storage")
        config = prefs.storage()
        if config.get("moving"):
            if data:
                raise error("migration_unfinished")
            return self.start(server, config, None)

        action = data.get("action")
        _check_revision(prefs, data)
        if action == "library":
            return self._open_library(data, config)
        if action == "output":
            if data.get("onboarding") is True and (
                "root" in config or config.get("root", "") != data.get("previous_root")
            ):
                raise error("setup_already_completed")
            return self.change_output(server, data, config)
        if action not in (None, "client", "onboard"):
            raise error("setup_action_invalid")
        return self._open_client(server, data, action, config)

    @staticmethod
    def _open_library(data, config):
        """打开已有库只更换引用。与更改存储位置不同，绝不移动原件。"""
        root = data.get("root")
        if not isinstance(root, str) or not root.strip():
            raise error("library_folder_required")
        root = root.strip().strip('"')
        target = _storage(root, config)
        folder = Path(target["library"])
        if not (folder / "library.json").is_file():
            raise error("setup_library_not_found")
        if folder == Path(root) and paths.same_directory(
            folder, folder.parent / "library"
        ):
            root = str(folder.parent)
            target = _storage(root, config)
            if not paths.same_directory(Path(target["library"]), folder):
                raise error("library_nested")
        revision = _save({**config, "root": root}, config, data)
        return {"paths": target, "custom": root, "settings_revision": revision}

    def _open_client(self, server, data, action, previous):
        source = sources.open_source(data.get("path"), data.get("locale"))
        # 打开客户端可能较慢。以此时的偏好为准，不把旧页面携带的存储位置写回。
        config = paths.settings()
        if config.get("moving"):
            raise error("migration_unfinished")
        layout, issue = _output(config, self._default_issue)
        onboarding = "root" not in config and (
            issue is not None or not migration.has_content(layout["library"])
        )
        if action is None:
            action = "onboard" if onboarding else "client"
        if action == "onboard":
            if not onboarding:
                raise error("setup_already_completed")
            return self.change_output(server, data, previous, source)
        if onboarding:
            raise error("setup_storage_refresh")
        if issue:
            raise error("setup_storage_required")
        revision = _save(_with_client(previous, source), previous, data)
        return {
            "source": source,
            "paths": layout,
            "custom": config.get("root", ""),
            "settings_revision": revision,
        }

    def change_output(self, server, data, config, source=None):
        if not isinstance(data.get("root"), str):
            raise error("setup_storage_invalid", TypeError)
        root = data["root"].strip().strip('"')
        target = _storage(root, config, writable=True)
        new = {**config, "root": root}
        if source:
            new = _with_client(new, source)
        if _needs_move(config, target):
            if data.get("onboarding") is True:
                raise error("storage_changed")
            return self.start(server, config, new)
        paths.ensure_root(target)
        result = {"paths": target, "custom": root}
        latest = paths.settings()
        if latest.get("moving") or latest.get("root") != config.get("root"):
            raise error("storage_changed")
        if source:
            result["source"] = source
        result["settings_revision"] = _save(new, config, data)
        return result

    def start(self, server, config, next_settings):
        number = diagnostics.request_id()
        previous = self.state
        self.state = {
            "status": "running",
            "message": message("migration_checking"),
            "message_code": "migration_checking",
            "done": 0,
            "total": 0,
        }

        def progress(**changes):
            self.state = {**self.state, **changes}

        def work():
            try:
                with self._exclusive(server):
                    if config != paths.settings():
                        raise error("setup_changed")
                    migration.move(config, next_settings, progress)
                    server.manifests.cache.library_generation = object()
                progress(status="done")
            except Exception as exc:  # noqa: BLE001  后台移动的错误要在原窗口展示。
                diagnostics.background("migration", number, exc)
                try:
                    status = "paused" if paths.settings().get("moving") else "failed"
                    issue = error_fields(exc)
                except (OSError, ValueError) as check_error:
                    # 无法读取断点时保持暂停，避免错误放开其他读写操作。
                    diagnostics.background("migration-state", number, check_error)
                    status = "paused"
                    issue = error_fields(error("migration_state_unavailable"))
                progress(status=status, request_id=number, **issue)

        try:
            Thread(target=work, daemon=False).start()
        except RuntimeError as exc:
            self.state = previous
            raise error("migration_start_failed", RuntimeError) from exc
        return {"moving": True}
