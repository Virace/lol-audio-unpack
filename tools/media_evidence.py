"""按皮肤展开播放引用，按实际来源核对已交付的原件。"""

import hashlib
import json
import os
import re
import sqlite3
from contextlib import closing

from .media_replay import require, write


def digest(rows):
    return hashlib.sha256(
        json.dumps(sorted(rows), ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()


def check_first_read(run, stage):
    """核对固定实样首查和直存。无证据时的区间并集来自优化前的完整回放。"""
    cost = run.stages[stage]
    if os.environ.get("LAU_LOCAL_SUPPLEMENT"):
        require(
            run.proof["loaded"]
            and run.proof["bytes"] == 8401
            and any(row["accepted"] for row in run.proof["checks"]),
            "指定的本地证据未命中",
            run.proof,
        )
        ranges, limit = (16, 3366438) if stage == "cold" else (71, 15635315)
    else:
        ranges, limit, expected = (
            (
                71,
                7593748,
                "5b07e44fbdb1d12afb9c7295f140c525cf4e3b34c0787fcfa508c5e4586da2c6",
            )
            if stage == "cold"
            else (
                83,
                19245217,
                "c1402f01ad4fc1a9d36cfbb356f37690a83c0049ed92e3d2cb865ed3e46de48d",
            )
        )
        merged = []
        requests = run.requests[run.stages["open"]["get"] :]
        spans = [
            (key, *map(int, header.removeprefix("bytes=").split("-")))
            for key, header, _ in requests
        ]
        for key, start, end in sorted(spans):
            if merged and merged[-1][0] == key and merged[-1][2] + 1 == start:
                merged[-1][2] = end
            else:
                merged.append([key, start, end])
        require(digest(merged) == expected, "完整补查遗漏、重叠或多取了区间", stage)
    require(
        cost["ranges"] <= ranges and cost["transfer"] <= limit,
        "首次读取成本异常",
        stage,
        cost,
    )


def relations(doc, skins):
    if len(skins) > 1:
        require(all(e.get("skins") for e in doc["events"]), "合选事件缺少皮肤归属")
    return sorted(
        [n, e["name"], e["hash"], sorted(e["targets"])]
        for e in doc["events"]
        for n in e.get("skins", skins)
    )


def check_directory(run, label, doc, skins, expected):
    rows = relations(doc, skins)
    stats = {
        "rows": len(rows),
        "references": sum(len(r[3]) for r in rows),
        "sha256": digest(rows),
    }
    write(run.folder / (label + "-relations.json"), stats)
    require(stats == expected, label, stats, expected)


def check_originals(run, output, doc, expected):
    (database,) = (output.parent / "storage/library/versions").glob("*/media.sqlite3")
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
        saved = {
            (n, source): json.loads(value)
            for n, source, value in db.execute("SELECT number,source,item FROM media")
        }
    # 工作台任务只展示部分文件。使用实际输出的完整编号，拒绝重复、缺失和额外文件。
    tracks = {t["id"]: t for t in doc["tracks"]}
    require(len(tracks) == len(doc["tracks"]), "样本出现一号多源，需逐位置复核")
    rows = []
    for path in output.rglob("*.wem"):
        match = re.search(r"(\d+)\.wem$", path.name)
        require(match, "无法识别编号", path)
        number = int(match[1])
        track = tracks.pop(number)
        data = path.read_bytes()
        require(len(data) == track["bytes"], path, len(data), track["bytes"])
        item = saved.pop((number, track["source"]))
        sha = hashlib.sha256(data).hexdigest()
        require(
            (item["bytes"], item["sha256"]) == (len(data), sha),
            "离线库与实际输出不符",
            number,
        )
        rows.append([number, track["source"], len(data), sha])
    write(run.folder / "originals.json", sorted(rows))
    stats = {
        "count": len(rows),
        "bytes": sum(r[2] for r in rows),
        "sha256": digest(rows),
    }
    require(
        not saved and not tracks and stats == expected,
        stats,
        expected,
        list(tracks)[:5],
    )
