"""按本次 V4 名单测 V3 整库，再逐目标回读两套真实文件，统计多重集合的差异。"""

import argparse
import json
import os
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path

from evidence import digest, dump
from run import Build, execute


def load(path):
    return json.loads(path.read_bytes())


def extract(first, folder, source, python):
    root = Path(first["request"]["client"])
    heroes = [
        str(row["champion"]["id"]) for row in first["targets"] if "champion" in row
    ]
    maps = [
        row["target"][4:]
        for row in first["targets"]
        if row["target"].startswith("map-")
    ]
    if len(heroes) + len(maps) != first["totals"]["planned"] or not heroes or not maps:
        raise ValueError("不能确定完整范围")
    folder.mkdir(parents=True)
    build = Build("v3", python.absolute(), source.resolve(strict=True))
    dump(folder / "environment.json", build.inspect(folder))
    command = [
        "update",
        "extract",
        "--champions",
        ",".join(heroes),
        "--maps",
        ",".join(maps),
        "--game-path",
        root,
        "--game-region",
        first["request"]["locale"],
        "--output-path",
        folder / "v3",
        "--no-lobby-audio",
        "--exclude-type",
        "",
    ]
    execute(build, folder, "whole", command, "time")


def read(path):
    data = path.read_bytes()
    return sha256(data).hexdigest(), len(data)


def previous(root, first):
    locale = first["request"]["locale"]
    (audio,) = (root / "v3/audios").glob(f"*/{locale}")
    aliases = {
        row["champion"]["id"]: row["target"]
        for row in first["targets"]
        if "champion" in row
    }
    targets = {}
    for kind in ("maps", "champions"):
        for folder in (audio / kind).iterdir():
            if not folder.is_dir():
                continue
            number = int(folder.name.split("·")[0])
            name = aliases[number] if kind == "champions" else f"map-{number}"
            if name in targets:
                raise ValueError(f"多个可见目录 {name}")
            targets[name] = folder
    if set(targets) != {row["target"] for row in first["targets"]}:
        raise ValueError("两版目标集合不一致")
    return targets


def visible_records(folder, pool):
    files = [
        Path(parent) / f
        for parent, _, names in os.walk(folder)
        for f in names
        if f.lower().endswith(".wem")
    ]
    values = pool.map(read, files, buffersize=48)
    return Counter(
        (int(path.stem), key, size)
        for path, (key, size) in zip(files, values, strict=True)
    )


def current_records(edition, name, pool):
    data = load(edition / name / "collection.json")
    records = data["items"]
    files = {item["sha256"]: item["bytes"] for item in records}
    objects = edition.parents[1] / "objects"
    paths = [objects / key[:2] / f"{key}.wem" for key in files]
    for wanted, actual in zip(
        files.items(), pool.map(read, paths, buffersize=48), strict=True
    ):
        if wanted != actual:
            raise ValueError(f"库内内容不符 {name} {wanted} {actual}")
    entries = Counter((item["id"], item["sha256"], item["bytes"]) for item in records)
    return entries, digest(data)


def verify_export(folder):
    """对照同范围的固定库，核实自动库的位置、实际原件和每份独立导出。"""
    from lol_audio_unpack.app import automatic

    first = load(folder / "first.stdout")
    result = load(folder / "export.stdout")
    if {r["target"] for r in first["targets"]} != {
        r["target"] for r in result["targets"]
    }:
        raise ValueError("固定库和导出范围不一致")
    totals = Counter()
    targets = {}
    with ThreadPoolExecutor(max_workers=6) as pool:
        for row in result["targets"]:
            name = row["target"]
            fixed = load(Path(first["version_dir"]) / name / "collection.json")["items"]
            edition = Path(row["originals"]["version"])
            saved = automatic.manifest(edition, name)["items"]
            records = {(r["id"], r["source"]): (r["sha256"], r["bytes"]) for r in fixed}
            if (
                len(records) != len(fixed)
                or len(saved) != len(records)
                or records
                != {(r["id"], r["source"]): (r["sha256"], r["bytes"]) for r in saved}
            ):
                raise ValueError(f"自动库或位置差异 {name}")
            originals = edition.parents[1] / "objects"
            files = {sha: size for sha, size in records.values()}
            paths = [originals / sha[:2] / f"{sha}.wem" for sha in files]
            if list(pool.map(read, paths, buffersize=48)) != list(files.items()):
                raise ValueError(f"自动库原件不符 {name}")
            counts = Counter(n for n, _ in records)
            expected = {}
            for (number, source), media in records.items():
                suffix = (
                    "-" + sha256(source.encode()).hexdigest()[:16]
                    if counts[number] > 1
                    else ""
                )
                expected[f"{number}{suffix}.wem"] = media
            visible = list(Path(row["export"]).rglob("*.wem"))
            actual = dict(
                zip(
                    (p.name for p in visible),
                    pool.map(read, visible, buffersize=48),
                    strict=True,
                )
            )
            if (
                len(visible) != len(fixed)
                or len(actual) != len(fixed)
                or actual != expected
            ):
                raise ValueError(f"可见 WEM 文件与固定库不符 {name}")
            targets[name] = digest(actual)
            totals.update(
                files=len(visible), bytes=sum(size for _, size in actual.values())
            )
    if totals["files"] != first["totals"]["positions"]:
        raise ValueError("导出文件总数不符")
    report = folder / "export-verified.json"
    evidence = {"totals": totals, "targets": targets}
    if not report.exists():
        dump(report, evidence)
    elif load(report) != evidence:
        raise ValueError("本次复核与已存导出证据不同")
    print("export-verified", totals, flush=True)


def verify(first, folder):
    if load(folder / "whole.json")["code"] != 0:
        raise ValueError("V3 任务没有完整执行")
    old = previous(folder, first)
    edition = Path(first["version_dir"])
    totals = Counter()
    targets = {}
    old_keys, new_keys = set(), set()
    with ThreadPoolExecutor(max_workers=6) as pool:
        for idx, row in enumerate(first["targets"], 1):
            name = row["target"]
            before = visible_records(old[name], pool)
            after, manifest = current_records(edition, name, pool)
            if not before or after.total() != row["positions"]:
                raise ValueError(f"缺少位置 {name}")
            old_keys.update(k[1] for k in before)
            new_keys.update(k[1] for k in after)
            counts = Counter(
                v3=before.total(),
                v4=after.total(),
                common=(before & after).total(),
                v3_only=(before - after).total(),
                v4_only=(after - before).total(),
            )
            totals.update(counts)
            targets[name] = {
                "counts": counts,
                "v3": digest(sorted(before.items())),
                "v4": digest(sorted(after.items())),
                "manifest": manifest,
            }
            if idx % 20 == 0:
                print(idx, name, dict(totals), flush=True)
    report = {
        "targets": targets,
        "totals": totals,
        "v3_unique": len(old_keys),
        "v4_unique": len(new_keys),
        "new_contents": len(new_keys - old_keys),
        "old_contents_missing": len(old_keys - new_keys),
    }
    dump(folder / "verification.json", report)
    print(totals, flush=True)
    if totals["v3_only"]:
        raise ValueError("存在 V3 独有记录，应逐项检查")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("v4", type=Path, help="full.py 的输出目录")
    parser.add_argument("folder", type=Path)
    parser.add_argument("--v3-src", type=Path)
    parser.add_argument("--v3-python", type=Path)
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    first = load(args.v4 / "first.stdout")
    folder = args.folder.resolve()
    if not args.verify_only:
        if not args.v3_src or not args.v3_python:
            parser.error("需要 V3 源码目录和解释器")
        extract(first, folder, args.v3_src, args.v3_python)
    verify(first, folder)


if __name__ == "__main__":
    main()
