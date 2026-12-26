"""可丢弃的 WEM 定位证据。只有已提交的位置才能把有序区间与完整原件关联。"""

from contextlib import suppress
from hashlib import sha256
from struct import Struct

from .cdn_cache import _CACHE_ERRORS, CacheDatabase

_SEGMENT = Struct(">BQIII")
_LIMIT = 64 << 20


def locator(algorithm, parts, length):
    """依输出顺序编码每一段，重复引用也必须占一段。拒绝空洞、重叠和越界。"""
    value = bytearray()
    cursor = 0
    for part in parts:
        chunk = part.chunk
        if (
            part.output != cursor
            or not 0 <= part.offset < part.offset + part.length <= chunk.size
        ):
            raise ValueError
        value.extend(
            _SEGMENT.pack(algorithm, chunk.id, chunk.size, part.offset, part.length)
        )
        cursor += part.length
    if cursor != length or not value:
        raise ValueError
    return bytes(value)


def read_object(objects, digest, size):
    """候选只用于加速。当前归档已有登记时由 Originals 独立处理损坏和缺件。"""
    try:
        if objects.path(digest).stat().st_size == size:
            return objects.read({"sha256": digest, "bytes": size})
    except OSError, ValueError:
        pass
    return None


def _seal(key, size, digest):
    return sha256(b"LAU/WEM/1\0" + size.to_bytes(8) + key + digest).digest()


def _lookup(db, key, size):
    row = db.execute(
        "SELECT digest,seal FROM media WHERE locator=? AND size=? AND "
        "length(digest) IN (0,32) AND length(seal)=32",
        (key, size),
    ).fetchone()
    if row and isinstance(row[0], bytes) and row[1] == _seal(key, size, row[0]):
        return row[0]
    return None


def _reserve(db, limit, incoming):
    """按实际已用页预留新行和唯一索引的空间。只淘汰最早登记的一批证据。"""
    page = db.execute("PRAGMA page_size").fetchone()[0]
    db.execute(f"PRAGMA max_page_count={limit // page}")
    used = (
        db.execute("PRAGMA page_count").fetchone()[0]
        - db.execute("PRAGMA freelist_count").fetchone()[0]
    )
    if used * page + incoming > limit:
        db.execute(
            "DELETE FROM media WHERE rowid IN (SELECT rowid FROM media ORDER BY rowid "
            "LIMIT (SELECT 1+count(*)/16 FROM media))"
        )


class MediaIndex(CacheDatabase):
    application_id = 0x4C415549  # LAUI
    version = 1
    schema = (
        (
            "CREATE TABLE media(locator BLOB NOT NULL UNIQUE,size INTEGER NOT NULL,"
            "digest BLOB NOT NULL,seal BLOB NOT NULL)"
        ),
    )

    def __init__(self, cache):
        super().__init__(cache, "index.sqlite3", _LIMIT)

    def lookup(self, requests):
        """仅返回通过绑定校验的候选。使用者仍需从当前库读取并核对完整原件。"""
        result = {}
        if requests:
            with suppress(*_CACHE_ERRORS), self.lock, self._database(False) as db:
                db.execute("BEGIN")
                for key, size in requests:
                    if digest := _lookup(db, key, size):
                        result[key] = digest.hex()
        return result

    def publish(self, records):
        """同一位置出现两个摘要时保留冲突标记，并发写入者不能任选其一。"""
        if not records:
            return
        with suppress(*_CACHE_ERRORS), self.lock, self._database(True) as db:
            pending = {}
            for key, size, value in records:
                digest = bytes.fromhex(value)
                old = pending[key][1] if key in pending else _lookup(db, key, size)
                if old in (b"", digest):
                    continue
                pending[key] = (size, digest if old is None else b"")
            if pending:
                _reserve(db, self.limit, sum(2 * len(k) + 128 for k in pending))
                db.executemany(
                    "INSERT OR REPLACE INTO media VALUES (?,?,?,?)",
                    ((k, n, d, _seal(k, n, d)) for k, (n, d) in pending.items()),
                )
