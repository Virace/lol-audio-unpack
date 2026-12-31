"""按渠道保存更新检查、跨进程租约和已验签的下限。偏好由 settings.json 决定。"""

import json
import sqlite3
from contextlib import closing, contextmanager
from time import time
from uuid import uuid4

from ..app import paths, portable, preferences
from ..app.library import encode, fingerprint
from ..messages import error, known_error_code

CHANNELS = ("stable", "preview")
LEASE = 60


def fresh(install, channel=None):
    return {
        "identity": install.identity,
        "channel": channel or install.channel,
        "revision": "initial",
        "auto_check": True,
        "route": {"selected": "github", "prefix": None},
        "reminder": {"skipped_version": None, "remind_after": None},
        "pending": None,
        "completed": None,
        "started": 0,
        "expires": 0,
        "success": 0,
        "code": None,
        "checked": {},
        "baselines": {},
    }


def clear(state):
    state.update(
        pending=None,
        completed=None,
        started=0,
        success=0,
        expires=0,
        code=None,
        checked={},
    )


def finish(state, code):
    state.update(
        completed=state["pending"], pending=None, code=code, revision=uuid4().hex
    )


def _initial(db, install, lane):
    """旧行还用于首次保存时导入偏好。只读它，不能把缓存的默认值变成已保存偏好。"""
    state = fresh(install, lane)
    if not db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='updates'"
    ).fetchone():
        return state
    row = db.execute("SELECT data FROM updates WHERE id=1").fetchone()
    if not row:
        return state
    previous = json.loads(row[0])
    if (
        not isinstance(previous, dict)
        or not isinstance(previous.get("identity"), list)
        or len(previous["identity"]) != 3
        or not isinstance(previous.get("baselines"), dict)
    ):
        raise ValueError
    # 旧安装只会检查安装渠道，切过安装版本的目录可能留有两个渠道的下限。
    old_lane = "preview" if "-" in previous["identity"][0] else "stable"
    if old_lane == lane:
        state.update(previous)
        # 旧进程只会更新旧表，不能等待一个在新表中永远不会完成的检查。
        if state["pending"]:
            finish(state, "lau_update_failed")
    state["baselines"] = {
        key: value for key, value in previous["baselines"].items() if key == lane
    }
    return state


def _sync(state, install, prefs):
    """设置只保留上次使用时的副本。A→B→A 未发起检查也须撤下旧的下载链接。"""
    values = prefs.values
    active = values["update.channel"] or install.channel
    route = values["update.route"]
    auto = values["update.auto_check"]
    selection = [prefs.revision("update.channel"), prefs.revision("update.route")]
    if (
        state["identity"] != install.identity
        or state["route"] != route
        or state.get("active", install.channel) != active
        or state.get("selection", selection) != selection
    ):
        clear(state)
    state.update(
        identity=install.identity,
        active=active,
        selection=selection,
        auto_revision=prefs.revision("update.auto_check"),
        route=route,
        auto_check=auto,
    )
    if state["pending"] and not 0 <= time() - state["started"] < LEASE:
        finish(state, "lau_update_failed")


def revision(state, stale):
    """更新状态与三个可单独提交的偏好共用不透明修订号，页面只需原样传回。"""
    channel, route = state.get("selection", (None, None))
    parts = (
        (state["revision"], state["identity"], stale),
        (channel, state["channel"]),
        (route, state["route"]),
        (state.get("auto_revision"), state["auto_check"]),
    )
    return ".".join(fingerprint(encode(part))[:32] for part in parts)


def concurrent_preferences(current, data):
    """只放行改动不同设置的窗口。旧链接、旧检查或同一项过期仍需刷新。"""
    previous = data["revision"].split(".")
    latest = current.split(".")
    if len(previous) != 4 or len(latest) != 4:
        return False
    fields = ("channel", "route", "auto_check")
    changed = {key for i, key in enumerate(fields, 1) if previous[i] != latest[i]}
    return bool(changed) and changed.isdisjoint(data)


@contextmanager
def _connection(timeout):
    try:
        folder = paths.config_dir()
        paths.ensure_config(folder)
        path = folder / "v4-updates.sqlite3"
        if path.is_symlink() or path.is_junction():
            raise OSError
        with closing(portable.connect(path, timeout=timeout)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "CREATE TABLE IF NOT EXISTS checks(channel TEXT PRIMARY KEY, data TEXT NOT NULL)"
            )
            yield db
    except (
        OSError,
        sqlite3.Error,
        KeyError,
        TypeError,
        ValueError,
        RecursionError,
        OverflowError,
    ) as exc:
        if known_error_code(exc) in {
            "invalid_workbench_request",
            "lau_update_changed",
            "lau_update_notes_failed",
        }:
            raise
        raise error("lau_update_save_failed") from exc


def _read(db, install, lane):
    if lane not in CHANNELS:
        raise ValueError
    row = db.execute("SELECT data FROM checks WHERE channel=?", (lane,)).fetchone()
    state = json.loads(row[0]) if row else _initial(db, install, lane)
    if state["channel"] != lane or not fresh(install, lane).keys() <= state.keys():
        raise ValueError
    return state, row


@contextmanager
def transaction(install, *, timeout=1, owner=None, channel=None):
    """仅在本机状态读写时持锁。每个渠道有各自的租约、结果和提醒。"""
    lane = channel
    try:
        with _connection(timeout) as db:
            # 只读快照不取偏好写锁，等待旧事务时不能预读旧设置。
            prefs = preferences.read("updates")
            lane = channel or prefs.values["update.channel"] or install.channel
            state, row = _read(db, install, lane)
            # 迟到的检查不能恢复旧安装身份，重新开启被取消的检查，或写入别的渠道。
            if owner is not None and (
                state["pending"] != owner or state["identity"] != install.identity
            ):
                yield None
                return
            _sync(state, install, prefs)
            yield state
            data = json.dumps(state, ensure_ascii=False, separators=(",", ":"))
            if not row or data != row[0]:
                db.execute("INSERT OR REPLACE INTO checks VALUES (?, ?)", (lane, data))
    except (OSError, ValueError) as exc:
        # 选定渠道后读写失败，沿用这一份快照，不能改报其他窗口新选的渠道。
        exc.update_channel = lane
        raise


def save_preferences(install, edit):
    """先取偏好锁，再固定旧状态并核对目标渠道。仅 settings.json 需要提交。

    当前返回值与后续读缓存均按同一偏好修订作废旧结果，不依赖第二次写入成功。
    """
    with preferences.edit() as prefs, _connection(1) as db:
        lane = prefs.values["update.channel"] or install.channel
        current, _ = _read(db, install, lane)
        _sync(current, install, prefs)
        changes = edit(current)
        target = changes.get("update.channel", lane)
        if target != lane:
            current, _ = _read(db, install, target)
            _sync(current, install, prefs)
        prefs.save(changes)
        _sync(current, install, prefs)
        return current
