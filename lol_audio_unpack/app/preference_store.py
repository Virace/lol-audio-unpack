"""读取旧版偏好，串行提交 settings.json。收藏、历史和更新校验记录仍归各自的数据库。"""

import errno
import json
import os
import sqlite3
import stat
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import sleep

from ..messages import error
from . import page_settings, paths
from .library import encode
from .portable import connect

SETTINGS = "settings.json"
STORAGE = "v4-output.json"


def _regular(file):
    # exists() 和 is_file() 也会在权限受限时返回 False，不能据此把偏好重置成空值。
    try:
        mode = file.lstat().st_mode
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(mode):
        raise error("settings_file_invalid", file=file.name)
    return True


def _file_access(operation, *args):
    # Windows 下独立进程打开和替换同一文件可短时互斥。replace 报 WinError 5/32，
    # open 可能只报 EACCES。只重试当前操作，持续占用或其他错误仍按原原因报告。
    for delay in (0.005, 0.01, 0.02):
        try:
            return operation(*args)
        except PermissionError as exc:
            if getattr(exc, "winerror", None) not in (5, 32) and not (
                os.name == "nt" and exc.errno == errno.EACCES
            ):
                raise
            sleep(delay)
    return operation(*args)


def _decode(file, raw):
    try:
        return json.loads(raw)
    except (ValueError, TypeError, RecursionError) as exc:
        raise error("settings_file_invalid", file=file.name) from exc


def _object(file):
    if not _regular(file):
        return None
    data = _decode(file, _file_access(file.read_bytes))
    if not isinstance(data, dict):
        raise error("settings_file_invalid", file=file.name)
    return data


def write(file, settings):
    """临时文件与目标同目录。写入、刷新或替换失败时，旧文件仍留在原处。"""
    _regular(file)
    with NamedTemporaryFile(dir=file.parent, delete_on_close=False) as temp:
        temp.write(encode(settings))
        temp.flush()
        os.fsync(temp.fileno())
        temp.close()
        _file_access(Path(temp.name).replace, file)


@contextmanager
def lock(folder, *, mode="write"):
    """空文件只承载 SQLite 的跨进程锁，不保存数据。关闭连接即可释放，包括异常退出。

    多个任务持有读锁，偏好写入取保留锁，两者可并行。迁移需要独占，先阻止新任务，
    再盘点原件。此锁在更新记录数据库之前取得，不在更新记录事务内等待偏好。
    """
    file = folder / "settings.lock"
    exists = _regular(file)
    if mode == "read" and not exists:
        try:
            paths.ensure_config(folder)
        except PermissionError:
            # 只读配置目录无法发起迁移，仍允许从已选的库读取或另存。
            yield
            return
    elif mode != "read":
        paths.ensure_config(folder)
    try:
        if mode == "read" and exists:
            db = connect(file.as_uri() + "?mode=ro", uri=True, timeout=1)
        else:
            db = connect(file, timeout=0 if mode == "exclusive" else 5)
    except sqlite3.Error as exc:
        raise error("settings_lock_unavailable") from exc
    with closing(db):
        try:
            if mode == "read":
                db.execute("BEGIN")
                db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchall()
            elif mode == "exclusive":
                db.execute("BEGIN EXCLUSIVE")
            else:
                db.execute("BEGIN IMMEDIATE")
        except sqlite3.Error as exc:
            raise error("settings_lock_unavailable") from exc
        yield


def _rows(file, table, query, parameters=()):
    if not _regular(file):
        return {}
    try:
        with closing(connect(file.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
            if not db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
            ).fetchone():
                return {}
            return dict(db.execute(query, parameters))
    except sqlite3.Error as exc:
        raise error("settings_file_invalid", file=file.name) from exc


def _profile(folder, keys, sample_for_export):
    file = folder / "profile.sqlite3"
    query = "SELECT name, value FROM settings"
    names = ()
    if keys is not None:
        selected = keys | {"sample_format"} if sample_for_export else keys
        names = tuple(
            k for k in page_settings.NAMES if page_settings.key(k) in selected
        )
        query += f" WHERE name IN ({','.join('?' for _ in names)})"
    rows = _rows(file, "settings", query, names)
    settings = {}
    for name, raw in rows.items():
        if sample_for_export and name == "sample_format":
            continue
        value = _decode(file, raw)
        if name in page_settings.NAMES:
            settings[name] = value
    # 一次查询固定旧版偏好。只有本次导出确实包含 WAV 时才解读采样设置。
    if (
        sample_for_export
        and settings.get("format") in ("wav", "both")
        and "sample_format" in rows
    ):
        settings["sample_format"] = _decode(file, rows["sample_format"])
    if not all(page_settings.valid(k, v) for k, v in settings.items()):
        raise error("settings_file_invalid", file=file.name)
    return page_settings.changes(settings)


def _updates(folder):
    file = folder / "v4-updates.sqlite3"
    rows = _rows(file, "updates", "SELECT id, data FROM updates WHERE id=1")
    if not rows:
        return {}
    state = _decode(file, rows[1])
    if not isinstance(state, dict):
        raise error("settings_file_invalid", file=file.name)
    # 只导入旧版实际可保存的两项，安装身份里的渠道不是用户的选择。
    return {f"update.{k}": state[k] for k in ("auto_check", "route") if k in state}


def _requested(key, sections):
    if key == "_revisions":
        return True
    if key.startswith("update."):
        return "updates" in sections
    if key.startswith("log."):
        return "diagnostics" in sections
    if key.startswith("web.") or key in ("format", "sample_format"):
        return "profile" in sections
    return not sections or "storage" in sections


def read(folder, sections, *, keys=None, sample_for_export=False):
    """有统一配置后只关心旧文件中的迁移断点，撤销的值不能从旧数据重新出现。"""
    saved = _object(folder / SETTINGS)
    old = _object(folder / STORAGE) or {}
    moving = old.get("moving")
    if moving:
        paths._check_move(old, folder)
    if saved is None:
        data = {k: old[k] for k in ("root", "locale", "previous_clients") if k in old}
        if old.get("client"):
            data["game"] = old["client"]
        # 必须先恢复旧版的迁移。不能因无关的偏好库被占用而阻断原件恢复。
        if not moving:
            if "profile" in sections:
                data.update(_profile(folder, keys, sample_for_export))
            if "updates" in sections:
                data.update(_updates(folder))
            if "diagnostics" in sections:
                log = _object(folder / "diagnostics.json")
                if log and "level" in log:
                    data["log.level"] = log["level"]
    else:
        data = saved
    if keys is None:
        # 明确保存时读取全部项目，避免用局部快照覆盖未核实的偏好。
        data = {k: v for k, v in data.items() if _requested(k, sections)}
    else:
        if "output" in keys and "output" not in data:
            keys = keys | {"root"}
        if sample_for_export and data.get("format") in ("wav", "both"):
            keys = keys | {"sample_format"}
        data = {k: v for k, v in data.items() if k in keys}
    return data, moving, saved is None
