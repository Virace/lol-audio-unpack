"""在一个目标内重叠独立文件操作，由请求线程按选择顺序领取结果。"""

import os
from contextlib import contextmanager
from functools import partial
from threading import Lock

from ..failures import stop_reason

# 同时打开太多小文件会反过来增加争用。回读核验在更低的并发度就趋于稳定。
_WORKERS = 12
READ_WORKERS = 4
_MAX_BYTES = 32 * 1024 * 1024


def blocks(items, weight):
    """先按输入大小分组再读 WAD，超出预算的单条独立处理。"""
    group = []
    buffered = 0
    for item in items:
        size = weight(item)
        if group and (len(group) >= _WORKERS * 4 or buffered + size > _MAX_BYTES):
            yield group
            group = []
            buffered = 0
        group.append(item)
        buffered += size
    if group:
        yield group


def object_jobs(submit=partial):
    """按同组的内容摘要串行化冲突，调用方按提交顺序领取每一项。"""
    seen = set()

    def schedule(digest, action, *args):
        # Windows 上首次改名时并发读取同一原件可能被拒绝。复用项稍后仍须核实完整字节。
        if digest in seen:
            return (
                partial(submit.run, action, *args)
                if isinstance(submit, Dispatch)
                else partial(action, *args)
            )
        seen.add(digest)
        return submit(action, *args)

    return schedule


@contextmanager
def executor(count: int, workers: int = _WORKERS):
    """返回提交函数，调用提交结果才取值或报告失败。小批直接在调用方执行。"""
    if count < 8 or workers == 1:
        yield partial
        return
    from concurrent.futures import ThreadPoolExecutor

    pool = ThreadPoolExecutor(max_workers=workers)

    def submit(action, *args):
        return pool.submit(action, *args).result

    try:
        yield submit
    finally:
        # 取消不再启动排队项。已有任务退出并清理临时文件后才能释放来源。
        pool.shutdown(wait=True, cancel_futures=True)


def _failed(exc):
    raise exc


def defer_errors(action, *args):
    """前置读取失败也按原次序报告，与后台交付失败走同一条逐项处理路径。"""
    try:
        return action(*args)
    except Exception as exc:  # noqa: BLE001  由调用方决定是否保留该项并继续。
        return partial(_failed, exc)


class NotStarted(Exception):
    """公共故障发生后尚未开始的工作，不再计入独立失败。"""


class Dispatch:
    """线程池和请求线程共享首个公共故障。仍按提交顺序收取已完成的结果。"""

    def __init__(self, submit):
        self.submit = submit
        self.failure = None
        self.lock = Lock()

    def stop(self, exc):
        if stop_reason(exc):
            with self.lock:
                self.failure = self.failure or exc
            return True
        return False

    def run(self, action, *args):
        if self.failure is not None:
            raise NotStarted
        try:
            return action(*args)
        except Exception as exc:
            self.stop(exc)
            raise

    def __call__(self, action, *args):
        if self.failure is not None:
            return partial(_failed, NotStarted())
        return self.submit(self.run, action, *args)


def _decoder_init():
    # 命令行只在父进程处理 Ctrl+C，在途文件必须完成独占发布或自行清理。
    import signal

    signal.signal(signal.SIGINT, signal.SIG_IGN)


class Decoders:
    """在有启动保护的命令行和工作台中，多个目标复用一组独立解码器。"""

    def __init__(self, stack):
        self.stack = stack
        self.pool = None

    def for_target(self, count):
        if self.pool is not None:
            return self.pool
        # 少量 WAV 的进程启动和传输成本高于收益。保留一个逻辑处理器给请求线程。
        limit = min(8 if count >= 1024 else 4, (os.process_cpu_count() or 1) - 1)
        if count < 512 or limit < 2:
            return None
        from concurrent.futures import ProcessPoolExecutor
        from multiprocessing import get_context

        self.pool = ProcessPoolExecutor(
            max_workers=limit,
            mp_context=get_context("spawn"),
            initializer=_decoder_init,
        )
        self.stack.callback(self.pool.shutdown, wait=True, cancel_futures=True)
        return self.pool
