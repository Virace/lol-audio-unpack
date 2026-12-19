"""在隔离子进程轮换已安装的 league-tools，比较同一客户端的 V4 只读请求。"""

import argparse
import json
import os
import subprocess
import sys
from contextlib import ExitStack
from hashlib import sha256
from importlib.metadata import distribution, version
from pathlib import Path
from statistics import median
from time import perf_counter_ns

ROOT = Path(__file__).resolve().parents[1]
EVENT = "Play_vo_Yasuo_YasuoR_cast3D"
MEDIA = 1578307795
# 国服 16.24.8476386 双平台归档，见项目外部 research/pcm16-yasuo-1578307795。
ARCHIVED_WEM = "55793a5a299d4651c935e70c36f7c902b871f47a918fba7f1f1c03f00cc172f8"


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def checked_package(folder):
    """只允许指定目录的安装包，避免扩展加载失败后把 Python 回退当作 Rust。"""
    sys.path[:0] = [str(folder), str(ROOT)]
    import league_tools

    from lol_audio_unpack import app

    package = folder / "league_tools"
    dist = distribution("league-tools")
    if (
        Path(league_tools.__file__).resolve().parent != package
        or dist.locate_file("league_tools").resolve() != package
        or Path(app.__file__).resolve().parents[2] != ROOT
    ):
        raise RuntimeError(f"导入位置与指定的 V4 或依赖目录不符 {folder}")
    native = sys.modules.get("league_tools._native")
    if native is None and any(package.glob("_native.*")):
        raise RuntimeError(f"包内扩展未加载 {package}")
    if native and Path(native.__file__).resolve().parent != package:
        raise RuntimeError(f"扩展路径不符 {native.__file__}")
    return {
        "directory": str(folder),
        "version": dist.version,
        "native": Path(native.__file__).name if native else None,
        "python": sys.version,
        "pyvgmstream": version("pyvgmstream"),
        "xxhash": version("xxhash"),
    }


def wem_hash(request):
    from lol_audio_unpack.app.request import prepare
    from lol_audio_unpack.lookup.query import query, select
    from lol_audio_unpack.lookup.resources import Client

    with ExitStack() as stack:
        client = Client(stack)
        locations, _ = query(prepare(request), client, {})
        data = select(locations, MEDIA, None).read()
        client.check()
        return sha256(data).hexdigest()


def measure(operation, *args):
    start = perf_counter_ns()
    result = operation(*args)
    return (perf_counter_ns() - start) / 1_000_000, result


def interactive(client, locale, times, reads):
    from lol_audio_unpack.app import Request, run

    request = Request(
        client=client,
        locale=locale,
        champion="Yasuo",
        event=EVENT,
        select_ids=[MEDIA],
        pcm=True,
    )
    # 首次可能含解码库延迟导入。每次重新执行查询，原件和 PCM 不写盘。
    response_hash = None
    repeats = []
    for index in range(12):
        elapsed, result = measure(run, request)
        if result["status"] != "ok" or not result.get("pcm", {}).get("first_frames"):
            raise RuntimeError(result.get("error", result["status"]))
        sample = {
            "candidates": result.pop("query_ms"),
            "pcm": result["pcm"].pop("ready_ms"),
            "request": elapsed,
        }
        if index == 0:
            times.update({f"first_{k}": v for k, v in sample.items()})
        else:
            repeats.append(sample)
        result.pop("total_ms")
        result.pop("wem_ms")
        reads["query"] = result.pop("query_wad_bytes")
        reads["pcm"] = result.pop("wad_bytes")
        current = digest(result)
        if response_hash and response_hash != current:
            raise ValueError("重复试听的候选、来源或解码结果不一致")
        response_hash = current
    for key in repeats[0]:
        times[f"repeat_{key}"] = median(row[key] for row in repeats)
    wem = wem_hash(request)
    build = result["versions"].get("content", "").split("+")[0]
    candidates = [row["id"] for row in result["candidates"]]
    if (
        locale == "zh_CN"
        and build == "16.24.8476386"
        and (wem != ARCHIVED_WEM or candidates != [MEDIA, 1773897622, 2132191535])
    ):
        raise ValueError(f"亚索 R 候选或原件与归档不符 {candidates} {wem}")
    return {
        "versions": result["versions"],
        "request_sha256": response_hash,
        "candidates": candidates,
        "wem_sha256": wem,
        "pcm": result["pcm"],
    }


def workbench(client, locale, times):
    from lol_audio_unpack.web.browse import directory_response

    scope = {
        "client": str(client),
        "locale": locale,
        "champion": "Yasuo",
        "skin_ids": [0],
        "with_events": True,
    }
    times["directory"], body = measure(directory_response, scope)
    cached = []
    for _ in range(11):
        elapsed, again = measure(directory_response, scope)
        if again != body:
            raise ValueError("工作台重复请求的目录不一致")
        cached.append(elapsed)
    times["repeat_directory"] = median(cached)
    data = json.loads(body)
    if data["warnings"] or not data["tracks"] or not data["events"]:
        raise ValueError(f"工作台目录不完整 {data['warnings']}")
    return {
        "directory_sha256": sha256(body).hexdigest(),
        "tracks": len(data["tracks"]),
        "events": len(data["events"]),
    }


def audit(client, locale, times, reads, verify):
    from lol_audio_unpack.app import Request, manifest, run

    request = Request(
        client=client, locale=locale, all_champions=True, all_maps=True, audit=True
    )
    evidence = []
    with ExitStack() as stack:
        if verify:
            # 审计响应只列出有问题的事件。仅预热时旁路核对全部关联与位置。
            from unittest.mock import patch

            link = manifest.link_events

            def record(relations, pairs):
                events = link(relations, pairs)
                evidence.append(
                    digest(([(n, c.location, c.offset) for n, c in pairs], events))
                )
                return events

            stack.enter_context(patch.object(manifest, "link_events", record))
        elapsed, result = measure(run, request)
    totals = result.get("totals", {})
    if (
        result["status"] not in ("ok", "partial")
        or not totals.get("positions")
        or totals["unstarted"]
        or not totals.get("relations", {}).get("events")
        or set(totals["statuses"]) - {"ok", "partial"}
        or (verify and len(evidence) != totals["planned"])
    ):
        raise RuntimeError(result.get("error", totals))
    reads["audit"] = result.pop("wad_bytes")
    reads["catalog"] = totals.pop("catalog_wad_bytes")
    totals.pop("wad_bytes")
    result.pop("total_ms")
    for row in result["targets"]:
        if row.get("error") or not row.get("positions"):
            raise ValueError((row["target"], row.get("error")))
        for key in ("ms", "query_wad_bytes", "wad_bytes"):
            row.pop(key)
    if not verify:
        times["audit"] = elapsed
    summary = {"audit_sha256": digest(result), "totals": totals}
    return summary, digest(evidence) if verify else None


def worker(args):
    package = checked_package(args.packages[0])
    times, reads = {}, {}
    results = interactive(args.client, args.locale, times, reads)
    results.update(workbench(args.client, args.locale, times))
    evidence = None
    if args.full:
        summary, evidence = audit(args.client, args.locale, times, reads, args.verify)
        results.update(summary)
    return {
        "package": package,
        "results": results,
        "evidence": evidence,
        "ms": times,
        "wad_bytes": reads,
    }


def compare(args):
    report = {"locale": args.locale, "packages": [], "rounds": []}
    order = list(range(len(args.packages)))
    for stage in range(args.rounds + 1):
        for index in order:
            folder = args.packages[index]
            print(f"{stage}/{args.rounds}  {folder.name}", file=sys.stderr, flush=True)
            command = [
                sys.executable,
                "-B",
                __file__,
                str(args.client),
                str(folder),
                "--worker",
                "--locale",
                args.locale,
            ]
            if args.full:
                command.append("--full")
            if stage == 0:
                command.append("--verify")
            row = json.loads(
                subprocess.check_output(
                    command,
                    env=dict(os.environ, PYTHONHASHSEED="0", PYTHONUTF8="1"),
                )
            )
            reference = report.setdefault("results", row["results"])
            if row["results"] != reference:
                different = [
                    k
                    for k in reference.keys() | row["results"].keys()
                    if reference.get(k) != row["results"].get(k)
                ]
                raise ValueError(f"第 {stage} 轮 {folder} 结果不一致 {different}")
            info = dict(row["package"], wad_bytes=row["wad_bytes"])
            if stage == 0:
                if row["evidence"] != report.setdefault(
                    "positions_events_sha256", row["evidence"]
                ):
                    raise ValueError(f"{folder} 位置或事件关联不一致")
                report["packages"].append(info)
            else:
                if info != report["packages"][index]:
                    raise ValueError(f"第 {stage} 轮 {folder} 环境或读取量改变")
                report["rounds"].append(
                    {"round": stage, "package": index, "ms": row["ms"]}
                )
        if stage:
            order = order[1:] + order[:1]
    for index, info in enumerate(report["packages"]):
        measurements = [
            row["ms"] for row in report["rounds"] if row["package"] == index
        ]
        info["median_ms"] = {
            key: median(m[key] for m in measurements) for key in measurements[0]
        }
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("client", type=Path, help="含亚索 R 样本的客户端根目录或 Game")
    parser.add_argument("packages", type=Path, nargs="+", help="各 wheel 独立安装目录")
    parser.add_argument("--locale", default="zh_CN")
    parser.add_argument(
        "--rounds", type=int, default=3, help="每个包的计时轮数，另预热一次"
    )
    parser.add_argument(
        "--full", action="store_true", help="同时审计全部常规英雄和地图"
    )
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--verify", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    args.client = args.client.resolve(strict=True)
    args.packages = [p.resolve(strict=True) for p in args.packages]
    if args.rounds < 1 or len(set(args.packages)) != len(args.packages):
        parser.error("轮数须为正整数，每个包使用独立目录")
    print(json.dumps(worker(args) if args.worker else compare(args), indent=2))


if __name__ == "__main__":
    main()
