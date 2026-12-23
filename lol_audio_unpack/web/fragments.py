"""按当前目录的声明和同号 WPK 原件核对 BNK 预加载片段。"""

from league_tools import compare_wem, inspect_wem

from ..app.layout import media_kind


class _Evidence:
    def __init__(self, indexes):
        self.indexes = indexes
        self.remaining = 4 * 1024 * 1024
        self.refs = {}

    def _prefetch(self, index, path):
        if path not in index.loaded:
            # 仅加载声明涉及的事件库，后续解析播放关系时沿用同一张图。
            cost = sum(e.record.compressed_size for e in index.client.entries(path))
            if cost > self.remaining:
                return set()
            self.remaining -= cost
        bank = index.load(path)[1].banks[path]
        return {ref.media_id for ref in bank.prefetch_refs()}

    def declared(self, number, sample, full):
        for index in self.indexes:
            for path, banks in index.linked.items():
                if sample not in banks or full not in banks:
                    continue
                if path not in self.refs:
                    try:
                        self.refs[path] = self._prefetch(index, path)
                    except EOFError, OSError, ValueError:
                        self.refs[path] = set()
                if number in self.refs[path]:
                    return True
        return False


def mark_fragments(locations, tracks, indexes):
    """标记证据完整的短位置，保留全部来源。每次目录查询单独限制额外读取量。"""
    evidence = _Evidence(indexes)
    for track in tracks:
        size = track["bytes"]
        if (
            not track["multiple"]
            or not track["source"].lower().endswith(".bnk")
            or "issue" in track
            or not 12 <= size <= 128 * 1024
            or evidence.remaining < size * 2
        ):
            continue
        clips = locations[track["id"]]
        samples = [c for c in clips if c.location["source"] == track["source"]]
        packs = [
            c
            for c in clips
            if c.location["bytes"] > size
            and c.read_prefix is not None
            and media_kind(c.location) == track["type"]
        ]
        if len(samples) != 1 or not packs:
            continue
        try:
            evidence.remaining -= size
            sample = samples[0]
            prefix = sample.read()
            info = inspect_wem(prefix)
            if info.status != "short":
                continue
            for full in packs:
                length = full.location["bytes"]
                if length != info.declared_length:
                    continue
                # 音乐可能共用另一首季节版的正文。Sound 还须核实同一声明中的预加载引用。
                if track["type"] != "MUS" and not evidence.declared(
                    track["id"], sample.location["path"], full.location["path"]
                ):
                    continue
                if evidence.remaining < size:
                    break
                evidence.remaining -= size
                candidate = full.read_prefix(limit=size)
                if compare_wem(prefix, candidate, length=length) == "exact":
                    track["fragment"] = True
                    break
        except EOFError, OSError, ValueError:
            continue
