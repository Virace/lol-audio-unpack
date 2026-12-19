"""在独立配置里启动真实工作台，测量客户端经本机 HTTP 收到试听内容的时间。"""

import argparse
import json
import re
import subprocess
import sys
from contextlib import closing
from hashlib import sha256
from http.client import HTTPConnection
from pathlib import Path
from time import perf_counter

from analyze import stats
from evidence import dump
from interactive import MEDIA, REFERENCE_WAV
from run import LOCALE, ROOT, Build, fresh_folder


def fetch(address, path, body=None, start=None):
    """分别记录一条请求的完整耗时及试听时含 WAV 头的首块到达时间。"""
    headers = {}
    method = "GET"
    if body is not None:
        method = "POST"
        headers = {
            "Origin": f"http://{address}",
            "X-Workbench": "1",
            "Content-Type": "application/json",
        }
        body = json.dumps(body, ensure_ascii=False).encode()
    if start is not None:
        headers["Range"] = f"bytes={start}-{start + 4095}"
    audio = path.startswith("/preview/") and start is None
    begin = perf_counter()
    with closing(HTTPConnection(address, timeout=30)) as conn:
        conn.request(method, path, body, headers)
        with conn.getresponse() as response:
            if response.status != (206 if start is not None else 200):
                raise ValueError(
                    f"请求失败 {method} {response.status} {response.read(300)!r}"
                )
            prefix = response.read(44 + 8192) if audio else b""
            arrived = perf_counter()
            data = prefix + response.read()
            done = perf_counter()
    if audio and len(prefix) != 44 + 8192:
        raise ValueError("未收到完整首块")
    return data, (done - begin) * 1000, arrived


def preview_track(address, item, times, prefix=""):
    """在同一工作台中重新登记，避免复用上一条试听的标识和对象。"""
    preview, times[prefix + "register"], _ = fetch(address, "/api/preview", item)
    key = json.loads(preview)
    if not re.fullmatch("[0-9a-f]{32}", key):
        raise ValueError("工作台未返回试听标识")
    path = "/preview/" + key
    begin = perf_counter()
    wav, times[prefix + "complete"], received = fetch(address, path)
    times[prefix + "first_pcm"] = (received - begin) * 1000
    return key, wav, received


def session(address, client, began, times):
    page, times["index"], _ = fetch(address, "/")
    times["start_to_index"] = (perf_counter() - began) * 1000
    if b"<html" not in page.lower():
        raise ValueError("未读到工作台首页")
    scope = {
        "client": str(client),
        "champion": "Yasuo",
        "locale": LOCALE,
        "skin_ids": [0],
    }
    query = dict(scope, with_events=True)
    directory, times["directory"], _ = fetch(address, "/api/media", query)
    data = json.loads(directory)
    if data["warnings"] or not data["events"]:
        raise ValueError("未取得完整目录")
    (track,) = [t for t in data["tracks"] if t["id"] == MEDIA]
    item = {
        "scope": scope,
        "id": MEDIA,
        "source": track["source"],
        "stamp": data["stamp"],
    }
    key, wav, received = preview_track(address, item, times)
    times["start_to_pcm"] = (received - began) * 1000
    offset = 44 + 8192
    part, times["seek"], _ = fetch(address, "/preview/" + key, start=offset)
    fetch(address, "/api/release", {"key": key})
    again, times["directory_hit"], _ = fetch(address, "/api/media", query)
    if len(part) != 4096 or part != wav[offset : offset + 4096] or again != directory:
        raise ValueError("区间试听或再次查询内容不同")
    next_key, repeated, _ = preview_track(address, item, times, "warm_")
    fetch(address, "/api/release", {"key": next_key})
    if key == next_key or repeated != wav:
        raise ValueError("再次登记试听没有独立标识或完整 WAV 内容不同")
    checksum = sha256(wav).hexdigest()
    version = json.loads((client / "Game/content-metadata.json").read_bytes())[
        "version"
    ].split("+")[0]
    if version == "16.24.8476386" and checksum != REFERENCE_WAV:
        raise ValueError("试听与历史完整内容不同")
    return {
        "version": version,
        "tracks": len(data["tracks"]),
        "events": len(data["events"]),
        "bytes": len(wav),
        "sha256": checksum,
    }


def measure(build, client, folder):
    fresh_folder(folder)
    cmd = [
        sys.executable,
        "-B",
        "-m",
        "lol_audio_unpack.web",
        str(client),
        "--locale",
        LOCALE,
        "--port",
        "0",
    ]
    times = {}
    env = build.environment(folder)
    with (folder / "server.err").open("xb") as log:
        began = perf_counter()
        with subprocess.Popen(
            cmd, cwd=folder, env=env, stdout=subprocess.PIPE, stderr=log
        ) as server:
            try:
                line = server.stdout.readline()
                times["announced"] = (perf_counter() - began) * 1000
                match = re.search(rb"http://(127\.0\.0\.1:\d+)/", line)
                if not match:
                    raise ValueError(f"服务未启动，请检查 {folder}/server.err")
                proof = session(match[1].decode(), client, began, times)
            finally:
                # 只关闭该轮私有子进程。没有浏览器、实际播放设备或保存任务。
                if server.poll() is None:
                    server.terminate()
    dump(folder / "result.json", {"command": cmd, "ms": times, "verified": proof})
    return times, proof


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("client", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--rounds", type=int, default=8)
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("至少测量一轮")
    root = args.folder.resolve()
    root.mkdir(parents=True)
    build = Build("v4", Path(sys.executable), ROOT)
    report = {"build": build.inspect(root), "rounds": []}
    for i in range(1 + args.rounds):
        times, proof = measure(build, args.client.resolve(strict=True), root / str(i))
        if report.setdefault("verified", proof) != proof:
            raise ValueError("各轮试听或工作量不同")
        report["rounds"].append(times)
    rows = report["rounds"][1:]
    report["ms"] = {k: stats([row[k] for row in rows]) for k in rows[0]}
    dump(root / "loopback.json", report)
    print(root / "loopback.json")


if __name__ == "__main__":
    main()
