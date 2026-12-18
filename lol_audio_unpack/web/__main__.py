"""仅服务本机工作台。静态文件、浏览请求和写入任务使用独立入口。"""

import argparse
import json
import os
import subprocess
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import BoundedSemaphore

from ..app import diagnostics, paths
from . import audio, browse, exports_history, library, profile, sources
from .jobs import Jobs
from .setup import Setup

STATIC = Path(__file__).with_name("dist")
TYPES = {".css": "text/css", ".js": "text/javascript", ".html": "text/html"}
ASSETS = {"/" + f.name: f for f in STATIC.glob("*") if f.suffix in TYPES}


def dispatch(server, route, data):
    setup = server.setup
    if route == "migration":
        return setup.state
    if route == "diagnostics":
        return diagnostics.settings(data)
    if route == "init" and setup.state.get("status") in {"paused", "running"}:
        return {"moving": True}
    if route in {"setup", "start", "retry", "retry-failed", "repeat", "save-single"}:
        with setup.lock:
            if setup.state.get("status") == "running":
                raise ValueError("正在迁移，请等待完成")
            if route == "setup":
                if (server.jobs.snapshot() or {}).get("side_busy"):
                    raise diagnostics.Conflict("请等待单条另存结束后再更改设置")
                if server.previews.pending:
                    raise ValueError("正在保存试听原件，请稍候再更改存储位置或客户端")
                result = setup.update(server, data)
                if source := result.get("source"):
                    sources.cache_portraits(setup, source)
                return result
            if setup.state.get("status") == "paused":
                raise ValueError("请继续迁移")
            if route in {"retry", "retry-failed"}:
                return server.jobs.control(route, data["id"])
            if route == "repeat":
                payload = exports_history.restore(data["id"], data.get("output"))
                payload["submission"] = data.get("submission")
                return server.jobs.start(payload)
            if route == "start":
                if data.get("kind") == "selection" and "library_groups" in data:
                    data["items"] = library.unpack_selection(data.pop("library_groups"))
                return server.jobs.start(data)
            server.jobs.reserve_single(data)
        return server.jobs.save_single(data)
    if setup.state.get("status") in {"paused", "running"} and route != "release":
        raise ValueError("正在迁移，请等待完成")
    catalog = route in {"library", "library-usage"}
    if (
        catalog
        or route in {"parameters", "archive-favorite"}
        or (route == "profile-update" and data.get("active") is True)
    ):
        # 迁移等目录查询和试听都退出，避免读取或提交原件期间移动索引。
        with setup.library_read if catalog else server.playback:
            if setup.state.get("status") in {"paused", "running"}:
                raise ValueError("正在迁移，请等待完成")
            if route == "archive-favorite":
                return profile.archive(data["key"])
            if route == "parameters":
                return browse.parameters(data)
            if route == "library":
                return library.browse(data)
            if route == "library-usage":
                return library.usage()
            return profile.update(data)
    match route:
        case "profile":
            return {**profile.read(), "directory": str(paths.config_dir())}
        case "profile-update":
            return profile.update(data)
        case "init":
            return setup.initial(server, discover=data.get("discover") is not False)
        case "inspect-client":
            return sources.inspect_client(data["path"])
        case "open":
            if not data.get("locale"):
                raise ValueError("请选择音频语言")
            source = sources.open_source(data["path"], data["locale"])
            sources.cache_portraits(setup, source)
            return source
        case "export-preview":
            from .selection import preview

            return preview(data)
        case "batch-music":
            from .batch import music_skins

            return music_skins(data)
        case "details":
            return sources.details(data)
        case "skin-sharing":
            return browse.skin_sharing(data)
        case "skin-family":
            from .family import family

            return family(data)
        case "family-media":
            return browse.family_media(data)
        case "items":
            from .items import list_items

            return list_items(data)
        case "media" | "relations":
            return browse.directory_response(data, relations=route == "relations")
        case "pcm":
            return audio.probe(browse.preview_request(data))
        case "preview":
            return server.previews.register(data)
        case "preview-save":
            return server.previews.status(data["key"])
        case "waveform":
            clip = server.previews.get(data["key"])
            return clip.waveform() if clip else None
        case "release":
            return server.previews.release(data["key"])
        case "ownership":
            return browse.ownership(data)
        case "locate":
            return browse.locate(data["scope"], data["id"])
        case "task":
            return server.jobs.snapshot()
        case "exports":
            return exports_history.recent()
        case "task-detail":
            if "id" in data:
                return exports_history.detail(data["id"])
            return server.jobs.detail(data["task_id"])
        case "clear-exports":
            return exports_history.clear()
        case "report":
            return server.jobs.report(data)
        case "log":
            return server.jobs.history(data["id"])
        case "cancel":
            return server.jobs.control(route, data["id"])
        case "pick":
            if data["kind"] != "directory":
                raise ValueError("选择类型无效")
            proc = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-m",
                    "lol_audio_unpack.web.picker",
                ],
                check=False,
                capture_output=True,
            )
            if proc.returncode:
                raise RuntimeError("无法使用系统选择器，请直接粘贴本地路径")
            return proc.stdout.decode("utf-8")
        case "folder":
            path = Path(data["path"])
            if (
                not path.is_absolute()
                or not path.is_dir()
                or not hasattr(os, "startfile")
            ):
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
        case _:
            raise ValueError("未识别的操作")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, data, mime="application/json", status=200):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False, default=str).encode()
        self.send_response(status)
        self.sent_status = status
        self._headers(mime, len(data))
        self.wfile.write(data)

    def _headers(self, mime, length):
        if hasattr(self, "request_id"):
            self.send_header("X-Request-ID", self.request_id)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' blob:; media-src 'self'; frame-ancestors 'none'; base-uri 'none'; "
            "form-action 'none'; object-src 'none'",
        )
        self.end_headers()
        self.sent = True

    def _audio_range(self, size):
        requested = self.headers.get("Range")
        bounds = audio.byte_range(requested, size)
        if bounds is None:
            self.sent_status = 416
            self.send_response(self.sent_status)
            self.send_header("Content-Range", f"bytes */{size}")
            self._headers("audio/wav", 0)
            return None
        start, end = bounds
        self.sent_status = 206 if requested else 200
        self.send_response(self.sent_status)
        self.send_header("Accept-Ranges", "bytes")
        if requested:
            self.send_header("Content-Range", f"bytes {start}-{end - 1}/{size}")
        self._headers("audio/wav", end - start)
        return start, end

    def _play(self, key):
        if self.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin":
            return self.send_error(403)
        with self.server.playback:
            if self.server.setup.state.get("status") in {"paused", "running"}:
                return self.send_error(409)
            clip = self.server.previews.get(key)
            if not clip:
                return self.send_error(404)
            self.request_id = diagnostics.begin()
            try:
                self.connection.settimeout(15)
                clip.send(self._audio_range, self.wfile.write)
            except BrokenPipeError, ConnectionResetError, ConnectionAbortedError:
                self.close_connection = True
            except Exception as exc:  # noqa: BLE001  也包括来源已变化或已移除。
                # WAV 传输中断时不能追加错误响应，页面从同源接口读取原因。
                self.close_connection = True
                diagnostics.http("stream", 400, exc)
                clip.failed(f"{exc} · 编号 {self.request_id}")
                if not getattr(self, "sent", False):
                    self.send_error(400)
            else:
                diagnostics.http("stream", self.sent_status)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if self.headers.get("Host") != self.server.address:
            return self.send_error(404)
        if path.startswith("/preview/"):
            return self._play(path.removeprefix("/preview/"))
        if path == "/favicon.ico":
            return self._send(b"", "image/x-icon", 204)
        asset = ASSETS.get("/index.html" if path == "/" else path)
        if not asset:
            return self.send_error(404)
        try:
            content = asset.read_bytes()
        except OSError as exc:
            self.request_id = diagnostics.begin()
            diagnostics.http("static", 500, exc)
            return self.send_error(500, f"Failed to load workbench ({self.request_id})")
        if asset.name == "index.html":
            theme = profile.startup_setting("theme", "light")
            content = content.replace(
                b'data-startup="light"', f'data-startup="{theme}"'.encode(), 1
            )
        self._send(content, TYPES[asset.suffix] + "; charset=utf-8")

    def do_POST(self):
        # 只有同源工作台能向本机发出读写请求。禁止跨站表单及任意静态路径。
        if (
            self.headers.get("Host") != self.server.address
            or self.headers.get("Origin") != "http://" + self.server.address
            or self.headers.get("X-Workbench") != "1"
            or self.headers.get_content_type() != "application/json"
            or not self.path.startswith("/api/")
        ):
            return self.send_error(403)
        route = self.path[5:]
        self.request_id = diagnostics.begin()
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 16 * 1024 * 1024:
                raise ValueError("请求大小无效，请缩小选择范围")
            data = json.loads(self.rfile.read(size))
            if route == "page-error":
                self._send(diagnostics.page_error(data))
            elif route == "portrait":
                try:
                    if data.get("offline"):
                        setup = self.server.setup
                        with setup.library_read:
                            if setup.state.get("status") in {"running", "paused"}:
                                raise FileNotFoundError("媒体库正在迁移")
                            image = sources.portrait(data)
                    else:
                        image = sources.portrait(data)
                except FileNotFoundError:
                    self._send(b"", "image/png", 204)
                else:
                    self._send(image, "image/png")
            elif route == "cover":
                from .artwork import cover

                try:
                    image = cover(data)
                except FileNotFoundError:
                    self._send(b"", "image/jpeg", 204)
                else:
                    mime = "image/png" if image.startswith(b"\x89PNG") else "image/jpeg"
                    self._send(image, mime)
            elif route == "item-icon":
                from .items import icon

                self._send(icon(data), "image/png")
            else:
                self._send(dispatch(self.server, route, data))
        except BrokenPipeError, ConnectionResetError, ConnectionAbortedError:
            return
        except Exception as exc:  # noqa: BLE001  清单、格式与设备错误都作为本次请求失败返回。
            status = 409 if isinstance(exc, diagnostics.Conflict) else 400
            diagnostics.http(route, status, exc)
            self._send(
                {"error": str(exc), "request_id": self.request_id}, status=status
            )
        else:
            diagnostics.http(route, self.sent_status)


def main():
    parser = argparse.ArgumentParser(
        prog=None if __name__ == "__main__" else "lau-web",
        description="启动本机声音工作台",
    )
    parser.add_argument("path", nargs="?", type=Path, help="英雄联盟客户端目录")
    parser.add_argument("--locale", help="客户端音频语言")
    parser.add_argument(
        "--port", type=int, default=17632, help="仅监听 127.0.0.1，0 为自动分配"
    )
    args = parser.parse_args()
    if args.path and args.path.is_file():
        parser.error("请选择英雄联盟客户端目录，不支持独立音频包")
    if "/index.html" not in ASSETS:
        parser.error("缺少工作台构建产物，请在仓库根目录运行 npm ci 和 npm run build")
    diagnostics.configure()
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        server.address = f"127.0.0.1:{server.server_port}"
        server.path = str(args.path.resolve()) if args.path else None
        server.locale = args.locale
        server.setup = Setup()
        server.jobs = Jobs()
        server.playback = BoundedSemaphore(2)
        server.previews = audio.Previews(server)
        url = f"http://{server.address}/"
        print(f"请在浏览器中打开 {url}  ·  Ctrl+C 停止", flush=True)
        if profile.startup_setting("open_browser", False):
            try:
                opened = webbrowser.open(url)
            except (OSError, webbrowser.Error):
                opened = False
            if not opened:
                print("未能自动打开浏览器，请手动打开上方地址。", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            task = server.jobs.snapshot()
            if task:
                server.jobs.control("cancel", task["id"])
        finally:
            server.previews.close()


if __name__ == "__main__":
    main()
