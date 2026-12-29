"""仅服务本机工作台。静态文件、浏览请求和写入任务使用独立入口。"""

import json
import sys
from contextlib import suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

from ..cli_language import cli_language
from ..cli_parser import add_audio_locale, command_imports, command_parser, translator
from ..updates import UPDATE_OPERATIONS

DIST = Path(__file__).with_name("dist")
TYPES = {
    ".css": "text/css",
    ".js": "text/javascript",
    ".html": "text/html",
    ".svg": "image/svg+xml",
}


def _assets():
    """只在页面模式启动时登记已安装的扁平资源，不跟随外部链接。"""
    if DIST.is_symlink() or DIST.is_junction():
        return {}
    return {
        "/" + file.name: file
        for file in DIST.glob("*")
        if file.suffix in TYPES and not file.is_symlink() and file.is_file()
    }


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
        from . import audio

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
        from ..app import diagnostics

        if self.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin":
            return self.send_error(403)
        with (
            self.server.playback,
            self.server.previews.streaming(key, self.connection) as clip,
        ):
            if self.server.setup.moving:
                return self.send_error(409)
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
                clip.failed(exc, self.request_id)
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
        try:
            self._static(path)
        except BrokenPipeError, ConnectionResetError, ConnectionAbortedError:
            # 刷新或关闭页面会取消尚未传完的静态资源，不能再向已断开的连接回写。
            self.close_connection = True

    def _static(self, path):
        from ..app import diagnostics
        from . import profile

        if not self.server.assets:
            return self.send_error(404)
        if path == "/favicon.ico":
            return self._send(b"", "image/x-icon", 204)
        key = "/index.html" if path == "/" else path
        asset = self.server.assets.get(key)
        if asset is None:
            return self.send_error(404)
        try:
            content = asset if isinstance(asset, bytes) else asset.read_bytes()
        except OSError as exc:
            from ..messages import message

            self.request_id = diagnostics.begin()
            diagnostics.http("static", 500, exc)
            # 页面脚本尚未运行，静态文件错误只能按已存偏好或浏览器随请求给出的语言说明。
            _, language = profile.startup_preferences()
            if language == "auto":
                language = "en"
                for item in self.headers.get("Accept-Language", "").split(","):
                    tag, _, quality = item.partition(";")
                    primary = tag.strip().replace("_", "-").partition("-")[0].lower()
                    if primary in {"zh", "en"} and quality.strip() != "q=0":
                        language = primary
                        break
            reason = message(
                "startup_page_unavailable", language=language, number=self.request_id
            )
            return self._send(reason.encode(), "text/plain; charset=utf-8", 500)
        if key == "/index.html":
            theme, preference = profile.startup_preferences()
            content = content.replace(
                b'data-startup="hextech"', f'data-startup="{theme}"'.encode(), 1
            ).replace(
                b'data-language="auto"', f'data-language="{preference}"'.encode(), 1
            )
        self._send(content, TYPES[Path(key).suffix] + "; charset=utf-8")

    def _send_image(self, route, data):
        from .routes import dispatch

        mime = "image/jpeg" if route == "cover" else "image/png"
        try:
            image = dispatch(self.server, route, data)
        except FileNotFoundError:
            if route == "item-icon":
                raise
            return self._send(b"", mime, 204)
        if image.startswith(b"\x89PNG"):
            mime = "image/png"
        self._send(image, mime)

    def do_POST(self):
        from ..app import diagnostics
        from ..messages import error_fields, using_language
        from .upload import allowed

        if not allowed(self.headers, self.path, self.server.address):
            return self.send_error(403)
        route = self.path[5:]
        self.request_id = diagnostics.begin()
        language = self.headers.get("X-LAU-Language", "zh")
        try:
            with using_language(language):
                self._handle(route)
        except BrokenPipeError, ConnectionResetError, ConnectionAbortedError:
            return
        except Exception as exc:  # noqa: BLE001  清单、格式与设备错误都作为本次请求失败返回。
            status = 409 if isinstance(exc, diagnostics.Conflict) else 400
            diagnostics.http(route, status, exc)
            # 取消查询时浏览器可能已关闭连接，错误响应也会写入失败。
            with suppress(ConnectionError):
                self._send(
                    {**error_fields(exc, language), "request_id": self.request_id},
                    status=status,
                )
        else:
            diagnostics.http(route, self.sent_status)

    def _handle(self, route):
        from ..app import diagnostics
        from .resources import startup
        from .upload import read_request

        data = read_request(self.rfile, self.headers, route)
        if route in {"describe", "resources"}:
            response = startup(route, data)
            if route == "describe" and self.server.updates:
                response["capabilities"]["features"].append("lauUpdate")
            self._send(response)
        elif route in UPDATE_OPERATIONS:
            if not self.server.updates:
                from ..messages import error

                raise error("invalid_workbench_request")
            self._send(self.server.updates.request(route, data))
        elif route == "page-error":
            self._send(diagnostics.page_error(data))
        else:
            from .routes import dispatch

            with self.server.manifests.request(self.connection):
                if route in {"portrait", "cover", "item-icon"}:
                    self._send_image(route, data)
                else:
                    self._send(dispatch(self.server, route, data))


def web_parser(prog):
    language = cli_language()
    text = translator(language)
    parser = command_parser(
        language,
        prog=prog,
        description=text("启动本机声音工作台。", "Start the local audio workbench."),
        epilog=text(
            "示例\n"
            "  %(prog)s CLIENT --locale zh_CN --port 0\n\n"
            "终端提示默认跟随系统语言。设置 LAU_CLI_LANG=zh 或 en 可固定语言，\n"
            "auto 恢复自动选择。网页语言由浏览器或页面设置决定，\n"
            "也用于新导出的自动命名。--locale 只选择游戏音频包。",
            "Example\n"
            "  %(prog)s CLIENT --locale en_US --port 0\n\n"
            "Terminal messages follow the system language. Set LAU_CLI_LANG to zh or en\n"
            "to override it, or auto to follow the system. Your browser or workbench\n"
            "language controls the page and generated export names.\n"
            "--locale selects the game audio pack independently.",
        ),
    )
    parser.add_argument(
        "path",
        nargs="?",
        type=Path,
        metavar="CLIENT",
        help=text("英雄联盟客户端目录", "League of Legends client folder"),
    )
    add_audio_locale(parser, text)
    parser.add_argument(
        "--headless",
        action="store_true",
        help=text(
            "仅启动本机 API 与试听流，不提供页面，也不打开浏览器",
            "Run the loopback API and preview stream without serving or opening a page",
        ),
    )
    parser.add_argument(
        "--port",
        type=int,
        default=17632,
        help=text(
            "仅监听 127.0.0.1，默认端口 %(default)s，0 为自动分配",
            "Listen only on 127.0.0.1 (default port %(default)s). Use 0 for an available port",
        ),
    )
    return parser


def main():
    """源码命令和模块入口均使用 lau web 的参数规则。"""
    from ..__main__ import main as command

    return command(["web", *sys.argv[1:]])


def start(
    *,
    game=None,
    locale=None,
    output=None,
    cdn=None,
    game_manifest=None,
    lcu_manifest=None,
    bundle_url=None,
    port=17632,
    headless=False,
):
    """统一命令完成组合校验后再加载服务。路径和清单的可用性由窗口初次选择时核实。"""
    args = SimpleNamespace(
        path=game,
        locale=locale,
        output=output,
        cdn=cdn,
        game_manifest=game_manifest,
        lcu_manifest=lcu_manifest,
        bundle_url=bundle_url,
        port=port,
        headless=headless,
    )
    try:
        return run(web_parser("lau web"), args)
    except SystemExit as exc:
        # 开发入口沿用 argparse 直接退出，统一命令将同一启动诊断的退出码交给调用方。
        return exc.code


def run(
    parser,
    args,
    *,
    server_type=ThreadingHTTPServer,
    assets=None,
    open_browser=True,
    development=False,
):
    language = cli_language()
    text = translator(language)
    if not 0 <= args.port <= 65535:
        parser.error(
            text("--port 需为 0 至 65535", "--port must be between 0 and 65535")
        )
    if assets is None:
        assets = {} if args.headless else _assets()
    if not args.headless and "/index.html" not in assets:
        if getattr(sys, "frozen", False):
            hint = text(
                "缺少工作台页面，请重新完整解压便携包。",
                "Workbench files are missing. Extract the entire portable package again.",
            )
        else:
            hint = text(
                "缺少工作台页面。请运行 python -B tools/workbench.py install <清单.json>，仅用 API 可加 --headless。",
                "Workbench missing. Run python -B tools/workbench.py install <manifest.json> or use --headless for the API only.",
            )
        parser.exit(1, hint + "\n")

    # 帮助和语法报错无需加载游戏格式库或打开用户配置。
    import webbrowser
    from threading import BoundedSemaphore

    with command_imports(parser, text):
        from ..app import diagnostics
        from ..messages import error_fields
        from . import audio, profile
        from .cdn_cache import CdnCache
        from .jobs import Jobs
        from .manifest_sessions import ManifestStore
        from .manifest_versions import ManifestVersions
        from .preselection import Preselection
        from .setup import PLAYBACK_SLOTS, Setup

    diagnostics.configure(language)
    try:
        server = server_type(("127.0.0.1", args.port), Handler)
    except OSError:
        parser.exit(
            1,
            text(
                f"无法监听 127.0.0.1:{args.port}，请检查本机权限或尝试 --port 0。\n",
                f"Cannot listen on 127.0.0.1:{args.port}. Check local permissions or try --port 0.\n",
            ),
        )
    with server:
        server.assets = assets
        server.address = f"127.0.0.1:{server.server_port}"
        try:
            server.setup = Setup(Preselection.from_args(args))
        except (OSError, ValueError) as exc:
            parser.exit(1, error_fields(exc, language)["error"] + "\n")
        server.jobs = Jobs(allow_processes=True)
        server.playback = BoundedSemaphore(PLAYBACK_SLOTS)
        cdn_cache = CdnCache(development=development)
        server.manifests = ManifestStore(cdn_cache)
        server.manifest_versions = ManifestVersions(cdn_cache)
        server.previews = audio.Previews(server)
        server.updates = None
        url = f"http://{server.address}/"
        print(
            text(
                f"本机 API 已启动 {url}  ·  Ctrl+C 停止",
                f"Loopback API running at {url}  ·  Press Ctrl+C to stop.",
            )
            if args.headless
            else text(
                f"请在浏览器中打开 {url}  ·  Ctrl+C 停止",
                f"Open {url} in your browser. Press Ctrl+C to stop.",
            ),
            flush=True,
        )
        if not development and getattr(sys, "frozen", False):
            from ..updates.service import launch

            server.updates = launch(None)
        if (
            open_browser
            and not args.headless
            and profile.startup_settings("open_browser").get("open_browser") is True
        ):
            try:
                opened = webbrowser.open(url)
            except OSError, webbrowser.Error:
                opened = False
            if not opened:
                print(
                    text(
                        "未能自动打开浏览器，请手动打开上方地址。",
                        "Could not open the browser automatically. Open the address above manually.",
                    ),
                    file=sys.stderr,
                    flush=True,
                )
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            task = server.jobs.snapshot()
            if task:
                server.jobs.control("cancel", task["id"])
            return 130
        finally:
            try:
                server.previews.close()
            finally:
                server.manifests.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
