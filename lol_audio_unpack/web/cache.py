"""只缓存有来源凭据的查询结果。不持有客户端文件、音频原件或解码流。"""

from collections import OrderedDict
from threading import Lock


class Recent:
    def __init__(self, limit, *, bytes_limit=None):
        self.lock = Lock()
        self.values = OrderedDict()
        self.limit = limit
        self.bytes_limit = bytes_limit
        self.size = 0

    def get(self, key):
        with self.lock:
            if key in self.values:
                self.values.move_to_end(key)
                return self.values[key]
        return None

    def put(self, key, value):
        if self.bytes_limit and len(value) > self.bytes_limit:
            return
        with self.lock:
            self.size -= len(self.values.pop(key, ()))
            self.values[key] = value
            self.size += len(value)
            while len(self.values) > self.limit or (
                self.bytes_limit and self.size > self.bytes_limit
            ):
                self.size -= len(self.values.popitem(last=False)[1])


directories = Recent(48, bytes_limit=32 * 1024 * 1024)
parameters = Recent(8192)

sharing = Recent(32)
