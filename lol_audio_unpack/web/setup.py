"""首次确认客户端及存储位置，后续两项单独保存。迁移断点跨服务重启保留。"""

from pathlib import Path
from threading import Lock, Thread

from ..app import diagnostics, migration, paths
from . import sources


def _output(config):
    """只核对目录和库标记，首次引导完成前不创建目录。"""
    root = config.get("root", "")
    try:
        layout = paths.validate(root)
    except (OSError, ValueError) as exc:
        # exports 被文件占用时，旁边的库仍有可能需要迁移。
        try:
            layout = paths.layout(root)
        except OSError, ValueError:
            layout = {"root": "", "output": "", "library": ""}
        return layout, str(exc)
    if (config.get("client") or root) and not Path(layout["root"]).is_dir():
        return layout, "上次使用的存储位置不存在，请确认或重新选择。"
    return layout, ""


class Setup:
    def __init__(self):
        self.lock = Lock()
        # 全库检索和统计单独串行，避免连续搜索占满两个播放通道。
        self.library_read = Lock()
        config = paths.settings(adopt=True)
        self.state = {"status": "paused"} if config.get("moving") else {}

    def initial(self, server, *, discover=True):
        config = paths.settings()
        saved = config.get("client")
        current = str(server.path) if server.path else saved
        # 本地启动和工作台设置只读配置。仅打开客户端选择器时枚举安装目录。
        clients = sources.candidates(current, saved) if discover else []
        preferred = next(
            (c for c in clients if Path(c["path"]) == Path(current or "")), None
        )
        layout, error = _output(config)
        try:
            stored = bool(
                layout["library"] and migration.has_content(layout["library"])
            )
        except (OSError, ValueError) as exc:
            # 仍允许打开设置查看原目录。真正改目录时必须再次通过迁移检查。
            stored, error = False, str(exc)
        onboarding = not saved and not stored
        return {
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
            "outputError": error,
            "stored": stored,
            "task": server.jobs.snapshot(),
        }

    def update(self, server, data):
        if (server.jobs.snapshot() or {}).get("status") in {"running", "cancelling"}:
            raise diagnostics.Conflict("请等待当前任务结束后再更改客户端或存储位置")
        config = paths.settings()
        if config.get("moving"):
            if data:
                raise ValueError("请先继续未完成的迁移")
            return self.start(server, config, None)

        action = data.get("action")
        if action == "library":
            # 打开已有库只更换引用。与更改存储位置不同，绝不移动原件。
            root = data.get("root")
            if not isinstance(root, str) or not root.strip():
                raise ValueError("请选择已有媒体库目录")
            root = root.strip().strip('"')
            target = paths.validate(root)
            folder = Path(target["library"])
            if not (folder / "library.json").is_file():
                raise ValueError(
                    "未找到媒体库，请选择含 library.json 的目录或它的存储目录"
                )
            if folder == Path(root) and folder.name.lower() == "library":
                root = str(folder.parent)
                target = paths.validate(root)
                if Path(target["library"]) != folder:
                    raise ValueError("媒体库不能嵌套在其他媒体库中")
            with self.library_read, server.playback, server.playback:
                if paths.settings() != config:
                    raise ValueError("其他窗口已更改设置，请刷新页面")
                paths.save({**config, "root": root})
                server.path = server.locale = None
            return {"paths": target, "custom": root}
        if action == "output":
            return self.change_output(server, data, config)
        if action not in (None, "client", "onboard"):
            raise ValueError("不支持此设置操作")
        if not data.get("locale"):
            raise ValueError("请选择音频语言")
        source = sources.open_source(data.get("path"), data["locale"])
        # 打开客户端可能较慢。以此时的偏好为准，不把旧页面携带的存储位置写回。
        config = paths.settings()
        if config.get("moving"):
            raise ValueError("请先继续未完成的迁移")
        layout, error = _output(config)
        onboarding = not config.get("client")
        if action is None:
            action = "client" if config.get("client") else "onboard"
        if action == "onboard":
            if not onboarding:
                raise ValueError("其他窗口已完成首次设置，请刷新页面")
            return self.change_output(server, data, config, source)
        if onboarding and (error or not migration.has_content(layout["library"])):
            raise ValueError("请刷新页面并先确认存储位置")
        if error:
            raise ValueError("请在工作台设置中确认存储位置")
        paths.save(
            {**config, "client": source["scope"]["client"], "locale": source["locale"]}
        )
        server.path = server.locale = None
        return {"source": source, "paths": layout, "custom": config.get("root", "")}

    def change_output(self, server, data, config, source=None):
        if not isinstance(data.get("root"), str):
            raise TypeError("请确认存储位置")
        root = data["root"].strip().strip('"')
        target = paths.validate(root)
        new = {**config, "root": root}
        if source:
            new.update(client=source["scope"]["client"], locale=source["locale"])
        try:
            previous = paths.layout(config.get("root", ""))
        except ValueError:
            previous = None
        if (
            previous
            and Path(previous["library"]) != Path(target["library"])
            and migration.has_content(previous["library"])
        ):
            return self.start(server, config, new, change_client=bool(source))
        paths.ensure_root(target)
        result = {"paths": target, "custom": root}
        latest = paths.settings()
        if latest.get("moving") or latest.get("root") != config.get("root"):
            raise ValueError("其他窗口已更改存储位置，请刷新页面")
        if source:
            if latest != config:
                raise ValueError("其他窗口已完成首次设置，请刷新页面")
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
            "message": "正在检查文件",
            "done": 0,
            "total": 0,
        }

        def progress(**changes):
            self.state = {**self.state, **changes}

        def work():
            try:
                with self.library_read, server.playback, server.playback:
                    if config != paths.settings():
                        raise ValueError("其他窗口已更改设置，请刷新页面")
                    migration.move(config, next_settings, progress)
                if change_client:
                    server.path = server.locale = None
                progress(status="done")
            except Exception as exc:  # noqa: BLE001  后台移动的错误要在原窗口展示。
                diagnostics.background("migration", number, exc)
                try:
                    status = "paused" if paths.settings().get("moving") else "failed"
                    reason = str(exc) or type(exc).__name__
                except (OSError, ValueError) as check_error:
                    # 无法读取断点时保持暂停，避免错误放开其他读写操作。
                    diagnostics.background("migration-state", number, check_error)
                    status = "paused"
                    reason = "无法核对迁移进度，请检查配置目录后重启工作台"
                progress(status=status, error=reason, request_id=number)

        try:
            Thread(target=work, daemon=False).start()
        except RuntimeError:
            self.state = previous
            raise
        return {"moving": True}
