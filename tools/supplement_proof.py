"""对照已独立核实的单皮肤目录和交付原件，离线生成或复核跨皮肤补查事实。"""

import argparse
import hashlib
import json
import os
import re
import time
from contextlib import ExitStack
from pathlib import Path

from riotmanifest.manifest import restore

from lol_audio_unpack.app import Request
from lol_audio_unpack.lookup.catalog import Client, is_special_alias
from lol_audio_unpack.web.manifest_sessions import manifest_root

from .media_evidence import check_directory, digest
from .media_replay import Replay, require, write
from .supplement_scan import audio, enumerate_product, enumerate_raw, needed


def encode(value):
    return json.dumps(
        value,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    ).encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def parts(file, start, length):
    plan = file.plan([(start, length)])
    require(plan.hash_type == file.hash_type, "分片算法不符")
    rows = []
    cursor = 0
    for p in plan.parts:
        require(
            p.output == cursor and 0 <= p.offset < p.offset + p.length <= p.chunk.size,
            "分片范围不连续",
        )
        rows.append([f"{p.chunk.id:016X}", p.chunk.size, p.offset, p.length])
        cursor += p.length
    require(cursor == length, "未覆盖原件")
    return rows


def valid_body(body):
    require(
        len(body) >= 12
        and body[:4] == b"RIFF"
        and body[8:12] == b"WAVE"
        and int.from_bytes(body[4:8], "little") + 8 == len(body),
        "原件损坏或只有预载片段",
    )


def bind(scope, root, client):
    files = {}
    for role, paths in (("game", client.files), ("lcu", client.catalog.files)):
        require(paths, "缺少来源", role)
        for path in paths:
            f = root.tree.files[path.path]
            require(
                f"{f.manifest.manifest_id:016X}" == scope[role]["id"]
                and not f.link
                and path.name not in files,
                "文件身份错误",
                path.name,
            )
            files[path.name] = f
            scope["files"][path.name] = {
                "role": role,
                "path": f.name,
                "fileId": f"{f.id:016X}",
                "bytes": str(f.size),
                "hashType": f.hash_type,
            }
    return files


def build(scope, inventory, doc, client, files, originals):
    hero = inventory.hero
    skin = scope["skin"]
    require(
        hero["alias"] == scope["alias"] and skin in inventory.skins, "英雄或皮肤不符"
    )
    scope["championId"] = hero["id"]
    claims = inventory.claims
    names = sorted(s for s in claims if audio(s.split("/", 1)[1]))
    local = {s for s in names if skin in claims[s]}
    ids = needed(doc, local)
    records = inventory.records
    require(
        len(set(records)) == len(records)
        and all(s in names for n, s, off, size in records),
        "目录重项或来源未知",
    )
    bindings = sorted([s, sorted(skins)] for s, skins in claims.items())
    coverage = {
        "skins": inventory.skins,
        "declarations": len(bindings),
        "declarationsSha256": digest(bindings),
        "audioContainers": len(names),
        "positions": len(records),
        "positionsSha256": digest(records),
    }
    candidates = {}
    containers = {}
    for number in sorted(ids):
        matches = []
        for n, name, offset, length in sorted(records):
            if number != n:
                continue
            require(
                name not in local and name not in matches, "本组已有或同源重号", n, name
            )
            matches.append(name)
            wad, path = name.split("/", 1)
            rec = client.unique(path).record
            start, body = inventory.bodies[n, name]
            valid_body(body)
            base = start - rec.offset - offset
            require(
                len(body) == length
                and base >= 0
                and start + length <= rec.offset + rec.size,
                "原件越界",
                name,
                n,
            )
            desc = {
                "wad": wad,
                "path": path,
                "pathHash": f"{rec.path_hash:016X}",
                "entryHash": f"{rec.sha256:016X}",
                "wadOffset": str(rec.offset),
                "bytes": str(rec.size),
                "dataOffset": str(base),
                "declaredBy": sorted(claims[name]),
            }
            require(containers.setdefault(name, desc) == desc, "容器身份不一致", name)
            candidates.setdefault(n, []).append(
                {
                    "source": name,
                    "offset": str(offset),
                    "bytes": length,
                    "sha256": sha(body),
                    "parts": parts(files[wad], start, length),
                }
            )
        require(
            matches
            and len({(c["bytes"], c["sha256"]) for c in candidates[number]}) == 1,
            "同号冲突或缺件",
            number,
        )
        selected = [(s, size, h) for i, s, size, h in originals if i == number]
        require(
            len(selected) == 1
            and selected[0]
            in [(c["source"], c["bytes"], c["sha256"]) for c in candidates[number]],
            "不匹配已交付原件",
            number,
        )
    return {
        "format": "supplement-v1",
        "scope": scope,
        "coverage": coverage,
        "containers": containers,
        "media": [{"id": n, "candidates": items} for n, items in candidates.items()],
    }


def verify_bytes(raw, pin, reference):
    require(sha(raw) == pin, "与文件外摘要不符")
    require(raw == encode(reference), "与独立完整枚举不符")


def check_material(run, files, proof):
    # 不调用 File.plan。按清单顺序定位分片，从原始压缩区间重新取件。
    begin = time.perf_counter()
    blocks = {}
    checked = total = 0
    for item in proof["media"]:
        for row in item["candidates"]:
            desc = proof["containers"][row["source"]]
            file = files[desc["wad"]]
            start = (
                int(desc["wadOffset"]) + int(desc["dataOffset"]) + int(row["offset"])
            )
            end = start + row["bytes"]
            spans = []
            body = bytearray()
            pos = 0
            for chunk in file.chunks:
                lo, hi = max(start - pos, 0), min(end - pos, chunk.size)
                if lo < hi:
                    key = (file.hash_type, chunk)
                    if key not in blocks:
                        last = chunk.offset + chunk.compressed_size - 1
                        data = run.interval(
                            f"{chunk.bundle_id:016X}.bundle",
                            f"bytes={chunk.offset}-{last}",
                        )
                        blocks[key] = restore(chunk, file.hash_type, data)
                    body.extend(blocks[key][lo:hi])
                    spans.append([f"{chunk.id:016X}", chunk.size, lo, hi - lo])
                pos += chunk.size
                if pos >= end:
                    break
            require(
                spans == row["parts"]
                and len(body) == row["bytes"]
                and sha(body) == row["sha256"],
                "物理分片或原件不符",
                item["id"],
                row["source"],
            )
            checked += 1
            total += len(body)
    write(
        run.folder / "material.json",
        {
            "candidates": checked,
            "bytes": total,
            "chunks": len(blocks),
            "compressed": sum(chunk.compressed_size for _, chunk in blocks),
            "expanded": sum(map(len, blocks.values())),
            "seconds": time.perf_counter() - begin,
        },
    )


def collect(run, case, pair, locale, originals, verify):
    alias = case["hero"]
    (skin,) = case["skins"]
    scope = {
        "alias": alias,
        "skin": skin,
        "locale": locale,
        "kind": "ordinary",
        "files": {},
    }
    require(
        not is_special_alias(alias) and alias.isascii() and alias.isalnum(),
        "仅支持普通英雄内部名",
    )
    require(
        pair.keys() == {"GAME", "LCU"}
        and all(re.fullmatch("[0-9A-F]{16}", v) for v in pair.values()),
        "仅接受双清单 ID",
    )
    run.request(
        "setup",
        {
            "action": "output",
            "root": str(run.folder / "storage"),
            "onboarding": True,
            "previous_root": "",
        },
    )
    with run.stage("open"):
        for role, value in pair.items():
            scope[role.lower()] = {
                "id": value,
                "sha256": sha((run.capture / (value + ".manifest")).read_bytes()),
            }
        info = run.request(
            "inspect-manifest", {k.lower(): {"manifest_id": v} for k, v in pair.items()}
        )
        session = {"source_ref": info["source_ref"], "locale": locale}
        opened = run.request("open-manifest", session)
        session["source_stamp"] = opened["source_stamp"]
        write(run.folder / "builds.json", opened["builds"])
    with run.stage("query"):
        doc = run.request(
            "media", dict(session, champion=alias, skin_ids=[skin], with_events=True)
        )
        check_directory(run, "query", doc, [skin], case["relations"])
        require(
            sorted([t["id"], t["source"], t["bytes"]] for t in doc["tracks"])
            == sorted(r[:3] for r in originals),
            "实际位置不符",
        )
    with (
        run.stage("product" if verify else "raw"),
        run.manifests.request(),
        ExitStack() as stack,
    ):
        root = manifest_root(session)
        expected = "riot:{id}/{sha256}".format(
            **scope["game"]
        ) + "/lcu/{id}/{sha256}".format(**scope["lcu"])
        require(root.tree.identity == expected, "非同一官方双清单来源")
        client = Client(stack)
        request = Request(
            client=root, champion=alias, skin_ids=[skin], locale=locale, media=True
        )
        inventory = (enumerate_product if verify else enumerate_raw)(
            request, client, doc
        )
        files = bind(scope, root, client)
        result = build(scope, inventory, doc, client, files, originals)
        if verify:
            check_material(run, files, result)
        client.check()
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("cases", "originals", "capture", "work", "proof"):
        parser.add_argument("--" + flag, type=Path, required=True)
    parser.add_argument("--case", required=True)
    parser.add_argument(
        "--verify", metavar="SHA256", help="外部固定摘要，启用独立全选复核"
    )
    args = parser.parse_args()
    begin = time.perf_counter()
    table = json.loads(args.cases.read_bytes())
    (case,) = [c for c in table["cases"] if c["id"] == args.case]
    inputs = table["input"]
    require(
        inputs["include_events"]
        and not inputs["include_lobby"]
        and len(case["skins"]) == 1,
        "仅支持单皮肤、含事件、不含大厅",
    )
    originals = json.loads(args.originals.read_bytes())
    require(
        case["originals"]
        == {
            "count": len(originals),
            "bytes": sum(r[2] for r in originals),
            "sha256": digest(originals),
        },
        "缺独立交付依据",
    )
    verify = args.verify is not None
    load_seconds = None
    if verify:
        before = time.perf_counter()
        raw = args.proof.read_bytes()
        require(sha(raw) == args.verify, "与文件外摘要不符")
        load_seconds = time.perf_counter() - before
    folder = args.work.resolve()
    folder.mkdir(parents=True)
    run = Replay(folder, args.capture)

    def scenario(replay):
        proof = collect(
            replay,
            case,
            inputs["manifests"][case["patch"]],
            inputs["voice"],
            originals,
            verify,
        )
        if verify:
            verify_bytes(raw, args.verify, proof)
        else:
            with args.proof.open("xb") as out:
                out.write(encode(proof))

    # 生成与独立复核都不能消费本地启用的旧证据。
    os.environ.pop("LAU_LOCAL_SUPPLEMENT", None)
    run.serve(folder, scenario)
    data = raw if verify else args.proof.read_bytes()
    stats = {
        "mode": "verify" if verify else "generate",
        "bytes": len(data),
        "sha256": sha(data),
        "loadAndPinSeconds": load_seconds,
        "seconds": time.perf_counter() - begin,
    }
    print(stats)
    write(folder / "total.json", stats)


if __name__ == "__main__":
    main()
