"""首次确认客户端及存储位置，后续两项单独保存。迁移断点跨服务重启保留。"""

import os
from contextlib import ExitStack, contextmanager
from pathlib import Path
from threading import Lock, Thread

from ..app import diagnostics, migration, paths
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


def _prepare_default(config):
    """已确认的默认位置随程序移动，首次设置及暂停迁移时不创建。"""
    if config.get("moving") or config.get("root"):
        return None
    # 默认库已有内容时直接切换客户端，配置可以只有 client。
    if "root" not in config and not config.get("client"):
        return None
    try:
        if not paths.default_root().exists():
            paths.ensure_root(paths.validate("", writable=True))
    except (OSError, ValueError) as exc:
        # 允许用户从工作台改选位置，不能因默认位置不可用而退出服务。
        return _storage_issue(exc)
    return None


def _output(config, default_issue=None):
    """只核对目录和库标记。仅显式保存的路径才是固定的上次位置。"""
    root = config.get("root", "")
    try:
        layout = paths.validate(root)
    except (OSError, ValueError) as exc:
        # exports 被文件占用时，旁边的库仍有可能需要迁移。
        try:
            layout = paths.layout(root)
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
        previous = paths.layout(config.get("root", ""))
    except ValueError:
        return False
    source = Path(previous["library"])
    if paths.same_directory(source, Path(target["library"])):
        return False
    return migration.has_content(source)


def _with_client(config, source):
    """切换时保留此前已确认的路径和语言，版本始终重新读取。"""
    current = source["scope"]["client"]
    previous = dict(config.get("previous_clients", {}))
    if saved := config.get("client"):
        previous[saved] = config.get("locale")
    previous = {p: lang for p, lang in previous.items() if Path(p) != Path(current)}
    return {
        **config,
        "client": current,
        "locale": source["locale"],
        "previous_clients": previous,
    }


class Setup:
    def __init__(self):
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

    def initial(self, server, *, discover=True):
        config = paths.settings()
        saved = config.get("client")
        current = str(server.path) if server.path else saved
        # 本地启动和工作台设置只读配置。仅打开客户端选择器时枚举安装目录。
        clients = []
        if discover:
            remembered = dict(config.get("previous_clients", {}))
            if saved:
                remembered[saved] = config.get("locale")
            clients = sources.candidates(current, *remembered)
            locales = {Path(path): code for path, code in remembered.items()}
            for row in clients:
                locale = locales.get(Path(row["path"]))
                if locale in row["locales"]:
                    row["locale"] = locale
        preferred = next(
            (c for c in clients if Path(c["path"]) == Path(current or "")), None
        )
        layout, issue = _output(config, self._default_issue)
        try:
            stored = bool(
                layout["library"] and migration.has_content(layout["library"])
            )
        except (OSError, ValueError) as exc:
            # 仍允许打开设置查看原目录。真正改目录时必须再次通过迁移检查。
            stored, issue = False, _storage_issue(exc)
        onboarding = not saved and not stored
        return {
            "directories": {"desktop": picker.available(), "separator": os.sep},
            "clients": clients,
            "client": preferred,
            "gamePath": current,
            "explicitGame": bool(server.path),
            "locale": server.locale
            or (config.get("locale") if saved == current else None),
            "onboarding": onboarding,
            "configured": bool(
                saved and preferred and Path(saved) == Path(preferred["path"])
            ),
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
        target = paths.validate(root, writable=True)
        moving = _needs_move(paths.settings(), target)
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
        config = paths.settings()
        if config.get("moving"):
            if data:
                raise error("migration_unfinished")
            return self.start(server, config, None)

        action = data.get("action")
        if action == "library":
            return self._open_library(server, data.get("root"), config)
        if action == "output":
            if data.get("onboarding") is True and (
                config.get("client")
                or config.get("root", "") != data.get("previous_root")
            ):
                raise error("setup_already_completed")
            return self.change_output(server, data, config)
        if action not in (None, "client", "onboard"):
            raise error("setup_action_invalid")
        return self._open_client(server, data, action)

    @staticmethod
    def _open_library(server, root, config):
        """打开已有库只更换引用。与更改存储位置不同，绝不移动原件。"""
        if not isinstance(root, str) or not root.strip():
            raise error("library_folder_required")
        root = root.strip().strip('"')
        target = paths.validate(root)
        folder = Path(target["library"])
        if not (folder / "library.json").is_file():
            raise error("setup_library_not_found")
        if folder == Path(root) and paths.same_directory(
            folder, folder.parent / "library"
        ):
            root = str(folder.parent)
            target = paths.validate(root)
            if not paths.same_directory(Path(target["library"]), folder):
                raise error("library_nested")
        if paths.settings() != config:
            raise error("setup_changed")
        paths.save({**config, "root": root})
        server.path = server.locale = None
        return {"paths": target, "custom": root}

    def _open_client(self, server, data, action):
        source = sources.open_source(data.get("path"), data.get("locale"))
        # 打开客户端可能较慢。以此时的偏好为准，不把旧页面携带的存储位置写回。
        config = paths.settings()
        if config.get("moving"):
            raise error("migration_unfinished")
        layout, issue = _output(config, self._default_issue)
        onboarding = not config.get("client")
        if action is None:
            action = "client" if config.get("client") else "onboard"
        if action == "onboard":
            if not onboarding:
                raise error("setup_already_completed")
            return self.change_output(server, data, config, source)
        if onboarding and (issue or not migration.has_content(layout["library"])):
            raise error("setup_storage_refresh")
        if issue:
            raise error("setup_storage_required")
        paths.save(_with_client(config, source))
        server.path = server.locale = None
        return {"source": source, "paths": layout, "custom": config.get("root", "")}

    def change_output(self, server, data, config, source=None):
        if not isinstance(data.get("root"), str):
            raise error("setup_storage_invalid", TypeError)
        root = data["root"].strip().strip('"')
        target = paths.validate(root, writable=True)
        new = {**config, "root": root}
        if source:
            new = _with_client(new, source)
        if _needs_move(config, target):
            if data.get("onboarding") is True:
                raise error("storage_changed")
            return self.start(server, config, new, change_client=bool(source))
        paths.ensure_root(target)
        result = {"paths": target, "custom": root}
        latest = paths.settings()
        if latest.get("moving") or latest.get("root") != config.get("root"):
            raise error("storage_changed")
        if source:
            if latest != config:
                raise error("setup_already_completed")
            paths.save(new)
            server.path = server.locale = None
            result["source"] = source
        else:
            paths.save({**latest, "root": root})
        return result

    def start(self, server, config, next_settings, *, change_client=False):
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
                if change_client:
                    server.path = server.locale = None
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
