"""服务内的清单引用。检测不会切换来源，打开成功后才允许该配音参与查询。"""

from contextlib import closing, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from secrets import token_urlsafe
from select import select
from socket import MSG_PEEK
from threading import BoundedSemaphore, Lock, Timer
from time import monotonic

from league_tools import EntryWindow

from ..lookup.game_files import GameFiles
from ..messages import error
from .cdn_cache import CdnCache, ChunkReader
from .manifest_input import ManifestInput, invalid, unavailable

_current = ContextVar("manifest_request", default=None)


def library_generation():
    """同一服务内，目录和清单请求随当前媒体库一起失效。"""
    owner = _current.get()
    if owner and owner.store:
        return owner.store.cache.library_generation
    return None


def failed_ranges():
    """重复读取的失败预算仅在当前请求或后台任务中共享。"""
    owner = _current.get()
    return owner.failed if owner else {}


def skipped_writes():
    """只在本次请求内记住不可写的缓存库。重试和其他窗口重新核实。"""
    owner = _current.get()
    return owner.skipped_writes if owner else set()


def service_health():
    owner = _current.get()
    if owner is None:
        return None
    if owner.health is None:
        from .cdn_ranges import ServiceHealth

        owner.health = ServiceHealth()
    return owner.health


@contextmanager
def reading_chunks(cache):
    """读锁随本次请求或任务持有，独立使用的文件窗口只保护当前调用。"""
    owner = _current.get()
    if owner is None:
        with closing(ChunkReader(cache)) as reader:
            yield reader
        return
    if owner.chunks is None:
        owner.chunks = ChunkReader(cache)
    yield owner.chunks


def release_chunks(cache, generations):
    owner = _current.get()
    if owner and owner.chunks and owner.chunks.cache is cache:
        check_cancelled()
        owner.chunks.release(generations)


def check_cancelled():
    """只探测已读完正文的连接。后台任务与提交它的 HTTP 连接相互独立。"""
    owner = _current.get()
    if owner and owner.cancelled and owner.cancelled.is_set():
        raise KeyboardInterrupt
    if owner and owner.health and owner.health.unavailable:
        raise error("cdn_service_unavailable")
    if owner and owner.store and owner.store.closed:
        raise unavailable()
    if owner is None or owner.connection is None:
        return
    sock = owner.connection
    try:
        if select([sock], [], [], 0)[0] and not sock.recv(1, MSG_PEEK):
            raise unavailable()
    except OSError as exc:
        raise unavailable() from exc


def game_root(choice, *, reuse=False):
    """稳定身份不含访问引用或下载地址。只向格式库提供当前文件的区间窗口。"""
    from .cdn_files import open_file
    from .cdn_media import MediaRanges

    def open_window(stack, file):
        source = stack.enter_context(open_file(file))

        def read_at(offset, length):
            window.requested_bytes += length
            return source.read_at(offset, length)

        window = stack.enter_context(EntryWindow(file.size, read_at))
        window.requested_bytes = 0
        return window

    def prefetch(file, ranges):
        with open_file(file) as source:
            source.prefetch(ranges)

    return GameFiles(
        choice.identity,
        choice.builds,
        choice.game.archives,
        open_window,
        prefetch=prefetch,
        assets=choice.lcu.archives if choice.lcu else (),
        media=MediaRanges(choice) if reuse else None,
        check_cancelled=check_cancelled,
    ).root


def map_wad_bytes(maps, number, locale):
    """只统计该地图的两个有效清单声明，不预读 WAD，也不估算实际传输量。"""
    if not number:
        return None
    name = f"Map{number}"
    base = maps.tree.files.get((maps / f"{name}.wad.client").path)
    voice = maps.tree.files.get((maps / f"{name}.{locale}.wad.client").path)
    if base and voice and base.size and voice.size:
        total = base.size + voice.size
        if 0 < total < 2**53:
            return total
    return None


@dataclass
class _Source:
    choice: object
    root: object
    key: tuple | None
    ref: str = field(default_factory=lambda: token_urlsafe(24))
    opened: dict = field(default_factory=dict)
    touched: float = field(default_factory=monotonic)
    readers: int = 0

    def describe(self, request):
        info = self.choice
        result = {
            "source_ref": self.ref,
            **info.game.describe(),
            "locales": info.locales,
            "locale": next(
                (
                    language
                    for language in ("zh_CN", "en_US")
                    if language in info.locales
                ),
                info.locales[0],
            ),
        }
        if info.lcu:
            result["lcu"] = info.lcu.describe()
        if request.versions is not None:
            # 已打开的清单可能来自另一次选版。本次回显同一份候选，避免再次刷新改变所选项。
            result.update(stale=request.stale, versions=request.versions)
        return result


class _Readers:
    """每个请求、任务、试听地址及其在途读取独立持有一份引用。"""

    def __init__(self, store, connection=None):
        self.store = store
        self.connection = connection
        self.cancelled = None
        self.failed = {}
        self.health = None
        self.skipped_writes = set()
        self.held = {}
        self.chunks = None

    def __enter__(self):
        self.token = _current.set(self)
        return self

    def __exit__(self, *_):
        _current.reset(self.token)
        self.close()

    def close(self):
        if self.chunks is not None:
            self.chunks.close()
            self.chunks = None
        if self.held:
            self.store.release(self.held)

    def acquire(self, ref):
        if ref not in self.held:
            self.held[ref] = self.store.acquire(ref)
        return self.held[ref]

    def fork(self, connection=None):
        other = _Readers(self.store, connection)
        if self.held:
            with self.store.lock:
                for ref, source in self.held.items():
                    source.readers += 1
                    other.held[ref] = source
        return other


def fork_readers():
    owner = _current.get()
    return owner.fork() if owner else _Readers(None)


def manifest_root(scope):
    """普通目录返回 None。含任一清单字段时严格核对整组，不回退到本机路径。"""
    if not ({"source_ref", "source_stamp"} & scope.keys()):
        return None
    ref, stamp, locale = (
        scope.get(k) for k in ("source_ref", "source_stamp", "locale")
    )
    if {"client", "library", "offline"} & scope.keys() or not all(
        isinstance(x, str) and x for x in (ref, stamp, locale)
    ):
        raise invalid()
    owner = _current.get()
    if not owner or not owner.store:
        raise error("expired")
    source = owner.acquire(ref)
    if source.opened.get(locale) != stamp:
        raise error("expired")
    return source.root


class ManifestStore:
    """空闲候选保留十分钟，已打开来源保留一小时。没有持有者时才回收。"""

    def __init__(self, cache=None):
        from .cdn_supplement import load_local

        self.supplement = load_local()
        self.cache = cache or CdnCache()
        self.lock = Lock()
        self.slots = BoundedSemaphore(2)
        self.sources = {}
        self.timer = None
        self.closed = False

    def request(self, connection=None):
        return _Readers(self, connection)

    def _expire(self):
        now = monotonic()
        for ref, source in list(self.sources.items()):
            limit = 3600 if source.opened else 600
            if not source.readers and (self.closed or now - source.touched >= limit):
                self.sources.pop(ref).choice.close()

    def _schedule(self):
        if not self.timer and self.sources and not self.closed:
            self.timer = Timer(60, self._sweep)
            self.timer.daemon = True
            self.timer.start()

    def _sweep(self):
        with self.lock:
            self.timer = None
            self._expire()
            self._schedule()

    def close(self):
        with self.lock:
            self.closed = True
            if self.timer:
                self.timer.cancel()
            self._expire()

    def acquire(self, ref):
        with self.lock:
            self._expire()
            if self.closed or ref not in self.sources:
                raise error("expired")
            source = self.sources[ref]
            source.readers += 1
            return source

    def release(self, held):
        with self.lock:
            for source in held.values():
                source.readers -= 1
                source.touched = monotonic()
            held.clear()
            if self.closed:
                self._expire()

    def _existing(self, request):
        self._expire()
        if self.closed:
            raise error("expired")
        key = request.reuse_key
        if key is None:
            return None
        for source in self.sources.values():
            if source.key == key and source.opened:
                source.choice.check_patch(request.expected_patch)
                source.touched = monotonic()
                return source.describe(request)

    def inspect(self, data):
        from .riot_cdn import inspect_manifest

        request = data if isinstance(data, ManifestInput) else ManifestInput.parse(data)
        key = request.reuse_key
        with self.lock:
            if existing := self._existing(request):
                return existing
        if not self.slots.acquire(blocking=False):
            raise unavailable()
        choice = None
        try:
            choice = inspect_manifest(request, cache=self.cache)
            # 只有整组来自默认官方地址的 ID 可以借用本地数据或登记定位证据。
            root = game_root(choice, reuse=key is not None)
            with self.lock:
                check_cancelled()
                if existing := self._existing(request):
                    return existing
                if len(self.sources) >= 8:
                    # 取消检测或候选洪泛不能挤掉已打开的来源。
                    idle = [
                        s
                        for s in self.sources.values()
                        if not s.opened and not s.readers
                    ]
                    if not idle:
                        raise unavailable()
                    oldest = min(idle, key=lambda s: s.touched)
                    self.sources.pop(oldest.ref).choice.close()
                source = _Source(choice, root, key)
                self.sources[source.ref] = source
                choice = None
                self._schedule()
                return source.describe(request)
        finally:
            if choice is not None:
                choice.close()
            self.slots.release()

    def open(self, data, server):
        from .sources import open_game

        if data.keys() != {"source_ref", "locale"} or not all(
            isinstance(v, str) and v for v in data.values()
        ):
            raise invalid()
        locale = data["locale"]
        source = _current.get().acquire(data["source_ref"])
        if locale not in source.choice.locales:
            raise invalid()
        with server.setup.lock:
            server.setup.check_idle(server)
            if server.setup.moving:
                raise error("migration_unfinished")
        result = open_game(source.root, locale, source.choice.locales)
        proof = self.supplement
        matched = proof and proof.matches(source, result)
        with server.setup.lock:
            check_cancelled()
            server.setup.check_idle(server)
            if server.setup.moving:
                raise error("migration_unfinished")
            source.opened[locale] = result["source_stamp"]
            if matched:
                source.root.tree.supplement = proof
        return dict(result, source_ref=source.ref)
