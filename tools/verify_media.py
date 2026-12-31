"""离线复查双清单。输入为独立验收表、真实响应目录和全新的工作目录。"""

import argparse
import hashlib
import io
import json
import multiprocessing
import time
import wave
from pathlib import Path

from .media_evidence import (
    check_directory,
    check_first_read,
    check_originals,
    relations,
)
from .media_replay import Replay, require, write


def export(run, scope, hero, skins, output, repeat):
    before = {p: p.stat().st_mtime_ns for p in output.rglob("*.wem")}
    with run.stage("export"):
        task = run.request(
            "start",
            {
                "kind": "batch",
                "label": hero,
                "scope": scope,
                "source_stamp": scope["source_stamp"],
                "targets": [{"id": hero, "skins": skins}],
                "filter": "all",
                "action": "export",
                "format": "wem",
                "organized": True,
                "separate": True,
                "output": str(output),
                "lobby": False,
            },
        )
        deadline = time.monotonic() + 180
        while task["status"] in ("running", "cancelling"):
            require(time.monotonic() < deadline, "导出超时", task["id"])
            time.sleep(0.025)
            task = run.request("task")
        write(run.folder / "job.json", task)
        require(
            task["status"] == "ok",
            "导出未完成",
            task["status"],
            run.folder / "job.json",
        )
    if repeat:
        (target,) = task["result"]["targets"]
        require(
            before and target["batch"]["reused"] == len(before),
            "重开未复用",
            target["batch"],
        )
        require(
            all(p.stat().st_mtime_ns == stamp for p, stamp in before.items()),
            "重复写入",
        )


def preview(run, scope, doc, number):
    (track,) = [t for t in doc["tracks"] if t["id"] == number]
    with run.stage("preview"):
        key = run.request(
            "preview",
            {
                "scope": scope,
                "stamp": doc["stamp"],
                "source": track["source"],
                "id": number,
            },
        )
        try:
            body = run.request("/preview/" + key)
        finally:
            run.request("release", {"key": key})
    with wave.open(io.BytesIO(body)) as wav:
        frames = wav.readframes(wav.getnframes())
        require(
            any(frames)
            and len(frames)
            == wav.getnframes() * wav.getnchannels() * wav.getsampwidth(),
            "解码数据不完整或静音",
        )
        write(
            run.folder / "preview.json",
            {
                "id": number,
                "length": len(body),
                "frames": wav.getnframes(),
                "rate": wav.getframerate(),
                "sha256": hashlib.sha256(body).hexdigest(),
            },
        )


def media(run, scope, hero, skins, label):
    selection = dict(scope, champion=hero, skin_ids=skins)
    with run.stage(label):
        doc = run.request("media", dict(selection, with_events=True))
    write(run.folder / (label + ".json"), doc)
    return doc


def urgot(run, scope, mode, cases, controls):
    if mode == "base":
        base = media(run, scope, "Urgot", [0], "base")
        require(len(base["tracks"]) == 414, "原皮位置数量", len(base["tracks"]))
    label = "switch" if mode == "base" else mode
    doc = media(run, scope, "Urgot", [23], label)
    check_directory(run, label, doc, [23], cases[(23,)]["relations"])
    require(len(doc["tracks"]) == 338, "23 号位置缺失")
    if mode == "restart":
        require(run.stages["restart"]["verified"] > 0, "未复用已验证片")
        require(not run.requests, "重启后重复下载")
        return
    if mode == "base":
        return
    cost = run.stages["cold"]
    # 仅对固定清单和完整 338 个位置的首次查找核对成本，同时防止把读取前移到打开来源时。
    require(
        0 < cost["ranges"] <= 81
        and cost["get"] + run.stages["open"]["get"] <= 96
        and cost["transfer"] + run.stages["open"]["transfer"] <= 30242736
        and cost["transfer"] <= 7593748
        and 0 < cost["logical"] <= 2830170,
        "冷查成本异常",
        cost,
    )
    check_first_read(run, "cold")
    hot = media(run, scope, "Urgot", [23], "hot")
    require(hot == doc and not run.stages["hot"]["get"], "重复查询结果变动或重复下载")
    pair = media(run, scope, "Urgot", [0, 23], "pair")
    require(len(pair["tracks"]) == 483, "合选位置数量")
    check_directory(run, "pair", pair, [0, 23], cases[(0, 23)]["relations"])
    skins = list(range(50))
    all_skins = media(run, scope, "Urgot", skins, "all")
    check_directory(run, "all", all_skins, skins, cases[tuple(skins)]["relations"])
    missing = [
        "Play_sfx_UrgotSkin32_Laugh3D_buffactivate",
        "Play_sfx_UrgotSkin32_UrgotP_hit",
    ]
    single = media(run, scope, "Urgot", [32], "skin32")
    require(
        relations(single, [32])
        == [r for r in relations(all_skins, skins) if r[0] == 32],
        "32 号单选与全选引用不同",
    )
    for result in (all_skins, single):
        require(
            sorted(
                e["name"]
                for e in result["events"]
                if 32 in e.get("skins", [32]) and e["status"] == "missing_event"
            )
            == missing,
            "32 号真实缺失变化",
        )
    (event,) = [e for e in doc["events"] if e["name"] == controls["event"]]
    require(
        sorted(n for n, _ in event["targets"])
        == sorted([controls["vo"], *controls["sfx"]]),
        "初遇阿狸引用不符",
    )
    preview(
        run,
        dict(scope, champion="Urgot", skin_ids=[23]),
        doc,
        controls["one_original"]["id"],
    )


def classics(run, scope, opened, pairs, client):
    from lol_audio_unpack.app import Request
    from lol_audio_unpack.app import run as query

    with run.stage("classic"):
        one = run.request(
            "classic-champions", {"scope": scope, "champion": "MonkeyKing"}
        )
        reply = run.request("classic-champions", {"scope": scope, "all": True})
        write(run.folder / "classic.json", reply)
    require(
        [r["id"] for r in one["entries"]] == ["Jade_Wukong"] and not one["missing"],
        "单查归属错误",
    )
    require(len(reply["entries"]) == 88 and not reply["missing"], "经典名单不完整")
    expected = json.loads(pairs.read_bytes())
    actual = {
        r["id"]: [r["number"], r["prime_alias"], r["prime_id"]]
        for r in reply["entries"]
    }
    require(len(expected) == 88 and actual == expected, "经典关联不符", run.folder)
    require(
        sorted(r["number"] for r in opened["entries"] if r["group"] == "map")
        == [0, 11, 12, 22, 30, 453],
        "地图范围错误",
    )
    if client:
        directory = query(Request(client=client, locale="zh_CN", champions=""))[
            "champions"
        ]
        local = {
            r["alias"]: [r["id"], r["prime_alias"], r["prime_id"]]
            for r in directory
            if "prime_id" in r
        }
        ordinary = {
            r["id"]: r["number"] for r in opened["entries"] if r["group"] == "champion"
        }
        require(
            len(directory) == 261
            and local == expected
            and len(ordinary) == 173
            and ordinary
            == {r["alias"]: r["id"] for r in directory if "prime_id" not in r},
            "目录与清单英雄不一致",
        )


def exercise(run, home, mode, table, args):
    client = args.client
    old = mode == "legacy"
    patch = "10.11" if old else "16.24"
    hero = "Yasuo" if mode in ("legacy", "current") else "Urgot"
    cases = {
        tuple(c["skins"]): c
        for c in table["cases"]
        if c["patch"] == patch and c["hero"] == hero
    }
    inputs = table["input"]
    pair = inputs["manifests"][patch]
    if mode not in ("restart", "repeat"):
        setup = {
            "action": "output",
            "root": str(home / "storage"),
            "onboarding": True,
            "previous_root": "",
        }
        if mode == "current" and client:
            setup = {
                "action": "onboard",
                "root": str(home / "storage"),
                "path": str(client),
                "locale": "zh_CN",
            }
        run.request("setup", setup)
    with run.stage("open"):
        info = run.request(
            "inspect-manifest", {k.lower(): {"manifest_id": v} for k, v in pair.items()}
        )
        require(
            info["manifest_id"] == pair["GAME"]
            and info["lcu"]["manifest_id"] == pair["LCU"],
            "清单身份错误",
        )
        scope = {"source_ref": info["source_ref"], "locale": inputs["voice"]}
        opened = run.request("open-manifest", scope)
        write(run.folder / "open.json", opened)
        scope["source_stamp"] = opened["source_stamp"]
        if not old:
            require(
                len(opened["entries"]) == 179
                and not any(x.get("prime_alias") for x in opened["entries"]),
                "首屏名单错误",
            )
    if mode == "classic":
        classics(run, scope, opened, args.pairs, client)
    elif mode in ("cold", "base", "restart"):
        urgot(run, scope, mode, cases, table["controls"])
    else:
        skins = [0] if hero == "Yasuo" else [23]
        case = cases[tuple(skins)]
        output = home / "wem"
        output.mkdir(exist_ok=mode == "repeat")
        export(run, scope, hero, skins, output, mode == "repeat")
        if mode == "direct":
            check_first_read(run, "export")
        doc = media(run, scope, hero, skins, "post_export")
        check_directory(run, "post_export", doc, skins, case["relations"])
        check_originals(run, output, doc, case["originals"])
        if mode == "repeat":
            require(not run.requests, "重开重复下载")
    if mode != "current" or not client:
        require(
            not any(row["install"] for row in run.stages.values()), "意外命中本机安装"
        )


def worker(args, mode, table):
    home = args.output / {"restart": "cold", "repeat": "direct"}.get(mode, mode)
    folder = home / mode
    folder.mkdir(parents=True)
    run = Replay(folder, args.capture)
    begin = time.perf_counter()
    run.serve(home, lambda r: exercise(r, home, mode, table, args))
    write(folder / "supplement.json", run.proof)
    write(
        folder / "total.json",
        {
            "seconds": time.perf_counter() - begin,
            "mode": mode,
            "sample_revision": table["revision"],
            "input_sha256": args.input_sha256,
            **{
                key: sum(row[key] for row in run.stages.values())
                for key in (
                    "get",
                    "ranges",
                    "transfer",
                    "logical",
                    "prefetch",
                    "install",
                    "verified",
                )
            },
        },
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, required=True)
    parser.add_argument("--capture", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--client", type=Path, help="仅用于对照目录和 16.24 亚索的本机片"
    )
    parser.add_argument("--pairs", type=Path, help="16.24 经典关联对照表")
    parser.add_argument(
        "--only", choices=["classic", "cold", "base", "direct", "legacy", "current"]
    )
    args = parser.parse_args()
    args.output = args.output.resolve()
    require(args.capture.is_dir(), "缺回放目录", args.capture)
    raw = args.cases.read_bytes()
    table = json.loads(raw)
    # 子进程使用同一份已解析样本，文件身份与本次任务编号分开保存。
    args.input_sha256 = hashlib.sha256(raw).hexdigest()
    inputs = table["input"]
    require(
        inputs["voice"] == "zh_CN"
        and inputs["include_events"]
        and not inputs["include_lobby"],
        "输入范围不符",
    )
    if args.only in (None, "classic") and not args.pairs:
        parser.error("复验经典名单需要 --pairs")
    if args.client:
        args.client = args.client.resolve(strict=True)
    args.output.mkdir(parents=True)
    groups = {
        "classic": ["classic"],
        "cold": ["cold", "restart"],
        "base": ["base"],
        "direct": ["direct", "repeat"],
        "legacy": ["legacy"],
        "current": ["current"],
    }
    failed = []
    for name, modes in groups.items():
        if args.only and args.only != name:
            continue
        for mode in modes:
            child = multiprocessing.get_context("spawn").Process(
                target=worker, args=(args, mode, table)
            )
            child.start()
            child.join()
            if child.exitcode:
                failed.append(mode)
                break
    require(not failed, "未通过", failed)
    if not args.only:
        base = json.loads((args.output / "base/base/base.json").read_bytes())
        full = json.loads((args.output / "cold/cold/all.json").read_bytes())
        require(
            relations(base, [0])
            == [r for r in relations(full, range(50)) if r[0] == 0],
            "原皮单选与全选引用不同",
        )
    print("验证通过", args.only or "全部场景", args.output)


if __name__ == "__main__":
    main()
