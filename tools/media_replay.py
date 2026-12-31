"""本机 HTTP 入口的离线传输与计量。只回放已取得的清单及实际区间。"""

import io
import json
import os
import re
import time
from collections import defaultdict
from contextlib import closing, contextmanager
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from threading import Thread
from types import SimpleNamespace
from unittest.mock import patch

import urllib3

from lol_audio_unpack.app import paths
from lol_audio_unpack.web import __main__ as launch
from lol_audio_unpack.web import (
    cdn_cache,
    cdn_files,
    cdn_local,
    cdn_supplement,
    riot_transport,
)


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding="utf-8")


def require(condition, *details):
    if not condition:
        raise AssertionError(details)


class Replay:
    def __init__(self, folder, capture):
        self.folder = folder
        self.capture = capture
        self.ranges = defaultdict(list)
        for path in capture.glob("*.bundle-bytes=*"):
            name, span = path.name.split("-bytes=")
            lo, hi = map(int, span.split("-"))
            self.ranges[name].append((lo, hi, path))
        self.requests = []
        self.reads = []
        self.hits = []
        self.stages = {}
        self.proof = {"checks": [], "bytes": 0}

    def interval(self, name, header):
        start, end = map(int, header.removeprefix("bytes=").split("-"))
        data = bytearray()
        for lo, hi, path in sorted(self.ranges[name]):
            if lo <= start <= hi:
                size = min(hi, end) - start + 1
                with path.open("rb") as stream:
                    stream.seek(start - lo)
                    part = stream.read(size)
                require(len(part) == size, "区间文件被截断", path)
                data.extend(part)
                start += size
                if start > end:
                    return bytes(data)
        raise FileNotFoundError(f"{name} {header} 缺少偏移 {start} 起的内容")

    def respond(self, method, url, *, headers, **kwargs):
        name = url.rsplit("/", 1)[-1]
        require(
            method == "GET" and re.fullmatch(r"[0-9A-F]{16}\.(manifest|bundle)", name),
            "未知资源",
            name,
        )
        header = headers.get("Range")
        request = [name, header, None]
        self.requests.append(request)
        if header:
            data = self.interval(name, header)
            reply = {"Content-Range": header.replace("=", " ") + "/*"}
        else:
            require(name.endswith(".manifest"), "未指定区间", name)
            data = (self.capture / name).read_bytes()
            reply = {}
        request[2] = len(data)
        reply["Content-Length"] = str(len(data))
        return urllib3.HTTPResponse(
            status=206 if header else 200,
            body=io.BytesIO(data),
            headers=reply,
            preload_content=False,
        )

    @contextmanager
    def stage(self, name):
        require(name not in self.stages, "重复阶段", name)
        start = time.perf_counter()
        req, reads, hits = len(self.requests), len(self.reads), len(self.hits)
        try:
            yield
        finally:
            requests = self.requests[req:]
            row = {
                "seconds": round(time.perf_counter() - start, 6),
                "get": len(requests),
                "ranges": sum(bool(r) for _, r, _ in requests),
                "transfer": sum(n or 0 for _, _, n in requests),
                "missing": [[k, r] for k, r, n in requests if n is None],
                "logical": sum(n for n, pre in self.reads[reads:] if not pre),
                "prefetch": sum(n for n, pre in self.reads[reads:] if pre),
                "verified": sum(n for src, n in self.hits[hits:] if src == "disk"),
                "install": sum(n for src, n in self.hits[hits:] if src == "client"),
            }
            self.stages[name] = row
            print(self.folder.name, name, row, flush=True)
            write(self.folder / "stages.json", self.stages)
            write(self.folder / "requests.json", self.requests)
        require(not row["missing"], "回放输入不完整", row["missing"])

    def request(self, route, data=None):
        with closing(HTTPConnection("127.0.0.1", self.port, timeout=120)) as connection:
            if route.startswith("/"):
                connection.request("GET", route)
            else:
                connection.request(
                    "POST",
                    "/api/" + route,
                    json.dumps(data or {}).encode(),
                    {
                        "Content-Type": "application/json",
                        "X-Workbench": "1",
                        "X-LAU-Language": "en",
                        "Origin": f"http://127.0.0.1:{self.port}",
                    },
                )
            with connection.getresponse() as reply:
                body = reply.read()
                require(reply.status == 200, route, reply.status, body[:500])
                return body if route.startswith("/") else json.loads(body)

    def serve(self, home, scenario):
        os.environ["LAU_CONFIG_DIR"] = str(home / "config")
        window = cdn_files._Window._read
        chunks = cdn_cache._Chunks.get
        local = cdn_local.LocalReader.read
        read_proof = cdn_supplement._read
        load = cdn_supplement.load_local
        resolve = cdn_supplement.Supplement.resolve

        def read_local(path):
            raw = read_proof(path)
            self.proof["bytes"] += len(raw)
            return raw

        def load_local():
            start = time.perf_counter()
            proof = load()
            self.proof.update(
                seconds=time.perf_counter() - start,
                loaded=bool(proof),
            )
            return proof

        def verify(proof, pool, missing):
            start = time.perf_counter()
            result = resolve(proof, pool, missing)
            self.proof["checks"].append(
                {
                    "seconds": time.perf_counter() - start,
                    "accepted": bool(result),
                    "beforeStage": len(self.stages),
                    "ids": sorted(missing),
                }
            )
            return result

        def read(source, ranges, **kw):
            self.reads.append(
                (sum(length for _, length in ranges), kw.get("prefetch", False))
            )
            return window(source, ranges, **kw)

        def disk(store, keys, **kw):
            found = chunks(store, keys, **kw)
            self.hits.append(("disk", len(found)))
            return found

        def installed(reader, file, missing):
            found = local(reader, file, missing)
            self.hits.append(("client", len(found)))
            return found

        class Server(ThreadingHTTPServer):
            def serve_forever(server):
                self.port = server.server_port
                self.manifests = server.manifests
                thread = Thread(target=super().serve_forever, args=(0.03,))
                thread.start()
                try:
                    scenario(self)
                finally:
                    server.shutdown()
                    thread.join()

        with (
            patch.object(paths, "default_root", return_value=home / "output"),
            patch.object(riot_transport._HTTP, "request", self.respond),
            patch.object(cdn_files._Window, "_read", read),
            patch.object(cdn_cache._Chunks, "get", disk),
            patch.object(cdn_local.LocalReader, "read", installed),
            patch.object(cdn_supplement, "_read", read_local),
            patch.object(cdn_supplement, "load_local", load_local),
            patch.object(cdn_supplement.Supplement, "resolve", verify),
        ):
            args = SimpleNamespace(path=None, locale=None, port=0, headless=True)
            launch.run(
                launch.web_parser("lau-web"),
                args,
                server_type=Server,
                open_browser=False,
            )
