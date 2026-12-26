"""用完整内容多重集合对照两版可见产物。读取和摘要都在计时区间外。"""

import json
import wave
from collections import Counter
from hashlib import sha256

HEROES = {"Annie": 1, "Zilean": 26, "Rammus": 33, "Trundle": 48}
KNOWN_BUILDS = {"16.24.8458005", "16.24.8476386"}
# 两次修订的 WEM 已核对一致。V3 保留历史 PCM16，V4 由 wem-reference 独立量化。
KNOWN = {
    "wem": "f4f1023c539e152671ed77e2a00fe5bafd088d52d2f69e49a8137a81a393d283",
    "wav_v3": "b2efa74feb32cf189bf830ec70547d8058d31ad04e752195de48a6a8deeb6b77",
    "wav": "333ce3a87f2f24e915c6b7d9f14df51ef7b77143dacbabe92e5fc661db45f468",
}


def dump(path, data):
    with path.open("x", encoding="utf8") as out:
        json.dump(data, out, ensure_ascii=False, indent=2)


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def without_timing(result):
    """保留实际请求和完整逐目标答复，仅剔除两级墙钟读数。"""
    facts = dict(result)
    del facts["total_ms"]
    facts["targets"] = [
        {k: v for k, v in target.items() if k != "ms"} for target in result["targets"]
    ]
    return facts


def require_same_targets(result, path):
    """同版基准先确认目标范围一致，再核对共有目标的音频。"""
    if changes := result.get("target_changes"):
        raise ValueError(f"同版核对的目标范围有变化 {path} {changes}")


def comparison(result, path):
    """同库同版核对只允许耗时变化，保留请求、逐目标顺序、关系及诊断。"""
    require_same_targets(result, path)
    totals = result["totals"]
    batch = totals["batch"]
    if (
        not totals["positions"]
        or totals["unstarted"]
        or totals["planned"] != len(result["targets"])
        or any("ms" not in target for target in result["targets"])
        or totals["positions"] != batch["completed"]
        or totals["content_counts"] != {"same": totals["positions"]}
    ):
        raise ValueError(f"未逐项确认同版内容 {path}")
    return digest(without_timing(result))


def payload(path):
    if path.suffix.lower() == ".wem":
        return (), path.read_bytes()
    with wave.open(str(path), "rb") as stream:
        channels = stream.getnchannels()
        width = stream.getsampwidth()
        frames = stream.getnframes()
        pcm = stream.readframes(frames)
        if width != 2 or frames <= 0 or len(pcm) != frames * channels * width:
            raise ValueError(f"非完整 PCM16 {path}")
        return (channels, width, stream.getframerate(), frames), pcm


def visible(folder, generation, kind, build):
    if generation == 3:
        parent = folder / ("audios" if kind == "wem" else "wavs")
        (root,) = parent.glob("*/zh_CN/champions")
    else:
        root = folder / kind
    facts = Counter()
    counts = Counter()
    size = 0
    for path in root.rglob(f"*.{kind}"):
        name = path.relative_to(root).parts[0]
        hero = int(name.split("·")[0]) if generation == 3 else HEROES[name]
        number = int(path.stem.split("-")[0])
        props, data = payload(path)
        if not data:
            raise ValueError(f"空音频 {path}")
        facts[hero, number, props, sha256(data).hexdigest()] += 1
        counts[hero] += 1
        size += len(data)
    expected = set(HEROES.values()) if kind == "wem" else {1}
    if set(counts) != expected:
        raise ValueError(f"对象范围不同 {root} {counts}")
    checksum = digest(sorted(facts.items()))
    reference = "wav_v3" if generation == 3 and kind == "wav" else kind
    if build in KNOWN_BUILDS and checksum != KNOWN[reference]:
        raise ValueError(f"与 {reference} 完整内容基准不符 {root} {checksum} {counts}")
    return {
        "count": facts.total(),
        "bytes": size,
        "per_hero": counts,
        "sha256": checksum,
        "layout": digest(sorted(key[:3] for key in facts.elements())),
    }


def saved_contents(folder, names=HEROES):
    """核实 V4 离线转码读取的增量库，排除导出副本正确但库中原件错误。"""
    from lol_audio_unpack.app import automatic
    from lol_audio_unpack.app.library import Objects

    library = folder / "storage/library"
    (edition,) = (library / "versions").glob("auto-*")
    objects = Objects(library / "objects")
    facts = Counter()
    raw = set()
    for name in names:
        hero = HEROES[name]
        for item in automatic.manifest(edition, name)["items"]:
            data = objects.read(item)
            facts[hero, item["id"], (), sha256(data).hexdigest()] += 1
            raw.add((item["sha256"], item["bytes"]))
    return edition, digest(sorted(facts.items())), raw


def input_check(folder, expected):
    edition, actual, _ = saved_contents(folder)
    if actual != expected:
        raise ValueError(f"离线输入和导出的 WEM 不同 {edition}")
    return edition


def fixed_check(folder, build):
    """核对固定库的字节、成员重数和完整声明。安排在重复入库和核对之后。"""
    root = folder / "fixed"
    (edition,) = (root / "versions").glob("v*")
    facts = Counter()
    manifests = {}
    for name, hero in HEROES.items():
        path = edition / name / "collection.json"
        manifests[name] = sha256(path.read_bytes()).hexdigest()
        for item in json.loads(path.read_bytes())["items"]:
            key = item["sha256"]
            data = (root / "objects" / key[:2] / f"{key}.wem").read_bytes()
            if len(data) != item["bytes"] or sha256(data).hexdigest() != key:
                raise ValueError(f"固定库原件与清单不同 {path} {key}")
            facts[hero, item["id"], (), key] += 1
    checksum = digest(sorted(facts.items()))
    if build in KNOWN_BUILDS and checksum != KNOWN["wem"]:
        raise ValueError(f"固定库和历史原件不同 {edition}")
    return {"wem": checksum, "manifests": manifests}
