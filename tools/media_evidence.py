"""按皮肤展开播放引用，按实际来源核对已交付的原件。"""

import hashlib
import json
import re
import sqlite3
from contextlib import closing

from .media_replay import require, write


def digest(rows):
    return hashlib.sha256(
        json.dumps(sorted(rows), ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()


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
