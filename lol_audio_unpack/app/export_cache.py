"""按实际成品路径保存最近一次核实结果。缓存不保存音频，也不作为媒体库索引。"""

import json
import os
import sqlite3
from contextlib import closing, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from hashlib import sha256
from itertools import batched
from pathlib import Path
from shutil import disk_usage

from ..failures import stop_reason
from . import paths
from .library import directory, encode
from .portable import connect
from .products import Receipt, candidate

_APPLICATION = 0x4C415545  # LAUE
_BUDGET = 512 * 1024 * 1024
_MAX_ENTRY = 256 * 1024
_CACHE_ERRORS = (OSError, ValueError, TypeError, RecursionError, sqlite3.Error)
_available = ContextVar("export_cache_available", default=None)


@contextmanager
def cache_session():
    """同一批任务的各目标可能写进不同目录，缓存不可用时只试一次。"""
    with _available.set(True):
        yield


def path_key(path):
    # 位置只用于精确匹配。缓存不必保留用户选择的目录和文件名。
    return sha256(os.fsencode(os.path.normcase(os.path.abspath(path)))).digest()


def _stamp(value):
    if len(value) != 4 or not all(type(n) is int for n in value):
        raise ValueError
    return tuple(value)


def _digest(value):
    raw = bytes.fromhex(value)
    if len(raw) != 32:
        raise ValueError
    return raw


@dataclass(slots=True)
class Product:
    receipt: Receipt
    format: str
    # 不同 WEM 可能生成完全相同的 WAV。保留同一成品合并过的输入凭据。
    inputs: dict[bytes, tuple]
    base: bytes = b""

    def pack(self, key):
        receipt = self.receipt
        body = encode(
            [
                self.format,
                receipt.stamp,
                receipt.digest.hex(),
                receipt.frames,
                receipt.sample_format,
                [(digest.hex(), stamp) for digest, stamp in self.inputs.items()],
            ]
        )
        return key, self.base, body, sha256(key + self.base + body).digest()


def _unpack(root, relative, key, base, body, checksum):
    if sha256(key + base + body).digest() != checksum:
        return None
    fmt, stamp, value, frames, actual, inputs = json.loads(body)
    digest = _digest(value)
    if base:
        relative = candidate(relative, digest)
        if path_key(root / relative) != key:
            return None
    receipt = Receipt(relative, _stamp(stamp), digest, frames, actual)
    return Product(receipt, fmt, {_digest(k): _stamp(v) for k, v in inputs}, base)


def _initialize(db):
    # SQLite 取得写锁时可能已预留首页。锁前辨认空文件，锁内复核并发初始化。
    empty = not db.execute("PRAGMA page_count").fetchone()[0]
    db.execute("BEGIN IMMEDIATE")
    if empty and not db.execute("PRAGMA application_id").fetchone()[0]:
        db.execute(f"PRAGMA application_id={_APPLICATION}")
        db.execute(
            "CREATE TABLE products(path BLOB UNIQUE, base BLOB, body BLOB, checksum BLOB)"
        )
        db.execute("CREATE INDEX alternates ON products(base) WHERE length(base)>0")


def _reserve(db, rows):
    """按写入顺序回收，命中不更新访问时间。SQLite 页数同时提供容量硬上限。"""
    page = db.execute("PRAGMA page_size").fetchone()[0]
    db.execute(f"PRAGMA max_page_count={_BUDGET // page}")
    used = db.execute("PRAGMA page_count").fetchone()[0]
    free = db.execute("PRAGMA freelist_count").fetchone()[0]
    incoming = sum(len(row[2]) + 256 for row in rows)
    if (used - free) * page + incoming > _BUDGET * 0.95:
        db.execute(
            "DELETE FROM products WHERE rowid IN "
            "(SELECT rowid FROM products ORDER BY rowid LIMIT ?)",
            (max(8192, len(rows) * 2),),
        )


class ExportCache:
    def __init__(self, root, enabled):
        self.root = root
        self.enabled = enabled and _available.get() is not False

    def _disable(self, exc):
        self.enabled = False
        if _available.get() is not None:
            _available.set(False)
        # SQLITE_FULL 也可能只是缓存达到自身页数上限，不能误报导出卷已满。
        if stop_reason(exc) == "storage_full" and _output_full(self.root):
            raise exc

    @contextmanager
    def _database(self, write):
        folder = paths.cache_dir(create=write) / "exports"
        output = self.root.resolve()
        resolved = folder.resolve()
        if output.is_relative_to(resolved) or resolved.is_relative_to(output):
            raise ValueError
        path = directory(folder, create=write) / "products.sqlite3"
        for suffix in ("", "-journal", "-wal", "-shm"):
            file = path.with_name(path.name + suffix)
            if (
                file.is_symlink()
                or file.is_junction()
                or (file.exists() and (not file.is_file() or file.stat().st_nlink != 1))
            ):
                raise ValueError
        if not write and not path.is_file():
            yield None
            return
        mode = "rwc" if write else "ro"
        uri = f"{path.as_uri()}?mode={mode}"
        with closing(connect(uri, uri=True, timeout=0.2)) as db, db:
            db.execute("PRAGMA trusted_schema=OFF")
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, _MAX_ENTRY + 4096)
            if write:
                _initialize(db)
            elif not db.execute("PRAGMA page_count").fetchone()[0]:
                yield None
                return
            if db.execute("PRAGMA application_id").fetchone()[0] != _APPLICATION:
                raise ValueError
            yield db

    def load(self, planned, *, alternates=False):
        """只取本目标的路径和允许的避让候选，读取后立即释放数据库。"""
        records = {}
        if not self.enabled:
            return records
        try:
            with self._database(False) as db:
                if db is None:
                    return records
                for group in batched(planned, 256):
                    keys = {
                        path_key(self.root / relative): relative for relative in group
                    }
                    marks = ",".join("?" for _ in keys)
                    query = f"SELECT path,base,body,checksum FROM products WHERE path IN ({marks})"
                    params = list(keys)
                    if alternates:
                        # 编辑版与避让副本可能同时存在。优先核实上次实际成功的那一份。
                        query += f" OR (length(base)>0 AND base IN ({marks})) ORDER BY rowid DESC"
                        params *= 2
                    for key, base, body, checksum in db.execute(query, params):
                        relative = keys.get(base or key)
                        if relative is not None and (
                            item := _unpack(
                                self.root, relative, key, base, body, checksum
                            )
                        ):
                            records.setdefault(relative, []).append(item)
        except _CACHE_ERRORS as exc:
            self._disable(exc)
            return {}
        return records

    def store(self, products):
        if not self.enabled or not products:
            return
        try:
            with self._database(True) as db:
                for group in batched(products.values(), 1024):
                    rows = []
                    for item in group:
                        row = item.pack(path_key(self.root / item.receipt.relative))
                        if len(row[2]) <= _MAX_ENTRY:
                            rows.append(row)
                    _reserve(db, rows)
                    db.executemany(
                        "INSERT OR REPLACE INTO products VALUES(?,?,?,?)", rows
                    )
        except _CACHE_ERRORS as exc:
            self._disable(exc)


def _output_full(root: Path) -> bool:
    try:
        return disk_usage(root).free == 0
    except OSError:
        return False
