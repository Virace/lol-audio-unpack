"""大批量独立 WAV。分别从客户端和本轮自动库导出，核实每个位置和完整成品。"""

from hashlib import sha256
from pathlib import Path

from evidence import digest, payload

# 16.24.8476386 的逐位置原件与 wem-reference 按 wwise-vorbis-v1 独立生成的成品。
_ORIGINALS = "6e670a9033ce08e981c8d6cba229b0bbeeb11df11639acc4c448103194176e72"
_OUTPUT = "bb9966b8682f1ee35411a29482cce6ab2ca934496c78612652c0358ea5573b31"


def inputs(folder):
    from lol_audio_unpack.app import automatic
    from lol_audio_unpack.app.library import Objects

    library = folder / "storage/library"
    (edition,) = (library / "versions").glob("auto-*")
    objects = Objects(library / "objects")
    positions = []
    for item in automatic.manifest(edition, "Yasuo")["items"]:
        data = objects.read(item)
        positions.append(
            (item["id"], item["source"], sha256(data).hexdigest(), len(data))
        )
    numbers = {entry[0] for entry in positions}
    if not numbers or len(positions) != len(numbers):
        raise ValueError("此样本要求亚索的媒体编号在所选范围内唯一，请核实客户端和样本")
    return edition, numbers, digest(sorted(positions))


def outputs(folder: Path, numbers, raw, version):
    facts = {}
    size = 0
    for path in folder.rglob("*.wav"):
        number = int(path.stem)
        if number in facts:
            raise ValueError(f"输出有重复编号 {number}")
        props, pcm = payload(path)
        size += len(pcm)
        facts[number] = (
            props,
            sha256(pcm).hexdigest(),
            sha256(path.read_bytes()).hexdigest(),
        )
    checksum = verify(facts, numbers, raw, version)
    return {"originals": raw, "files": checksum, "count": len(facts), "pcm_bytes": size}


def verify(facts, numbers, raw, version):
    """命令行独立文件和工作台合并后的逐项内容共用同一个预期。"""
    if facts.keys() != numbers:
        raise ValueError("WAV 交付与原始位置不一致")
    checksum = digest(facts)
    if version == "16.24.8476386" and (raw, checksum) != (_ORIGINALS, _OUTPUT):
        raise ValueError("大批量导出的原件、PCM 或完整文件与独立归档不符")
    return checksum


def measure(build, folder, args, execute):
    root = folder / "large"
    root.mkdir()
    options = [
        "--export",
        root / "online",
        "--format",
        "wav",
        "--sample-format",
        "pcm16",
        "--summary",
    ]
    online = execute(
        build,
        folder,
        "large_online",
        [args.client, "Yasuo", "--all-skins", "--locale", "zh_CN", *options],
        args.mode,
    )
    edition, numbers, raw = inputs(folder)
    online["output"] = outputs(root / "online", numbers, raw, args.build)
    options[1] = root / "offline"
    offline = execute(
        build,
        folder,
        "large_offline",
        [edition, "Yasuo", "--offline", *options],
        args.mode,
    )
    offline["output"] = outputs(root / "offline", numbers, raw, args.build)
    if online["output"] != offline["output"]:
        raise ValueError("在线与离线的完整 WAV 不同")
    return online, offline
