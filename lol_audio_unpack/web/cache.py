"""按来源凭据短暂复用查询结果及探测用原件。不持有打开的文件或解码流。"""

from collections import OrderedDict
from dataclasses import dataclass
from threading import Lock


class Recent:
    def __init__(self, limit, *, bytes_limit=None, weight=len):
        self.lock = Lock()
        self.values = OrderedDict()
        self.limit = limit
        self.bytes_limit = bytes_limit
        self.weight = weight
        self.size = 0

    def get(self, key):
        with self.lock:
            if key in self.values:
                self.values.move_to_end(key)
                return self.values[key]
        return None

    def put(self, key, value):
        weight = self.weight(value)
        if self.bytes_limit and weight > self.bytes_limit:
            return
        with self.lock:
            if key in self.values:
                self.size -= self.weight(self.values.pop(key))
            self.values[key] = value
            self.size += weight
            while len(self.values) > self.limit or (
                self.bytes_limit and self.size > self.bytes_limit
            ):
                self.size -= self.weight(self.values.popitem(last=False)[1])

    def discard(self, key):
        with self.lock:
            if key in self.values:
                self.size -= self.weight(self.values.pop(key))

    def keys(self):
        with self.lock:
            return set(self.values)


@dataclass(frozen=True, slots=True)
class EventLinks:
    """保留原始声明、同号候选数与本次范围，不持有目录中的音频读取回调。"""

    rows: tuple
    multiple: dict
    context: dict

    def weight(self):
        return len(self.multiple) + sum(1 + len(ids) for _, ids in self.rows)


directories = Recent(48, bytes_limit=32 * 1024 * 1024)
# 区间按媒体位置数限制，事件按声明和关联的媒体数限制。只保留纯数据。
positions = Recent(24, bytes_limit=65536)
relations = Recent(12, bytes_limit=65536, weight=EventLinks.weight)
parameters = Recent(8192)
probes = Recent(128, bytes_limit=24 * 1024 * 1024, weight=lambda entry: len(entry[0]))

sharing = Recent(32)
families = Recent(16)
classic_champions = Recent(128, bytes_limit=2048, weight=len)
music_skins = Recent(512)
