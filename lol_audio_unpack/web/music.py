"""只标记有对应完整音乐、且字节证据吻合的预加载片段。"""

from ..app.layout import media_kind


def _pack(client, streams, loc):
    # WPK 偏移由媒体目录给出，只读未压缩条目中与片段等长的前缀。
    key = loc["wad"], loc["path"]
    if key not in streams:
        streams[key] = None
        for entry in client.entries(loc["path"]):
            if entry.origin["wad"] == loc["wad"] and entry.record.type == 0:
                streams[key] = client.stack.enter_context(entry.open())
                break
    return streams[key]


def mark_fragments(client, locations, tracks):
    # 浏览的额外读取有上限，超限、来源不明或比较失败的条目仍正常展示。
    remaining = 4 * 1024 * 1024
    streams = {}
    for track in tracks:
        size = track["bytes"]
        if (
            track["type"] != "MUS"
            or not track["multiple"]
            or not track["source"].lower().endswith(".bnk")
            or "issue" in track
            or not 12 <= size <= 128 * 1024
            or remaining < size * 2
        ):
            continue
        clips = locations[track["id"]]
        samples = [c for c in clips if c.location["source"] == track["source"]]
        packs = [
            c
            for c in clips
            if c.location["bytes"] > size
            and c.location["path"].lower().endswith(".wpk")
            and media_kind(c.location) == "MUS"
        ]
        if len(samples) != 1 or not packs:
            continue
        try:
            remaining -= size
            prefix = samples[0].read()
            if prefix[:4] != b"RIFF" or prefix[8:12] != b"WAVE":
                continue
            declared = int.from_bytes(prefix[4:8], "little") + 8
            for full in packs:
                if remaining < size or full.location["bytes"] != declared:
                    continue
                stream = _pack(client, streams, full.location)
                if stream is None:
                    continue
                remaining -= size
                stream.seek(full.offset)
                if stream.read(size) == prefix:
                    track["fragment"] = True
                    break
        except EOFError, OSError, ValueError:
            continue
