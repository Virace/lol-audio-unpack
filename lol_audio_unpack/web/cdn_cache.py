"""本机 Riot CDN 可重建数据。清单和分片各有容量预算，均不持有媒体库连接。"""

import sqlite3
from contextlib import closing, contextmanager, suppress
from hashlib import sha256
from threading import Condition, Lock

from ..app import paths
from ..app.library import directory
from ..app.portable import connect
from .cache import Recent
from .manifest_input import MAX_MANIFEST

_MANIFEST_BYTES = 512 << 20
_CHUNK_BYTES = 4 << 30
_APPLICATION_ID = 0x4C415543  # LAUC
_CACHE_ERRORS = (OSError, ValueError, RecursionError, sqlite3.Error)


def _digest(key, body):
    # 绑定校验通过时的内容键，损坏的索引即使指向等长的另一片也不能命中。
    digest = sha256(key.encode("ascii") + b"\0")
    digest.update(body)
    return digest.digest()


def _regular(path):
    if path.is_symlink() or path.is_junction():
        return False
    return not path.exists() or path.is_file() and path.stat().st_nlink == 1


def _verified(db, key):
    row = db.execute(
        "SELECT digest, body FROM entries WHERE key=? AND "
        "length(digest)=32 AND length(body) BETWEEN 1 AND ?",
        (key, MAX_MANIFEST),
    ).fetchone()
    if row and isinstance(row[1], bytes) and row[0] == _digest(key, row[1]):
        return row[1]
    return None


def _room(db, limit, incoming):
    """按实际页数预留空间。先回收最早写入的记录，空闲页由 SQLite 直接复用。"""
    page = db.execute("PRAGMA page_size").fetchone()[0]
    db.execute(f"PRAGMA max_page_count={limit // page}")
    allocated = db.execute("PRAGMA page_count").fetchone()[0]
    free = db.execute("PRAGMA freelist_count").fetchone()[0]
    need = (allocated - free) * page + incoming - limit
    if need <= 0:
        return
    # 留出下一批写入空间，避免到达上限后每写一片就回收一次。
    need += limit // 32
    last = None
    for last, size in db.execute(
        "SELECT rowid, length(body) FROM entries ORDER BY rowid"
    ):
        need -= size
        if need <= 0:
            break
    if last is not None:
        db.execute("DELETE FROM entries WHERE rowid <= ?", (last,))


class CacheDatabase:
    """只打开缓存目录内本程序已知的格式。不同实例由 SQLite 串行提交。"""

    application_id = _APPLICATION_ID
    version = 0
    schema = (
        "CREATE TABLE entries(key TEXT NOT NULL UNIQUE, digest BLOB NOT NULL, body BLOB NOT NULL)",
    )

    def __init__(self, cache, name, limit):
        self.cache = cache
        self.name = name
        self.limit = limit
        self.lock = Lock()

    @contextmanager
    def _database(self, write):
        file = self.cache.folder(create=write) / self.name
        if not all(
            _regular(file.with_name(file.name + suffix))
            for suffix in ("", "-journal", "-wal", "-shm")
        ):
            raise ValueError
        if not write and not file.is_file():
            raise FileNotFoundError
        uri = file.as_uri() + ("?mode=rwc" if write else "?mode=ro")
        with closing(connect(uri, uri=True, timeout=0.2)) as db, db:
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_MANIFEST + 4096)
            db.execute("PRAGMA trusted_schema=OFF")
            if write:
                # 空文件在取得写锁时就可能被 SQLite 分配首页。
                new = not db.execute("PRAGMA page_count").fetchone()[0]
                db.execute("BEGIN IMMEDIATE")
                if new and not db.execute("PRAGMA application_id").fetchone()[0]:
                    db.execute(f"PRAGMA application_id={self.application_id}")
                    db.execute(f"PRAGMA user_version={self.version}")
                    for statement in self.schema:
                        db.execute(statement)
            if (
                db.execute("PRAGMA application_id").fetchone()[0] != self.application_id
                or db.execute("PRAGMA user_version").fetchone()[0] != self.version
            ):
                raise ValueError
            yield db


class _Store(CacheDatabase):
    """短事务同时发布正文和校验信息。异常只影响缓存，不改动已经验证的读取结果。"""

    def get(self, keys):
        """只返回完整、长度受限且与本次查找键匹配的内容。"""
        result = {}
        with suppress(*_CACHE_ERRORS), self.lock, self._database(False) as db:
            for key in keys:
                if (body := _verified(db, key)) is not None:
                    result[key] = body
        return result

    def put(self, records):
        """仅接受调用方已按当前 RMAN 核验的完整记录。保留并发发布的有效副本。"""
        if not records:
            return
        with suppress(*_CACHE_ERRORS), self.lock, self._database(True) as db:
            pending = []
            for key, body in records.items():
                if not 0 < len(body) <= MAX_MANIFEST:
                    continue
                if _verified(db, key) is not None:
                    continue
                pending.append((key, _digest(key, body), body))
            if pending:
                _room(db, self.limit, sum(len(row[2]) + 4096 for row in pending))
                db.executemany("INSERT OR REPLACE INTO entries VALUES(?,?,?)", pending)


class CdnCache:
    """服务启动时不访问磁盘。只有用户打开选版或实际使用清单时才读写。"""

    def __init__(self, *, development=False):
        from .cdn_index import MediaIndex

        self.development = development
        self.manifests = _Store(self, "manifests.sqlite3", _MANIFEST_BYTES)
        self.chunks = _Store(self, "chunks.sqlite3", _CHUNK_BYTES)
        self.index = MediaIndex(self)
        self.library_generation = object()
        self.recent = Recent(4096, bytes_limit=48 << 20)
        self._condition = Condition()
        self._inspecting = set()

    def folder(self, *, create=False):
        root = paths.cache_dir(development=self.development, create=create)
        folder = directory(root / "riot-cdn", create=create)
        if (folder / "library.json").is_file():
            raise ValueError
        return folder

    @contextmanager
    def inspecting(self, part, check):
        """同 ID 并发检测时，后来的窗口等待清单和版本分片发布，再独立核验。"""
        if not isinstance(part, str):
            yield
            return
        with self._condition:
            while part in self._inspecting:
                self._condition.wait(0.1)
                check()
            self._inspecting.add(part)
        try:
            yield
        finally:
            with self._condition:
                self._inspecting.remove(part)
                self._condition.notify_all()
