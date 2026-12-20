"""工作台服务端真实请求和 CLI 启动。每轮单独的配置和增量库，不启动浏览器或声卡。"""

import argparse
import json
import sys
from hashlib import sha256
from pathlib import Path
from statistics import median
from subprocess import check_output
from time import perf_counter_ns

from evidence import digest, dump
from run import ROOT, Build, fresh_folder

MEDIA = 1578307795
EVENT = "Play_vo_Yasuo_YasuoR_cast3D"
# 独立的 wem-reference 按 wwise-vorbis-v1 生成，包含文件头。
REFERENCE_WAV = "a9a61d0a4a2aaf828169ed69e0f592445313cf78845071a7b53f694741159bdd"


def timed(function, *args, **kwargs):
    start = perf_counter_ns()
    result = function(*args, **kwargs)
    return (perf_counter_ns() - start) / 1e6, result


def render(item, times):
    from lol_audio_unpack.web.audio import Previews

    chunks = bytearray()
    player = Previews()
    try:
        start = perf_counter_ns()
        preview = player.get(player.register(item))

        def write(data):
            if len(chunks) == 44:
                times["first_pcm"] = (perf_counter_ns() - start) / 1e6
            chunks.extend(data)

        preview.send(lambda n: (0, n), write)
        times["complete"] = (perf_counter_ns() - start) / 1e6
        if "first_pcm" not in times or not preview.waveform()["peaks"]:
            raise ValueError("试听未产生 PCM 或波形")
        offset = 44 + 8192
        piece = bytearray()
        times["seek"], _ = timed(
            preview.send, lambda n: (offset, min(offset + 4096, n)), piece.extend
        )
        if not piece or piece != chunks[offset : offset + 4096]:
            raise ValueError("跳转区间与整条试听数据不同")
    finally:
        player.close()
    return sha256(chunks).hexdigest()


def session(client):
    from lol_audio_unpack.app import Request, run
    from lol_audio_unpack.web import browse, library
    from lol_audio_unpack.web.media_reads import retain

    scope = {
        "client": str(client),
        "champion": "Yasuo",
        "locale": "zh_CN",
        "skin_ids": [0],
        "with_events": True,
    }
    times = {}
    times["directory"], body = timed(browse.directory_response, scope)
    data = json.loads(body)
    if data["warnings"] or not data["events"] or not data["tracks"]:
        raise ValueError(f"无有效目录 {data['warnings']}")
    times["directory_hit"], cached = timed(browse.directory_response, scope)
    if body != cached:
        raise ValueError("复用目录时内容有变化")
    scope.pop("with_events")
    stamp = data["stamp"]
    (target,) = [t for t in data["tracks"] if t["id"] == MEDIA]
    items = [t for t in data["tracks"] if not t.get("issue") and t["id"] != MEDIA][:10]
    request = {"items": items, "scope": scope, "stamp": stamp}
    times["parameters_10"], params = timed(browse.parameters, request)
    times["parameters_hit"], cached = timed(browse.parameters, request)
    if len(params) != 10 or any("error" in p for p in params) or cached != params:
        raise ValueError("参数探测失败")
    item = {"id": MEDIA, "source": target["source"], "scope": scope, "stamp": stamp}
    wav = render(item, times)
    times["retain"], (raw, _, _) = timed(retain, item)
    times["library_search"], page = timed(library.browse, {"search": "亚索 大招"})
    if page["warnings"] or page["total"] != 1 or page["tracks"][0]["id"] != MEDIA:
        raise ValueError(f"增量库未命中所选媒体 {page}")
    saved = {}
    offline = render(page["tracks"][0], saved)
    if wav != offline:
        raise ValueError("离线试听与游戏来源不同")
    times.update({"offline_" + k: v for k, v in saved.items()})
    query = Request(client=client, locale="zh_CN", champion="Yasuo", search="大招")
    times["search"], found = timed(run, query)
    if not any(entry["name"] == EVENT for entry in found.get("events", [])):
        raise ValueError(f"搜索未命中原始声明 {found.get('error')}")
    if found["versions"].get("content", "").split("+")[0] == "16.24.8476386" and (
        wav != REFERENCE_WAV
        or sha256(raw).hexdigest()
        != "55793a5a299d4651c935e70c36f7c902b871f47a918fba7f1f1c03f00cc172f8"
    ):
        raise ValueError("试听输出或保留原件与独立归档不同")
    return {
        "ms": times,
        "result": {
            "wav": wav,
            "directory": sha256(body).hexdigest(),
            "events": len(data["events"]),
            "tracks": len(data["tracks"]),
            "parameters": digest(params),
            "matches": digest(found["events"]),
            "versions": found["versions"],
        },
    }


def execute(client, folder, env):
    cli = [sys.executable, "-B", "-m", "lol_audio_unpack"]
    args = [
        str(client),
        "Yasuo",
        "--locale",
        "zh_CN",
        "--event",
        EVENT,
        "--select",
        str(MEDIA),
        "--pcm",
    ]
    opts = {"cwd": folder, "env": env}
    help_ms, _ = timed(check_output, cli + ["--help"], **opts)
    cli_ms, output = timed(check_output, cli + args, **opts)
    detail = json.loads(output)
    command = [sys.executable, "-B", __file__, str(client), str(folder), "--worker"]
    row = json.loads(check_output(command, **opts))
    row["ms"].update(
        help=help_ms,
        cli=cli_ms,
        cli_candidates=detail["query_ms"],
        cli_wem=detail["wem_ms"],
        cli_pcm=detail["pcm"]["ready_ms"],
        cli_run=detail["total_ms"],
    )
    row["result"]["candidates"] = [c["id"] for c in detail["candidates"]]
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("client", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--rounds", type=int, default=8)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    client = args.client.resolve(strict=True)
    if args.worker:
        print(json.dumps(session(client)))
        return
    if args.rounds < 1:
        parser.error("轮数至少 1")
    root = args.folder.resolve()
    root.mkdir(parents=True)
    build = Build("v4", Path(sys.executable), ROOT)
    report = {"build": build.inspect(root), "rounds": []}
    for n in range(args.rounds + 1):
        folder = root / str(n)
        fresh_folder(folder)
        row = execute(client, folder, build.environment(folder))
        if row["result"] != report.setdefault("result", row["result"]):
            raise ValueError("工作台重复操作结果改变")
        report["rounds"].append(row["ms"])
    times = report["rounds"][1:]
    report["median_ms"] = {key: median(t[key] for t in times) for key in times[0]}
    dump(root / "interactive.json", report)
    print(report["median_ms"])


if __name__ == "__main__":
    main()
