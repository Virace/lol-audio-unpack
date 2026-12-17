"""客户端和输出目录一起确认。迁移中只允许查询进度，断点跨服务重启保留。"""

from pathlib import Path
from threading import Lock, Thread

from ..app import migration, paths
from . import sources


class Setup:
    def __init__(self):
        self.lock = Lock()
        self.state = {"status": "paused"} if paths.settings().get("moving") else {}

    def initial(self, server):
        config = paths.settings()
        saved = config.get("client")
        current = str(server.path) if server.path else saved
        clients = sources.candidates(current, saved)
        preferred = next(
            (c for c in clients if Path(c["path"]) == Path(current or "")), None
        )
        if current and not preferred:
            try:
                preferred = sources.inspect_client(current)
            except OSError, ValueError:
                pass
        root = config.get("root", "")
        try:
            layout = paths.layout(root)
        except ValueError:
            layout = {"root": "", "output": "", "library": ""}
        return {
            "clients": clients,
            "client": preferred,
            "locale": server.locale
            or (config.get("locale") if saved == current else None),
            "configured": bool(
                saved
                and preferred
                and Path(saved) == Path(preferred["path"])
                and layout["root"]
            ),
            "paths": layout,
            "default": str(paths.default_root()),
            "custom": root,
            "stored": bool(
                layout["library"] and migration.has_content(layout["library"])
            ),
            "task": server.jobs.snapshot(),
        }

    def update(self, server, data):
        if (server.jobs.snapshot() or {}).get("status") in {"running", "cancelling"}:
            raise ValueError("当前任务结束后再更改目录")
        config = paths.settings()
        if config.get("moving"):
            return self.start(server, config, None)
        if not data.get("locale"):
            raise ValueError("请选择音频语言")
        source = sources.open_source(data["path"], data["locale"])
        root = data["root"].strip().strip('"')
        target = paths.validate(root)
        new = {
            "root": root,
            "client": source["scope"]["client"],
            "locale": source["locale"],
        }
        try:
            previous = paths.layout(config.get("root", ""))
        except ValueError:
            previous = None
        if (
            previous
            and Path(previous["library"]) != Path(target["library"])
            and migration.has_content(previous["library"])
        ):
            return self.start(server, config, new)
        paths.ensure_root(target)
        paths.save(new)
        server.path = server.locale = None
        return {"source": source, "paths": target, "custom": root}

    def start(self, server, config, next_settings):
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
                with server.playback, server.playback:
                    migration.move(config, next_settings, progress)
                server.path = server.locale = None
                progress(status="done")
            except Exception as exc:  # noqa: BLE001  后台移动的错误要在原窗口展示。
                progress(
                    status="paused" if paths.settings().get("moving") else "failed",
                    error=str(exc),
                )

        Thread(target=work, daemon=False).start()
        return {"moving": True}
