"""工作台 JSON 操作。先处理迁移和任务互斥，再分发到对应业务模块。"""

from contextlib import nullcontext

from ..app import diagnostics, paths, preflight
from ..messages import current_language, error
from . import (
    artwork,
    audio,
    batch,
    browse,
    exports_history,
    family,
    items,
    library,
    picker,
    preselection,
    profile,
    selection,
    sources,
)


def dispatch(server, route, data):
    setup = server.setup
    # 新任务固定页面解析后的语言。重试和历史重跑直接读取原任务，不能套用当前页的选择。
    if (
        route in {"start", "save-single", "export-preview"}
        and data.get("action", "export") == "export"
    ):
        data = dict(data, naming_language=current_language())
    match route:
        case "migration":
            return setup.snapshot()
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
                result = _request(server, route, data)
                if route in {"open", "open-manifest", "library"}:
                    server.previews.prepare_decoder()
                return result
    if route == "init":
        return {"moving": True}
    raise error("migration_running")


def _submit(server, route, data):
    setup, jobs = server.setup, server.jobs
    with setup.lock:
        if setup.state.get("status") == "running":
            raise error("migration_running")
        if setup.state.get("status") == "paused":
            raise error("migration_unfinished")
        if route in {"retry", "retry-failed"}:
            return jobs.control(route, data["id"])
        if route == "repeat":
            payload = exports_history.restore(data["id"], data.get("output"))
            payload["submission"] = data.get("submission")
            return jobs.start(payload)
        if "library_groups" in data:
            # 批量压缩只适用于库内勾选，不能覆盖另一份已明确提交的选择。
            if route != "start" or data.get("kind") != "selection" or "items" in data:
                raise error("invalid_workbench_request")
            data["items"] = library.unpack_selection(data.pop("library_groups"))
        if route == "start":
            if data.get("kind") == "selection" and data.get("action") != "export":
                raise error("selection_export_only")
            if data.get("kind") == "batch" and "items" in data:
                raise error("invalid_workbench_request")
            return jobs.start(data)
        jobs.reserve_single(data)
    # 单条另存只在设置锁内占位，实际交付不能阻止试听保存入队。
    return jobs.save_single(data)


def _access(server, route, data):
    """库索引与原件的读写各自限流，切换或迁移媒体库时必须等两者都退出。"""
    if route in {
        "init",
        "storage-preview",
        "hardlink-preview",
        "library",
        "library-usage",
        "export-preview",
    }:
        return server.setup.library_read
    if route in {"preview", "pcm"} and "library" in data.get("scope", {}):
        return server.setup.library_read
    if route == "portrait" and data.get("offline"):
        return server.setup.library_read
    if route in {"parameters", "pcm"} or (
        route == "profile-update" and data.get("active") is True
    ):
        return server.playback
    return nullcontext()


def _request(server, route, data):
    match route:
        case "manifest-versions":
            if data:
                raise error("invalid_workbench_request")
            return server.manifest_versions.list_versions()
        case "inspect-manifest":
            return preselection.inspect_manifest(server, data)
        case "open-manifest":
            return server.manifests.open(data, server)
        case (
            "init"
            | "storage-preview"
            | "hardlink-preview"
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
            return (
                batch.preview(data)
                if data.get("kind") == "batch"
                else selection.preview(data)
            )
        case "pcm" | "preview" | "preview-save" | "waveform" | "parameters":
            return _audio(server.previews, route, data)
        case "pick":
            return picker.pick(data["kind"])
        case "folder":
            return picker.show(data["path"], data.get("file"))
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
                server,
                discover=data.get("discover") is not False,
                accepted=data.get("accepted_preselection"),
            )
        case "storage-preview":
            return server.setup.preview(data["root"])
        case "hardlink-preview":
            if data.keys() not in ({"output"}, {"library", "output"}) or not all(
                isinstance(value, str) and "\0" not in value for value in data.values()
            ):
                raise error("invalid_workbench_request")
            # 设置页可检查未保存的库目录；实际提交永远按服务当前的媒体库复核。
            library = data.get("library")
            if library is None:
                library = paths.layout(use_output=False)["library"]
            status = preflight.hardlink_status(
                paths.local_path(library), paths.local_path(data["output"])
            )
            return {"status": status}
        case "inspect-client":
            return sources.inspect_client(data["path"])
        case "open":
            source = sources.open_source(data["path"], data.get("locale"))
            sources.cache_portraits(server.setup, source)
            server.manifests.cache.local.remember(source["scope"]["client"])
            return source


def _tasks(jobs, route, data):
    match route:
        case "task":
            return jobs.snapshot()
        case "exports":
            return exports_history.recent()
        case "task-detail":
            if ("id" in data) == ("task_id" in data):
                raise error("invalid_workbench_request")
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
        case "portrait":
            return sources.portrait(data)
        case "cover":
            return artwork.cover(data)
        case "item-icon":
            return items.icon(data)
        case "batch-music":
            return batch.music_skins(data)
        case "details":
            return sources.details(data)
        case "classic-champions":
            return sources.classic_champions(data)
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
            raise error("unknown_route")
