"""仅供源码仓的工作台联调入口。开发页面留在内存中，不切换已安装的工作台。"""

import base64
import json
import multiprocessing
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from http.server import ThreadingHTTPServer
from pathlib import Path
from time import monotonic
from types import SimpleNamespace
from uuid import uuid4

from lol_audio_unpack.cli_language import cli_language
from lol_audio_unpack.cli_parser import translator
from lol_audio_unpack.web import __main__ as web

from .workbench_package import (
    MAX_MANIFEST,
    ROOT,
    WEB,
    check_compatibility,
    check_page,
    file_table,
    parse_manifest,
    read_bytes,
    require,
    version_order,
)

COMMANDS = ROOT / "tools" / "commands"
RESTART = 75


def _build(project):
    """只执行开发者显式指定的本地工程，按正式安装器的规则核对协议和页面。"""
    metadata = parse_manifest(read_bytes(project / "package.json", MAX_MANIFEST))
    require(metadata.get("name") == "lau-workbench", "请指定 LAU 工作台项目根目录")
    version = metadata.get("version")
    version_order(version)
    contract = project / "contract" / "v1" / "compatibility.json"
    check_compatibility(parse_manifest(read_bytes(contract, MAX_MANIFEST)))
    use_aube = (
        metadata.get("devEngines", {}).get("packageManager", {}).get("name") == "aube"
    )
    runner = shutil.which("aube" if use_aube else "node")
    require(
        runner and (project / "node_modules/vite").is_dir(),
        "需要 Node.js 和工作台指定的包管理器，请先按工作台说明安装锁定依赖",
    )
    # 新版工作台在 Vite 配置中通过 aube 读取依赖许可。联调不自动安装依赖。
    command = (
        [runner, "run", "--no-install", "workbench"]
        if use_aube
        else [runner, "build.mjs"]
    )
    built = subprocess.run(
        command,
        cwd=COMMANDS,
        env={**os.environ, "LAU_WORKBENCH": str(project)},
        stdout=subprocess.PIPE,
        check=True,
    )
    entries = [
        (name, base64.b64decode(data, validate=True))
        for name, data in json.loads(built.stdout)
    ]
    # Vite 的内存结果不含 public 目录。只接收顶层普通文件，禁止路径覆盖。
    public = project / "public"
    require(not public.is_symlink() and not public.is_junction(), "public 不能是链接")
    entries.extend((p.name, read_bytes(p, 64 * 1024 * 1024)) for p in public.iterdir())
    table = file_table(
        [
            {
                "path": "dist/" + name,
                "size": len(data),
                "sha256": sha256(data).hexdigest(),
            }
            for name, data in entries
        ]
    )
    files = {"dist/" + name: data for name, data in entries}
    require("dist/index.html" in files, "缺少工作台首页")
    require("dist/workbench.js" in files, "缺少工作台公开入口")
    check_page(table, files, version)
    print(f"Web {version} · {project}", flush=True)
    return {"/" + name: data for name, data in entries}


def _stamp(project=None):
    """只监听运行源码和资源，避开依赖、缓存、成品和用户数据。"""
    if project:
        trees = [project / name for name in ("src", "public", "contract")]
        files = [
            project / name
            for name in (
                "package.json",
                "index.html",
                "vite.config.js",
                "aube-lock.yaml",
                "tools/dependencies.mjs",
            )
        ]
    else:
        trees, files = [WEB.parent], []
    for tree in trees:
        for path in tree.rglob("*"):
            if project or path.suffix in {".py", ".json"}:
                files.append(path)
    result = {}
    for path in files:
        try:
            info = path.stat()
        except FileNotFoundError:
            continue
        result[path] = (info.st_mtime_ns, info.st_size)
    return result


class DevHandler(web.Handler):
    def _static(self, path):
        if self.server.assets and path == "/__lau_revision":
            return self._send(self.server.revision.encode(), "text/plain")
        return super()._static(path)


class DevServer(ThreadingHTTPServer):
    def install(self, assets):
        self.revision = uuid4().hex
        if assets:
            page = assets["/index.html"]
            if isinstance(page, Path):
                page = page.read_bytes()
            script = f'<script src="/__lau_reload.js" data-revision="{self.revision}" defer></script>'
            assets["/index.html"] = page.replace(
                b"</head>", script.encode() + b"</head>", 1
            )
            assets["/__lau_reload.js"] = (COMMANDS / "reload.js").read_bytes()
        self.assets = assets

    def serve_forever(self):
        self.install(self.assets)
        self.connections = set()
        self.next_check = 0
        self.building = None
        with ThreadPoolExecutor(max_workers=1) as self.worker:
            super().serve_forever()

    def process_request(self, request, client_address):
        # 从接收到处理结束都计入，避免刚派发写请求就退出。空闲预连接不能无限阻塞重载。
        request.settimeout(15)
        self.connections.add(request)
        super().process_request(request, client_address)

    def shutdown_request(self, request):
        self.connections.discard(request)
        super().shutdown_request(request)

    def service_actions(self):
        if monotonic() < self.next_check:
            return
        self.next_check = monotonic() + 0.5
        changed = self.backend != _stamp()
        if self.project and self.building is None and not changed:
            stamp = _stamp(self.project)
            if stamp != self.frontend:
                self.frontend = stamp
                self.building = self.worker.submit(_build, self.project)
        if self.connections or not (changed or self.building and self.building.done()):
            return
        try:
            self.setup.check_idle(self)
        except ValueError:
            return
        if changed:
            print("LAU · 重启服务 / Restarting server", flush=True)
            raise SystemExit(RESTART)
        try:
            self.install(self.building.result())
        except (OSError, ValueError, subprocess.CalledProcessError) as exc:
            print(f"Web · {exc}", file=sys.stderr)
        finally:
            self.building = None


def _run(args, port):
    parser = web.web_parser("lau-dev")
    project = args.workbench
    backend = _stamp()
    frontend = _stamp(project) if project else None
    try:
        assets = _build(project) if project else None
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))

    if "LAU_CONFIG_DIR" not in os.environ:
        from lol_audio_unpack.app import paths

        os.environ["LAU_CONFIG_DIR"] = str(ROOT / "config" / "dev")
        settings = paths.settings()
        if "root" not in settings and not settings.get("moving"):
            root = ROOT / "output" / "dev"
            root.mkdir(parents=True, exist_ok=True)
            paths.save({**settings, "root": str(root)}, previous=settings)

    def create(address, handler):
        server = DevServer(address, DevHandler)
        server.project, server.backend, server.frontend = project, backend, frontend
        port.value = server.server_port
        return server

    if port.value:
        args.port = port.value
    web.run(
        parser,
        args,
        assets=assets,
        server_type=create,
        open_browser=False,
        development=True,
    )


def main():
    text = translator(cli_language())
    parser = web.web_parser("lau-dev")
    parser.description = text(
        "源码或资源变化时自动重启，页面自动刷新。",
        "Restart on source changes and refresh the page.",
    )
    parser.add_argument(
        "--workbench",
        type=Path,
        metavar="DIR",
        help=text(
            "可信的工作台源码目录，省略时使用已安装的页面",
            "Trusted workbench checkout. Defaults to the installed pages.",
        ),
    )
    # 双语解析器独立加载 argparse，跨进程只传可序列化的普通参数。
    args = parser.parse_args(namespace=SimpleNamespace())
    if args.workbench:
        if args.headless:
            parser.error(
                text(
                    "--headless 不能同时指定 --workbench",
                    "--headless cannot be combined with --workbench",
                )
            )
        args.workbench = args.workbench.resolve()
    # 每轮在新解释器加载业务模块，保留系统首次分配的端口。
    ctx = multiprocessing.get_context("spawn")
    port = ctx.Value("i", 0)
    while True:
        child = ctx.Process(target=_run, args=(args, port))
        child.start()
        try:
            child.join()
        except KeyboardInterrupt:
            child.join()
            return 130
        if child.exitcode != RESTART:
            return child.exitcode
