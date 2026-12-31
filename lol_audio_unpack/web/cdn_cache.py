"""本机 Riot CDN 可重建数据。清单和分片各有容量预算，均不持有媒体库连接。"""

import sqlite3
from contextlib import closing, contextmanager, nullcontext, suppress
from dataclasses import dataclass
from hashlib import sha256
from secrets import token_bytes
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


@dataclass(frozen=True, slots=True)
class Piece:
    body: bytes
    generation: bytes | None = None


def _verified(db, key, *, chunk=False):
    column = "media" if chunk else "NULL"
    row = db.execute(
        f"SELECT digest, body, {column} FROM entries WHERE key=? AND "
        "length(digest)=32 AND length(body) BETWEEN 1 AND ?",
        (key, MAX_MANIFEST),
    ).fetchone()
    if row and isinstance(row[1], bytes) and row[0] == _digest(key, row[1]):
        return Piece(row[1], row[2])
    return None


def _room(db, limit, incoming, *, chunks=False, reader=None):
    """按实际页数预留空间。分片先淘汰普通正文，目录和混合片最后按写入顺序淘汰。"""
    page = db.execute("PRAGMA page_size").fetchone()[0]
    db.execute(f"PRAGMA max_page_count={limit // page}")
    allocated = db.execute("PRAGMA page_count").fetchone()[0]
    free = db.execute("PRAGMA freelist_count").fetchone()[0]
    need = (allocated - free) * page + incoming - limit
    if need <= 0:
        return True
    # 留出下一批写入空间，避免到达上限后每写一片就回收一次。
    need += limit // 32
    order = "media IS NULL, rowid" if chunks else "rowid"
    with reader.exclusive() if reader else nullcontext(True) as available:
        if not available:
            return False
        # 当前请求也可能刚刚预读。不要在本批消费之前淘汰它正在使用的热片。
        keep = reader.cache.recent.keys() if reader else set()
        rows = []
        for row, key, size in db.execute(
            f"SELECT rowid, key, length(body) FROM entries ORDER BY {order}"
        ):
            if key in keep:
                continue
            rows.append((row,))
            need -= size
            if need <= 0:
                break
        if need > 0:
            return False
        db.executemany("DELETE FROM entries WHERE rowid=?", rows)
        return True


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

    def _file(self, write):
        file = self.cache.folder(create=write) / self.name
        if not all(
            _regular(file.with_name(file.name + suffix))
            for suffix in ("", "-journal", "-wal", "-shm")
        ):
            raise ValueError
        if not write and not file.is_file():
            raise FileNotFoundError
        return file

    def _check(self, db, write):
        if db.execute("PRAGMA user_version").fetchone()[0] != self.version:
            raise ValueError

    def _connect(self, write):
        file = self._file(write)
        uri = file.as_uri() + ("?mode=rwc" if write else "?mode=ro")
        return connect(uri, uri=True, timeout=0.2)

    @contextmanager
    def _database(self, write, *, reader=None):
        if not write:
            with self._transaction(False, reader=reader) as db:
                yield db
            return
        from .manifest_sessions import skipped_writes

        skipped = skipped_writes()
        if self in skipped:
            raise PermissionError
        try:
            with self._transaction(True) as db:
                yield db
        except (OSError, sqlite3.Error) as exc:
            # 其他进程暂时持锁时允许下批重试。不可写只影响这个缓存的写入，已有内容仍可核验。
            if getattr(exc, "sqlite_errorcode", 0) & 255 not in {
                sqlite3.SQLITE_BUSY,
                sqlite3.SQLITE_LOCKED,
            }:
                skipped.add(self)
            raise

    @contextmanager
    def _transaction(self, write, *, reader=None):
        if not write and reader is not None:
            connection = nullcontext(reader.connection(self))
        else:
            connection = closing(self._connect(write))
        with connection as db, db:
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
            if db.execute("PRAGMA application_id").fetchone()[0] != self.application_id:
                raise ValueError
            self._check(db, write)
            yield db


class _Store(CacheDatabase):
    """短事务同时发布正文和校验信息。异常只影响缓存，不改动已经验证的读取结果。"""

    chunks = False

    def get(self, keys, *, reader=None):
        """只返回完整、长度受限且与本次查找键匹配的内容。"""
        result = {}
        with (
            suppress(*_CACHE_ERRORS),
            self.lock,
            self._database(False, reader=reader) as db,
        ):
            db.execute("BEGIN")
            chunk = self.chunks and db.execute("PRAGMA user_version").fetchone()[0]
            for key in keys:
                if piece := _verified(db, key, chunk=chunk):
                    result[key] = piece if self.chunks else piece.body
        return result

    def put(self, records, *, media=False, reader=None):
        """仅接受调用方已按当前 RMAN 核验的完整记录。保留并发发布的有效副本。"""
        if records:
            with suppress(*_CACHE_ERRORS), self.lock, self._database(True) as db:
                return self._insert(db, records, media, reader)
        return {}

    def _insert(self, db, records, media, reader):
        pending = []
        generations = {}
        for key, body in records.items():
            if not 0 < len(body) <= MAX_MANIFEST:
                continue
            if _verified(db, key) is not None:
                if self.chunks and not media:
                    db.execute("UPDATE entries SET media=NULL WHERE key=?", (key,))
                continue
            row = key, _digest(key, body), body
            if self.chunks:
                # 仅明确用于媒体正文的新片可以提前回收。每次重写都使用新世代。
                generation = token_bytes(16) if media else None
                generations[key] = generation
                row += (generation,)
            pending.append(row)
        if pending:
            size = sum(len(row[2]) + 4096 for row in pending)
            if not _room(db, self.limit, size, chunks=self.chunks, reader=reader):
                return {}
            values = "?,?,?,?" if self.chunks else "?,?,?"
            db.executemany(f"INSERT OR REPLACE INTO entries VALUES({values})", pending)
        return generations


class _Manifests(_Store):
    """清单 ID 与补丁的对应关系只用于查找已缓存的 RMAN，不记安装目录或本机版本。"""

    def remember(self, rows):
        with suppress(*_CACHE_ERRORS), self.lock, self._database(True) as db:
            page = db.execute("PRAGMA page_size").fetchone()[0]
            db.execute(f"PRAGMA max_page_count={self.limit // page}")
            db.execute(
                "CREATE TABLE IF NOT EXISTS patches("
                "key TEXT PRIMARY KEY, role TEXT NOT NULL, patch TEXT NOT NULL)"
            )
            db.execute("DELETE FROM patches WHERE key NOT IN (SELECT key FROM entries)")
            db.executemany(
                "INSERT OR IGNORE INTO patches SELECT key,?,? FROM entries WHERE key=?",
                rows,
            )

    def hints(self):
        """兼容只有正文的旧库。开发版本和同补丁的多次更新可以对应不同 ID。"""
        with suppress(*_CACHE_ERRORS), self.lock, self._database(False) as db:
            return db.execute(
                "SELECT role,patch,key FROM patches JOIN entries USING(key) "
                "WHERE role IN ('GAME','LCU') AND length(patch) BETWEEN 1 AND 64 "
                "AND typeof(key)='text' AND length(key)=16 AND key NOT GLOB '*[^0-9A-F]*' "
                "ORDER BY entries.rowid DESC LIMIT 64"
            ).fetchall()
        return []


class _Chunks(_Store):
    chunks = True
    version = 1
    schema = (
        "CREATE TABLE entries(key TEXT NOT NULL UNIQUE, digest BLOB NOT NULL, body BLOB NOT NULL, media BLOB)",
    )

    def _check(self, db, write):
        if db.execute("PRAGMA user_version").fetchone()[0] == 0:
            # LAU-07 尚无用途和世代。保留这些片，首次写入时才为已知布局增列。
            row = db.execute(
                "SELECT sql FROM sqlite_schema WHERE name='entries'"
            ).fetchone()
            if row != _Store.schema:
                raise ValueError
            if write:
                db.execute("ALTER TABLE entries ADD COLUMN media BLOB")
                db.execute(f"PRAGMA user_version={self.version}")
            return
        super()._check(db, write)

    def protect(self, keys):
        """任一目录读取都把同一键降为仅按普通容量上限淘汰，已排队的旧世代随之失效。"""
        if keys:
            with suppress(*_CACHE_ERRORS), self.lock, self._database(True) as db:
                db.executemany(
                    "UPDATE entries SET media=NULL WHERE key=? AND media IS NOT NULL",
                    ((k,) for k in keys),
                )

    def release(self, generations):
        with suppress(*_CACHE_ERRORS), self.lock, self._database(True) as db:
            db.executemany(
                "DELETE FROM entries WHERE key=? AND media=?", generations.items()
            )


class ChunkReader:
    """对空锁文件持有 SQLite 共享锁，覆盖同批预读至消费，不占用缓存库写锁。"""

    def __init__(self, cache):
        self.cache = cache
        self.db = None
        self._chunks = None
        self.local = None
        with suppress(*_CACHE_ERRORS):
            file = CacheDatabase(cache, "readers.lock", 0)._file(True)
            if file.exists() and file.stat().st_size:
                return
            self.db = connect(file.as_uri() + "?mode=rwc", uri=True, timeout=0.1)
            self._share()

    def connection(self, store):
        """本次请求沿用同一只读句柄。每批独立校验和结束事务，等待网络时不占分片库读锁。"""
        if store is not self.cache.chunks:
            raise ValueError
        if self._chunks is None:
            self._chunks = store._connect(False)
        return self._chunks

    def close(self):
        if self._chunks is not None:
            self._chunks.close()
            self._chunks = None
        if self.local is not None:
            self.local.close()
            self.local = None
        if self.db is not None:
            self.db.close()
            self.db = None

    def _share(self):
        try:
            self.db.execute("BEGIN")
            if (
                self.db.execute("PRAGMA journal_mode").fetchone()[0] != "delete"
                or self.db.execute("PRAGMA page_count").fetchone()[0] != 0
            ):
                self.close()
        except sqlite3.Error:
            self.close()

    @contextmanager
    def exclusive(self):
        """其他线程或进程仍在读取时不等待，不淘汰任何分片。"""
        db = self.db
        if db is None:
            yield False
            return
        try:
            try:
                db.rollback()
                db.execute("PRAGMA busy_timeout=0")
                db.execute("BEGIN EXCLUSIVE")
            except sqlite3.Error:
                yield False
            else:
                yield True
        finally:
            with suppress(sqlite3.Error):
                db.rollback()
                db.execute("PRAGMA busy_timeout=100")
                self._share()

    def release(self, generations):
        with self.exclusive() as available:
            if available:
                self.cache.chunks.release(generations)


class CdnCache:
    """服务启动时不访问磁盘。只有用户打开选版或实际使用清单时才读写。"""

    def __init__(self, *, development=False, on_transfer=None):
        from .cdn_index import MediaIndex
        from .cdn_local import Installations

        self.development = development
        # 物理请求可由清单库的工作线程发起，计量归属发起本次读取的缓存实例。
        self.on_transfer = on_transfer
        self.manifests = _Manifests(self, "manifests.sqlite3", _MANIFEST_BYTES)
        self.chunks = _Chunks(self, "chunks.sqlite3", _CHUNK_BYTES)
        self.index = MediaIndex(self)
        self.local = Installations()
        self.library_generation = object()
        self.recent = Recent(4096, bytes_limit=48 << 20, weight=lambda p: len(p.body))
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
        """同一清单 ID 或安装文件的并发读者先等本次结果发布，等待期间不持锁读取。"""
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
