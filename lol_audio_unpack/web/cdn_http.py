"""本机 CDN 的单次物理读取。共用一个总时限，重试不涉及清单解析和文件交付。"""

import errno
import socket
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import suppress
from datetime import UTC
from email.utils import parsedate_to_datetime
from http.client import IncompleteRead
from random import uniform
from threading import Event, Lock, local
from time import monotonic, sleep, time

import urllib3
from urllib3 import exceptions as http

# 沿用一次连接 10 秒、读取 15 秒的等待规模。排队、跳转、退避和慢速正文也计时。
_DEADLINE = 25.0
_POLL = 0.05
_TRANSIENT = {408, 429, 500, 502, 503, 504}
_workers = ThreadPoolExecutor(max_workers=16, thread_name_prefix="cdn-http")
_active = local()


class _Transfer:
    """调用线程负责监听取消。只有持有连接的工作线程能绑定和归还套接字。"""

    def __init__(self, timeout=_DEADLINE, *, on_transfer=None):
        self.end = monotonic() + timeout
        self.stop = Event()
        self.lock = Lock()
        self.sock = None
        self.on_transfer = on_transfer

    def remaining(self):
        left = self.end - monotonic()
        if self.stop.is_set() or left <= 0:
            raise TimeoutError
        return left

    def abort(self):
        self.stop.set()
        with self.lock:
            if self.sock is not None:
                with suppress(OSError):
                    self.sock.shutdown(socket.SHUT_RDWR)


class _Pool(urllib3.HTTPSConnectionPool):
    def _validate_conn(self, conn):
        # urllib3 在发请求前完成 TLS 校验。系统解析和握手无法抢占，迟到时禁止发 GET。
        transfer = _active.transfer
        transfer.remaining()
        super()._validate_conn(conn)
        with transfer.lock:
            transfer.remaining()
            transfer.sock = conn.sock

    def _put_conn(self, conn):
        # 正文读完时 urllib3 可自行归还连接。先解绑，避免取消旧请求误关复用者。
        transfer = _active.transfer
        with transfer.lock:
            transfer.sock = None
        super()._put_conn(conn)


HTTP = urllib3.PoolManager(maxsize=8)
HTTP.pool_classes_by_scheme = {**HTTP.pool_classes_by_scheme, "https": _Pool}


class ShortRead(EOFError):
    """响应头已核对，实际正文不足。"""


def _retry_after(value):
    if not value:
        return 0
    value = value.strip()
    if value.isascii() and value.isdecimal():
        return float(value)
    try:
        date = parsedate_to_datetime(value)
        if date.tzinfo is None:
            date = date.replace(tzinfo=UTC)
        return max(0, date.timestamp() - time())
    except ValueError, TypeError, OverflowError, OSError:
        return 0


def _transient(exc):
    if isinstance(exc, http.ProtocolError):
        # 非法分块和响应头也会表现为协议错误，只接受能确认的断线或截断。
        return any(
            isinstance(e, (ConnectionError, IncompleteRead))
            and not isinstance(e, http.InvalidChunkLength)
            for e in exc.args
        )
    if isinstance(exc, http.NameResolutionError):
        return getattr(exc.__cause__, "errno", None) == socket.EAI_AGAIN
    if isinstance(exc, http.NewConnectionError):
        return not isinstance(exc.__cause__, PermissionError)
    if isinstance(exc, http.InvalidChunkLength):
        return False
    if isinstance(
        exc,
        (ShortRead, http.TimeoutError, IncompleteRead, TimeoutError, ConnectionError),
    ):
        return True
    return isinstance(exc, OSError) and exc.errno in {
        errno.ENETUNREACH,
        errno.EHOSTUNREACH,
        errno.ENETRESET,
    }


def _request(transfer, pool, url, headers, consume):
    left = transfer.remaining()
    _active.transfer = transfer
    try:
        response = pool.request(
            "GET",
            url,
            headers=headers,
            preload_content=False,
            decode_content=False,
            retries=False,
            redirect=False,
            timeout=urllib3.Timeout(
                total=left, connect=min(10, left), read=min(15, left)
            ),
        )
        try:
            with response:
                transfer.remaining()
                try:
                    return consume(response, transfer.remaining)
                finally:
                    # 统计实际收到的正文，包含重试前的短读，不把 WAD 声明大小当作下载量。
                    if transfer.on_transfer and (size := response.tell()):
                        transfer.on_transfer(size)
        finally:
            response.release_conn()
    finally:
        del _active.transfer


def _run(transfer, check, *args):
    future = _workers.submit(_request, transfer, *args)
    try:
        while not future.done():
            wait([future], timeout=min(_POLL, transfer.remaining()))
            check()
        transfer.remaining()
        return future.result()
    finally:
        if not future.done():
            transfer.abort()
            future.cancel()


def _backoff(transfer, delay, check):
    if delay >= transfer.remaining():
        raise TimeoutError
    until = monotonic() + delay
    while (left := until - monotonic()) > 0:
        sleep(min(_POLL, left))
        check()


def fetch_once(url, headers, check, consume, *, timeout, on_transfer=None):
    """固定地址的单次 GET。由调用方处理响应状态，不跟随跳转或自动重试。"""
    check()
    transfer = _Transfer(timeout, on_transfer=on_transfer)
    result = _run(transfer, check, HTTP, url, headers, consume)
    check()
    return result


def fetch(pool, url, headers, check, consume, redirect, *, on_transfer=None):
    """由原调用线程核对读者和时限。取消时停止退避、打断套接字并丢弃迟到结果。"""

    def read(response, remaining):
        if response.status in {301, 302, 303, 307, 308}:
            return response.headers.get("Location", "")
        if response.status in _TRANSIENT:
            return _retry_after(response.headers.get("Retry-After"))
        return consume(response, remaining)

    transfer = _Transfer(on_transfer=on_transfer)
    seen = {url}
    for attempt in range(3):
        check()
        transfer.remaining()
        try:
            result = _run(transfer, check, pool, url, headers, read)
        except (OSError, http.HTTPError, ShortRead, IncompleteRead) as exc:
            if not _transient(exc) or attempt == 2:
                raise
            result = 0
        if isinstance(result, bytes):
            check()
            return result
        if isinstance(result, str):
            url = redirect(url, result)
            if url in seen:
                raise http.HTTPError("redirect loop")
            seen.add(url)
        elif attempt < 2:
            # 给同一时刻失败的相邻区间错开重试时间。服务器要求的等待不能截短。
            _backoff(transfer, max(result, uniform(0.2, 0.4) * 2**attempt), check)
    raise http.HTTPError("CDN request limit")
