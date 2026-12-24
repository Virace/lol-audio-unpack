"""将 RiotManifest 的共享物理请求关联到仍在等待的逻辑读取。"""

from contextlib import contextmanager
from threading import Lock

from riotmanifest import ManifestError


class RangeReaders:
    """按清单隔离。只在同一次任务内记住失败的区间，新任务可重新获取。"""

    def __init__(self):
        self.lock = Lock()
        self.waiters = {}

    @contextmanager
    def waiting(self, file, ranges, check, failures, close):
        # 同一片在后续文件中可能与邻片拼成更长的 GET。先按分片筛掉已失败
        # 的逻辑读取，不能等合并后再拒绝，否则会连带阻塞只依赖邻片的文件。
        chunks = None

        def required():
            nonlocal chunks
            if chunks is None:
                chunks = {part.chunk.id for part in file.plan(ranges).parts}
            return chunks

        def matches(number, bundle, start, end):
            # 同一分片可能有多个物理副本。读取器按内容共享在途请求。
            return any(
                chunk.bundle_id == bundle and start <= chunk.offset < end
                for chunk in file.manifest.chunk_locations(number)
            )

        def needs(bundle, start, end):
            if file is None:
                return True
            return any(matches(number, bundle, start, end) for number in required())

        token = object()
        # 失败集只在逻辑读者所在的请求线程访问，传输线程只查看等待者。
        failed = failures.setdefault(self, set())
        if file is not None and failed and not failed.isdisjoint(required()):
            raise ManifestError("source_error", "fetch")
        with self.lock:
            self.waiters[token] = needs, check, close
        try:
            yield
        except ManifestError as exc:
            if exc.chunk_id is not None:
                failed.add(exc.chunk_id)
                # 传输失败覆盖本次合并请求。解压或内容校验失败只影响坏片。
                if file is not None and exc.stage == "fetch":
                    start = exc.context["compressed_offset"]
                    end = start + exc.context["compressed_length"]
                    failed.update(
                        number
                        for number in required()
                        if matches(number, exc.bundle_id, start, end)
                    )
            raise
        finally:
            with self.lock:
                del self.waiters[token]

    def read(self, bundle, offset, length, fetch):
        """每个物理请求只调用一次 fetch。只取消已退出的窗口，不关闭共享清单。"""
        end = offset + length
        interested = {}

        def check():
            # 传输线程不能持锁检查连接、规划分片或关闭窗口。关闭窗口会进入读取器的锁。
            with self.lock:
                snapshot = self.waiters.copy()
            live = False
            for token, (needs, check_reader, close) in snapshot.items():
                if token not in interested:
                    interested[token] = needs(bundle, offset, end)
                if not interested[token]:
                    continue
                try:
                    check_reader()
                except ValueError, KeyboardInterrupt:
                    if close:
                        close()
                else:
                    live = True
            if not live:
                raise InterruptedError

        return fetch(check)
