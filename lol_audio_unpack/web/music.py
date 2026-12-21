"""只标记有对应完整音乐、且字节证据吻合的预加载片段。"""

from league_tools import compare_wem, inspect_wem

from ..app.layout import media_kind


def mark_fragments(locations, tracks):
    # 浏览的额外读取有上限，超限、来源不明或比较失败的条目仍正常展示。
    remaining = 4 * 1024 * 1024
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
            and c.read_prefix is not None
            and media_kind(c.location) == "MUS"
        ]
        if len(samples) != 1 or not packs:
            continue
        try:
            remaining -= size
            prefix = samples[0].read()
            info = inspect_wem(prefix)
            if info.status != "short":
                continue
            for full in packs:
                length = full.location["bytes"]
                if remaining < size or length != info.declared_length:
                    continue
                remaining -= size
                candidate = full.read_prefix(limit=size)
                if compare_wem(prefix, candidate, length=length) == "exact":
                    track["fragment"] = True
                    break
        except EOFError, OSError, ValueError:
            continue
