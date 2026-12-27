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
    def waiting(self, manifest, required, check, failures, close):
        def matches(number, bundle, start, end):
            # 同一分片可能有多个物理副本。读取器按内容共享在途请求。
            return any(
                chunk.bundle_id == bundle and start <= chunk.offset < end
                for chunk in manifest.chunk_locations(number)
            )

        def needs(bundle, start, end):
            return any(matches(number, bundle, start, end) for number in required)

        token = object()
        # 只在请求线程筛选尚未命中的片，避免合并 GET 后才拒绝而连带阻塞邻片。
        failed, merged = failures.setdefault(self, (set(), set()))
        if not failed.isdisjoint(required) or any(span <= required for span in merged):
            raise ManifestError("source_error", "fetch")
        with self.lock:
            self.waiters[token] = needs, check, close
        try:
            yield
        except ManifestError as exc:
            if exc.chunk_id is not None:
                # 整段传输失败只能否定同一请求。逐件读取仍可核对较小的独立范围。
                if exc.stage == "fetch":
                    start = exc.context["compressed_offset"]
                    end = start + exc.context["compressed_length"]
                    span = frozenset(
                        number
                        for number in required
                        if matches(number, exc.bundle_id, start, end)
                    )
                    if len(span) > 1:
                        merged.add(span)
                    else:
                        failed.add(exc.chunk_id)
                else:
                    failed.add(exc.chunk_id)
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
                    close()
                else:
                    live = True
            if not live:
                raise InterruptedError

        return fetch(check)
