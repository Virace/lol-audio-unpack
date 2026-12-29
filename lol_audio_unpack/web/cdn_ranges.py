"""将 RiotManifest 的共享物理请求关联到仍在等待的逻辑读取。"""

import errno
from contextlib import contextmanager
from threading import Lock

from riotmanifest import ManifestError
from urllib3.exceptions import HTTPError, NewConnectionError


class ServiceHealth:
    """按一次操作记录耗尽重试后的连接结果。单片损坏和 HTTP 响应不能证明整站失联。"""

    def __init__(self):
        self.lock = Lock()
        self.previous = None
        self.unavailable = False

    def observe(self, chunks, exc):
        with self.lock:
            if isinstance(exc, NewConnectionError) or (
                isinstance(exc, OSError)
                and exc.errno in {errno.ENETDOWN, errno.ENETUNREACH, errno.EHOSTUNREACH}
            ):
                # 同一分片可能合并读取、拆开重试或切换到另一个 Bundle 中的副本。
                if self.previous is not None and self.previous.isdisjoint(chunks):
                    self.unavailable = True
                self.previous = chunks
            else:
                self.previous = None


class RangeReaders:
    """按清单隔离。只在同一次任务内记住失败的区间，新任务可重新获取。"""

    def __init__(self):
        self.lock = Lock()
        self.waiters = {}

    @contextmanager
    def waiting(self, manifest, required, check, failures, close, *, health=None):
        def matches(number, bundle, start, end):
            # 同一分片可能有多个物理副本。读取器按内容共享在途请求。
            return any(
                chunk.bundle_id == bundle and start <= chunk.offset < end
                for chunk in manifest.chunk_locations(number)
            )

        def matching(bundle, start, end):
            for number in required:
                if matches(number, bundle, start, end):
                    yield number

        token = object()
        # 只在请求线程筛选尚未命中的片，避免合并 GET 后才拒绝而连带阻塞邻片。
        failed, merged = failures.setdefault(self, (set(), set()))
        if not failed.isdisjoint(required) or any(span <= required for span in merged):
            raise ManifestError("source_error", "fetch")
        with self.lock:
            self.waiters[token] = matching, check, close, health
        try:
            yield
        except ManifestError as exc:
            if exc.chunk_id is not None:
                # 整段传输失败只能否定同一请求。逐件读取仍可核对较小的独立范围。
                if exc.stage == "fetch":
                    start = exc.context["compressed_offset"]
                    end = start + exc.context["compressed_length"]
                    span = frozenset(matching(exc.bundle_id, start, end))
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
        observers = {}

        def check():
            # 传输线程不能持锁检查连接、规划分片或关闭窗口。关闭窗口会进入读取器的锁。
            with self.lock:
                snapshot = self.waiters.copy()
            live = False
            observers.clear()
            for token, (matching, check_reader, close, health) in snapshot.items():
                if token not in interested:
                    interested[token] = (
                        next(matching(bundle, offset, end), None) is not None
                    )
                if not interested[token]:
                    continue
                try:
                    check_reader()
                except ValueError, KeyboardInterrupt:
                    close()
                else:
                    live = True
                    if health is not None:
                        observers.setdefault(health, []).append(matching)
            if not live:
                raise InterruptedError

        try:
            data = fetch(check)
        except (OSError, HTTPError, ManifestError, EOFError, ValueError) as exc:
            for health, readers in observers.items():
                # 正常读取只需找到首个命中，失败才核对整个物理区间覆盖的分片。
                chunks = {
                    number
                    for matching in readers
                    for number in matching(bundle, offset, end)
                }
                health.observe(chunks, exc)
            raise
        for health in observers:
            health.observe(None, None)
        return data
