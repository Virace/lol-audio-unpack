"""工作台 JSON 操作。先处理迁移和任务互斥，再分发到对应业务模块。"""

import os
import subprocess
import sys
from contextlib import nullcontext
from pathlib import Path

from ..app import diagnostics, paths
from . import (
    audio,
    batch,
    browse,
    exports_history,
    family,
    items,
    library,
    profile,
    selection,
    sources,
)


def dispatch(server, route, data):
    setup = server.setup
    match route:
        case "migration":
            return setup.state
        case "diagnostics":
            return diagnostics.settings(data)
        case "release":
            return server.previews.release(data["key"])
        case "setup":
            return setup.update(server, data)
        case "start" | "retry" | "retry-failed" | "repeat" | "save-single":
            return _submit(server, route, data)

    # 迁移期间直接响应页面。等待读取通道的请求可能跨过迁移起点，拿到后再核对。
    if not setup.moving:
        with _access(server, route, data):
            if not setup.moving:
                return _request(server, route, data)
    if route == "init":
        return {"moving": True}
    raise ValueError("正在迁移，请等待完成")


def _submit(server, route, data):
    setup, jobs = server.setup, server.jobs
    with setup.lock:
        if setup.state.get("status") == "running":
            raise ValueError("正在迁移，请等待完成")
        if setup.state.get("status") == "paused":
            raise ValueError("请继续迁移")
        if route in {"retry", "retry-failed"}:
            return jobs.control(route, data["id"])
        if route == "repeat":
            payload = exports_history.restore(data["id"], data.get("output"))
            payload["submission"] = data.get("submission")
            return jobs.start(payload)
        if route == "start":
            if data.get("kind") == "selection" and "library_groups" in data:
                data["items"] = library.unpack_selection(data.pop("library_groups"))
            return jobs.start(data)
        jobs.reserve_single(data)
    # 单条另存只在设置锁内占位，实际交付不能阻止试听保存入队。
    return jobs.save_single(data)


def _access(server, route, data):
    """库索引与原件的读写各自限流，切换或迁移媒体库时必须等两者都退出。"""
    if route in {"init", "library", "library-usage", "export-preview"}:
        return server.setup.library_read
    if route in {"preview", "pcm"} and "library" in data.get("scope", {}):
        return server.setup.library_read
    if route in {"parameters", "archive-favorite"} or (
        route == "profile-update" and data.get("active") is True
    ):
        return server.playback
    return nullcontext()


def _request(server, route, data):
    match route:
        case (
            "init"
            | "inspect-client"
            | "open"
            | "profile"
            | "profile-update"
            | "archive-favorite"
        ):
            return _settings(server, route, data)
        case (
            "task"
            | "exports"
            | "task-detail"
            | "clear-exports"
            | "report"
            | "log"
            | "cancel"
        ):
            return _tasks(server.jobs, route, data)
        case "library":
            return library.browse(data)
        case "library-usage":
            return library.usage()
        case "export-preview":
            return selection.preview(data)
        case "pcm" | "preview" | "preview-save" | "waveform" | "parameters":
            return _audio(server.previews, route, data)
        case "pick":
            return _pick_directory(data["kind"])
        case "folder":
            return _show_folder(data)
        case _:
            return _catalog(route, data)


def _settings(server, route, data):
    match route:
        case "profile":
            return {**profile.read(), "directory": str(paths.config_dir())}
        case "profile-update":
            return profile.update(data)
        case "archive-favorite":
            return profile.archive(data["key"])
        case "init":
            return server.setup.initial(
                server, discover=data.get("discover") is not False
            )
        case "inspect-client":
            return sources.inspect_client(data["path"])
        case "open":
            if not data.get("locale"):
                raise ValueError("请选择音频语言")
            source = sources.open_source(data["path"], data["locale"])
            sources.cache_portraits(server.setup, source)
            return source


def _tasks(jobs, route, data):
    match route:
        case "task":
            return jobs.snapshot()
        case "exports":
            return exports_history.recent()
        case "task-detail":
            if "id" in data:
                return exports_history.detail(data["id"])
            return jobs.detail(data["task_id"])
        case "clear-exports":
            return exports_history.clear()
        case "report":
            return jobs.report(data)
        case "log":
            return jobs.history(data["id"])
        case "cancel":
            return jobs.control(route, data["id"])


def _audio(previews, route, data):
    match route:
        case "parameters":
            return browse.parameters(data)
        case "pcm":
            return audio.probe(browse.preview_request(data))
        case "preview":
            return previews.register(data)
        case "preview-save":
            return previews.status(data["key"])
        case "waveform":
            clip = previews.get(data["key"])
            return clip.waveform() if clip else None


def _catalog(route, data):
    match route:
        case "batch-music":
            return batch.music_skins(data)
        case "details":
            return sources.details(data)
        case "skin-sharing":
            return browse.skin_sharing(data)
        case "skin-family":
            return family.family(data)
        case "family-media":
            return browse.family_media(data)
        case "items":
            return items.list_items(data)
        case "media" | "relations":
            return browse.directory_response(data, relations=route == "relations")
        case "ownership":
            return browse.ownership(data)
        case "locate":
            return browse.locate(data["scope"], data["id"])
        case _:
            raise ValueError("未识别的操作")


def _pick_directory(kind):
    if kind != "directory":
        raise ValueError("选择类型无效")
    proc = subprocess.run(
        [sys.executable, "-B", "-m", "lol_audio_unpack.web.picker"],
        check=False,
        capture_output=True,
    )
    if proc.returncode:
        raise RuntimeError("无法使用系统选择器，请直接粘贴本地路径")
    return proc.stdout.decode("utf-8")


def _show_folder(data):
    path = Path(data["path"])
    if not path.is_absolute() or not path.is_dir() or not hasattr(os, "startfile"):
        raise ValueError("无法在资源管理器中打开目录")
    path = path.resolve()
    name = data.get("file")
    if (
        name
        and Path(name).name == name
        and Path(name).suffix.lower() in {".wav", ".wem", ".ogg"}
        and (path / name).is_file()
    ):
        os.startfile(
            Path(os.environ["SystemRoot"]) / "explorer.exe",
            arguments=f'/select,"{path / name}"',
        )
    else:
        os.startfile(path)
    return True
