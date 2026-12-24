"""跨端口共享工作台偏好、声音收藏和导出选择。再次取用时仍须复核来源。"""

import json
import math
import sqlite3
from contextlib import closing, contextmanager

from ..app import paths
from ..app.layout import media_kind
from ..app.library import encode, fingerprint
from ..formats import EXPORT_FORMATS, SAMPLE_FORMATS
from ..messages import error
from .browse import retain
from .positions import valid_number

_FLAGS = {
    "hardlink",
    "dense",
    "ignore_revision",
    "open_browser",
    "open_after_export",
    "collapsed",
    "adaptive_color",
    "group_type",
    "group_event",
    "separate",
    "hide_base",
    "skin_preview",
    "recent",
    "region",
    "muted",
    "save_visible",
    "save_preview",
}
_OPTIONS = {
    "ui_language": ("auto", "zh", "en"),
    "display_names": ("ui", "audio"),
    "export_names": ("ui", "audio"),
    "startup_source": ("game", "library", "last"),
    "last_source": ("game", "library"),
    "format": EXPORT_FORMATS,
    "sample_format": SAMPLE_FORMATS,
    "theme": ("clean", "hextech"),
    "color_mode": ("light", "dark", "auto"),
    "skin_preview_art": ("loading", "tile"),
    "mode": ("once", "continuous", "list", "loop", "random"),
}
_TRACK_TEXT = {
    "origin",
    "owner",
    "context",
    "type",
    "title",
    "lobby",
    "preferred",
    "version",
    "category",
    "object",
    "event",
    "group",
    "tag",
    "detail",
    "mode",
}


def _valid_setting(name, value):
    if name in _FLAGS:
        return isinstance(value, bool)
    if name in _OPTIONS:
        return value in _OPTIONS[name]
    if name == "device":
        return isinstance(value, str)
    if name in ("left", "right") and value is None:
        return True
    if type(value) not in (int, float):
        return False
    if name == "volume":
        return 0 <= value <= 1
    if name == "speed":
        return value in (0.5, 0.75, 1, 1.5)
    return name in ("left", "right") and value > 0 and math.isfinite(value)


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _valid_scope(scope):
    keys = {
        "client",
        "source_ref",
        "source_stamp",
        "locale",
        "champion",
        "map",
        "skin_ids",
        "lobby",
        "category",
        "library",
    }
    if not isinstance(scope, dict) or scope.keys() - keys:
        return False
    if not _text(scope.get("locale")):
        return False
    if {"source_ref", "source_stamp"} & scope.keys():
        if {"client", "library"} & scope.keys() or not all(
            _text(scope.get(k)) for k in ("source_ref", "source_stamp")
        ):
            return False
    elif not (_text(scope.get("client")) or _text(scope.get("library"))):
        return False
    if "category" in scope and not _text(scope["category"]):
        return False
    if "map" in scope:
        return valid_number(scope["map"]) and not (
            scope.keys() & {"champion", "skin_ids", "lobby"}
        )
    skins = scope.get("skin_ids", [])
    return (
        _text(scope.get("champion"))
        and isinstance(scope.get("lobby", False), bool)
        and isinstance(skins, list)
        and all(type(s) is int and 0 <= s < 1000 for s in skins)
    )


def _valid_names(track):
    # 名称只用于展示，不能进入收藏的取用范围或文件路径。
    if "name_locales" in track:
        locales = track["name_locales"]
        if not (
            isinstance(locales, dict)
            and "source" in locales
            and locales.keys() <= {"source", "zh", "en"}
            and all(
                _text(value) or (key == "source" and value is None)
                for key, value in locales.items()
            )
        ):
            return False
    names = track.get("localized", {})
    return (
        isinstance(names, dict)
        and names.keys() <= {"zh", "en"}
        and all(
            isinstance(row, dict)
            and row.keys() <= {"name", "owner", "event"}
            and _text(row.get("name"))
            and all(isinstance(value, str) for value in row.values())
            for row in names.values()
        )
    )


def _valid_track(track):
    if not isinstance(track, dict):
        return False
    keys = {"key", "scope", "stamp", "source", "id", "asset_id", "bytes"}
    return (
        not track.keys() - keys - _TRACK_TEXT - {"localized", "name_locales"}
        and _valid_names(track)
        and all(_text(track.get(k)) for k in ("key", "stamp", "source"))
        and _valid_scope(track.get("scope"))
        and valid_number(track.get("id"))
        and ("asset_id" not in track or valid_number(track["asset_id"]))
        and (
            "bytes" not in track or type(track["bytes"]) is int and track["bytes"] >= 0
        )
        and all(isinstance(track[k], str) for k in _TRACK_TEXT & track.keys())
    )


def _profile_file():
    file = paths.config_dir() / "profile.sqlite3"
    if file.is_symlink():
        raise error("profile_link")
    return file


def _appearance(settings):
    # 旧版将海克斯记作 dark。旧 auto 跟随系统，但始终留在清爽主题内。
    theme = settings.get("theme", "hextech")
    mode = settings.get("color_mode", "auto" if theme == "auto" else "light")
    return {
        "theme": "hextech" if theme in ("dark", "hextech") else "clean",
        "color_mode": mode if mode in _OPTIONS["color_mode"] else "light",
    }


def startup_settings(*names):
    """只读启动所需的偏好，不建库、不加载收藏。配置错误留给正常初始化流程报告。"""
    try:
        file = _profile_file()
        if file.is_file():
            with closing(
                sqlite3.connect(file.as_uri() + "?mode=ro", uri=True, timeout=0.1)
            ) as db:
                rows = db.execute(
                    f"SELECT name, value FROM settings WHERE name IN ({','.join('?' for _ in names)})",
                    names,
                )
                return {k: json.loads(v) for k, v in rows}
    except OSError, sqlite3.Error, ValueError:
        pass
    return {}


def startup_preferences() -> tuple[str, str]:
    """首屏使用同一份偏好快照。只把校验过的枚举放入静态页面。"""
    settings = startup_settings("theme", "color_mode", "ui_language")
    options = _appearance(settings)
    theme = "hextech" if options["theme"] == "hextech" else options["color_mode"]
    language = settings.get("ui_language")
    return theme, language if _valid_setting("ui_language", language) else "auto"


@contextmanager
def database():
    file = _profile_file()
    paths.ensure_config(file.parent)
    with closing(sqlite3.connect(file, timeout=15, autocommit=True)) as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT NOT NULL)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS favorites (seq INTEGER PRIMARY KEY, "
            "key TEXT UNIQUE NOT NULL, track TEXT NOT NULL)"
        )
        # 清空历史后不复用旧编号，避免另一页仍打开的确认框重跑了新任务。
        db.execute(
            "CREATE TABLE IF NOT EXISTS exports (seq INTEGER PRIMARY KEY AUTOINCREMENT, "
            "summary BLOB NOT NULL, selection BLOB NOT NULL)"
        )
        # 每个请求独立连接。写入只涉及本次改动的键，读取共享一个快照。
        db.execute("BEGIN")
        yield db
        db.execute("COMMIT")


def read():
    with database() as db:
        settings = {
            k: json.loads(v) for k, v in db.execute("SELECT name, value FROM settings")
        }
        favorites = [
            json.loads(track)
            for (track,) in db.execute("SELECT track FROM favorites ORDER BY seq DESC")
        ]
    settings.update(_appearance(settings))
    settings.setdefault("skin_preview", True)
    settings.setdefault("skin_preview_art", "loading")
    settings.setdefault("display_names", "ui")
    settings.setdefault("export_names", "ui")
    # 旧收藏可能把英雄的 MUS 容器记成音效。按原始来源修正展示，不改收藏身份和记录。
    for track in favorites:
        if (
            track.get("type") == "SFX"
            and media_kind({"path": track["source"]}) == "MUS"
        ):
            track["type"] = "MUS"
            if track.get("title") == "音效":
                track["title"] = "音乐"
    return {"settings": settings, "favorites": favorites}


def _keep(track):
    # 只记录相对版本名。迁移媒体库或移除客户端不改变收藏身份。
    _, _, version = retain(track)
    scope = dict(track["scope"], library=version)
    if "source_ref" in scope:
        # 页面位置键也含完整请求范围。入库后只保留离线身份，跨服务重启仍可使用。
        del scope["source_ref"], scope["source_stamp"]
        key = fingerprint(encode([scope, track["id"], track["source"]]))
        return dict(track, scope=scope, key=key, stamp=version)
    return dict(track, scope=scope)


def archive(key):
    """补存旧收藏。读原件时不占用配置事务，不恢复期间已删除或变更的记录。"""
    with database() as db:
        row = db.execute("SELECT track FROM favorites WHERE key=?", (key,)).fetchone()
    if not row:
        return None
    track = json.loads(row[0])
    if "library" in track["scope"]:
        return track
    saved = _keep(track)
    with database() as db:
        changed = db.execute(
            "UPDATE favorites SET track=? WHERE key=? AND track=?",
            (json.dumps(saved, ensure_ascii=False), key, row[0]),
        ).rowcount
    return saved if changed else None


def update(data):
    if not isinstance(data, dict):
        raise error("profile_request_invalid", TypeError)
    if data.keys() == {"settings"}:
        changes = data["settings"]
        if not isinstance(changes, dict) or not all(
            _valid_setting(k, v) for k, v in changes.items()
        ):
            raise error("preferences_invalid")
        with database() as db:
            db.executemany(
                "INSERT OR REPLACE INTO settings(name, value) VALUES (?, ?)",
                [(k, json.dumps(v)) for k, v in changes.items()],
            )
    elif data.keys() == {"favorite", "active"}:
        track = data["favorite"]
        if not _valid_track(track) or not isinstance(data["active"], bool):
            raise error("favorite_invalid")
        if data["active"]:
            track = _keep(track)
        with database() as db:
            if data["active"]:
                db.execute(
                    "INSERT OR REPLACE INTO favorites(key, track) VALUES (?, ?)",
                    (track["key"], json.dumps(track, ensure_ascii=False)),
                )
            else:
                db.execute("DELETE FROM favorites WHERE key = ?", (track["key"],))
        return {"ok": True, "favorite": track if data["active"] else None}
    else:
        raise error("profile_update_conflict")
    return {"ok": True}
