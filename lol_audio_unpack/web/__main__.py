"""仅服务本机工作台。静态文件、浏览请求和写入任务使用独立入口。"""

import argparse
import json
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import BoundedSemaphore

from ..app import diagnostics, paths
from . import audio, profile, sources
from .jobs import Jobs
from .routes import dispatch
from .setup import PLAYBACK_SLOTS, Setup

DIST = Path(__file__).with_name("dist")
TYPES = {
    ".css": "text/css",
    ".js": "text/javascript",
    ".html": "text/html",
    ".svg": "image/svg+xml",
}
ASSETS = {"/" + f.name: f for f in DIST.glob("*") if f.suffix in TYPES and f.is_file()}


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
            if self.server.setup.moving:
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
            theme = profile.startup_theme()
            content = content.replace(
                b'data-startup="hextech"', f'data-startup="{theme}"'.encode(), 1
            )
        self._send(content, TYPES[asset.suffix] + "; charset=utf-8")

    def _portrait(self, data):
        if not data.get("offline"):
            return sources.portrait(data)
        setup = self.server.setup
        with setup.library_read:
            if setup.moving:
                raise FileNotFoundError("媒体库正在迁移")
            return sources.portrait(data)

    def _send_image(self, route, data):
        if route == "item-icon":
            from .items import icon

            return self._send(icon(data), "image/png")
        mime = "image/png" if route == "portrait" else "image/jpeg"
        try:
            if route == "portrait":
                image = self._portrait(data)
            else:
                from .artwork import cover

                image = cover(data)
                if image.startswith(b"\x89PNG"):
                    mime = "image/png"
        except FileNotFoundError:
            return self._send(b"", mime, 204)
        self._send(image, mime)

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
            elif route in {"portrait", "cover", "item-icon"}:
                self._send_image(route, data)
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
        parser.error(
            "缺少工作台构建产物，请在 frontend 目录运行 npm ci 和 npm run build"
        )
    diagnostics.configure()
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        server.address = f"127.0.0.1:{server.server_port}"
        server.path = None
        if args.path:
            path = args.path.resolve()
            try:
                server.path = str(paths.client_root(path))
            except OSError, ValueError:
                # 明确传入的目录失效时，仍允许用户在工作台重新选择。
                server.path = str(path)
        server.locale = args.locale
        server.setup = Setup()
        server.jobs = Jobs(allow_processes=True)
        server.playback = BoundedSemaphore(PLAYBACK_SLOTS)
        server.previews = audio.Previews(server)
        url = f"http://{server.address}/"
        print(f"请在浏览器中打开 {url}  ·  Ctrl+C 停止", flush=True)
        if profile.startup_settings("open_browser").get("open_browser") is True:
            try:
                opened = webbrowser.open(url)
            except OSError, webbrowser.Error:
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
