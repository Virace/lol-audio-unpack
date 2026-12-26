"""核对多组整库测量的完整清单、工作量和导出证据，生成可追溯的逐目标数据。"""

import argparse
import csv
import json
from hashlib import sha256
from pathlib import Path

from evidence import digest, dump, require_same_targets, without_timing
from whole import load


def same(expected, key, value, folder):
    if expected.setdefault(key, value) != value:
        raise ValueError(f"{folder} 与参照组的 {key} 不同")


def reply_digest(folder, data):
    """输出根每轮不同，仍需比对相对路径、输入、完整诊断及各目标次序。"""
    root = folder.resolve()

    def relative(path):
        return Path(path).relative_to(root).as_posix()

    facts = without_timing(data)
    request = facts["request"] = dict(facts["request"])
    for key in ("collect", "compare", "export"):
        if request.get(key) is not None:
            request[key] = relative(request[key])
    if "version_dir" in facts:
        facts["version_dir"] = relative(facts["version_dir"])
    for row in facts["targets"]:
        for key in ("collection", "export"):
            if key in row:
                row[key] = relative(row[key])
        if "originals" in row:
            source = row["originals"]
            row["originals"] = dict(source, version=relative(source["version"]))
    return digest(facts)


def manifests(folder, result, normalized):
    edition = Path(result["version_dir"])
    signatures = {}
    for row in result["targets"]:
        name = row["target"]
        content = (edition / name / "collection.json").read_bytes()
        signatures[name] = sha256(content).hexdigest()
        if normalized is not None:
            # whole.py 在回读两代文件时同时记录了解析后清单的摘要。
            normalized[name] = digest(json.loads(content))
    if not signatures or len(signatures) != len(result["targets"]):
        raise ValueError(f"清单为空或目标重复 {folder}")
    return signatures


def measure(folder, step, expected, details):
    meta = load(folder / f"{step}.json")
    data = load(folder / f"{step}.stdout")
    if step == "compare":
        require_same_targets(data, folder)
    totals = data["totals"]
    batch = totals["batch"]
    if (
        data["status"] not in ("ok", "partial")
        or meta["code"] != (3 if data["status"] == "partial" else 0)
        or totals["unstarted"]
        or totals["planned"] != len(data["targets"])
        or not totals["positions"]
        or not batch["total"] == batch["completed"] == totals["positions"]
        or batch["unavailable"]
        or any(row.get("error") for row in data["targets"])
    ):
        raise ValueError(f"{folder} {step} 未完整执行")
    if step == "first":
        # 各组要求原始字节一致，第一组另给出与两代内容核对连接的凭据。
        normalized = None if "manifests" in expected else {}
        same(expected, "manifests", manifests(folder, data, normalized), folder)
        if normalized is not None:
            expected["normalized_manifests"] = normalized
    if step == "compare" and totals["content_counts"] != {"same": batch["total"]}:
        raise ValueError(f"{folder} 同版核对存在差异")
    if step == "export":
        proof = load(folder / "export-verified.json")
        if proof["totals"]["files"] != totals["positions"]:
            raise ValueError(f"{folder} 缺少可见文件")
        same(expected, "exported", proof, folder)
    same(expected, "order", [r["target"] for r in data["targets"]], folder)
    same(expected, step, totals, folder)
    same(expected, f"{step}_reply", reply_digest(folder, data), folder)
    checks = []
    for row in data["targets"]:
        item = {
            "target": row["target"],
            "status": row["status"],
            "positions": row["positions"],
            "requested_bytes": row["wad_bytes"],
            "query_bytes": row["query_wad_bytes"],
            "ids": row["ids"],
            "multiple_sources": row["multiple_sources"],
            **row["batch"],
            **row.get("relations", {}),
        }
        for key in ("event_counts", "content_counts", "relation_counts"):
            for status, count in row.get(key, {}).items():
                item[f"{key}_{status}"] = count
        if step == "export":
            item["originals_added"] = row["originals"]["added"]
            item["originals_reused"] = row["originals"]["reused"]
        checks.append(item)
        details.append(
            dict(group=folder.name, action=step, seconds=row["ms"] / 1000, **item)
        )
    same(expected, f"{step}_by_target", digest(checks), folder)
    seconds = meta["seconds"]
    return {
        "instrumented": meta.get("stages", False),
        "total_s": seconds,
        "inside_s": data["total_ms"] / 1000,
        "media_per_second": totals["positions"] / seconds,
        "manifest_sha256": digest(expected["manifests"]),
        "slowest": sorted(
            [(r["ms"] / 1000, r["target"]) for r in data["targets"]], reverse=True
        )[:10],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="新建的证据目录")
    parser.add_argument(
        "folders", type=Path, nargs="+", help="完成相同步骤的 full.py 目录"
    )
    args = parser.parse_args()
    expected = {}
    runs = {}
    details = []
    for folder in args.folders:
        if folder.name in runs:
            raise ValueError(f"测量目录重名 {folder}")
        steps = ["first"] + [
            step
            for step in ("repeat", "compare", "export")
            if any((folder / f"{step}.{ext}").exists() for ext in ("json", "stdout"))
        ]
        same(expected, "steps", steps, folder)
        runs[folder.name] = {
            step: measure(folder, step, expected, details) for step in steps
        }
    args.output.mkdir(parents=True)
    dump(args.output / "comparison.json", {"runs": runs, "verified": expected})
    with (args.output / "targets.csv").open(
        "x", encoding="utf-8-sig", newline=""
    ) as out:
        fields = list(dict.fromkeys(k for row in details for k in row))
        writer = csv.DictWriter(out, fieldnames=fields)
        writer.writeheader()
        writer.writerows(details)
    print(args.output)


if __name__ == "__main__":
    main()
