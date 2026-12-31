"""跨端口共享工作台偏好、声音收藏和导出选择。再次取用时仍须复核来源。"""

import json
from contextlib import closing, contextmanager

from ..app import diagnostics, page_settings, paths, preferences
from ..app.library import encode, fingerprint
from ..app.portable import connect
from ..messages import error
from .browse import retain
from .positions import valid_number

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
    return {
        key: settings[key] if page_settings.valid(key, settings.get(key)) else default
        for key, default in (("theme", "hextech"), ("color_mode", "light"))
    }


def startup_settings(*names):
    """只读启动所需的偏好，不建库、不加载收藏。配置错误留给正常初始化流程报告。"""
    try:
        settings = preferences.read("profile").profile()
        return {name: settings[name] for name in names if name in settings}
    except OSError, ValueError:
        pass
    return {}


def startup_preferences() -> tuple[str, str]:
    """首屏使用同一份偏好快照。只把校验过的枚举放入静态页面。"""
    settings = startup_settings("theme", "color_mode", "ui_language")
    options = _appearance(settings)
    theme = "hextech" if options["theme"] == "hextech" else options["color_mode"]
    language = settings.get("ui_language")
    return theme, language if page_settings.valid("ui_language", language) else "auto"


@contextmanager
def database():
    file = _profile_file()
    paths.ensure_config(file.parent)
    with closing(connect(file, timeout=15, autocommit=True)) as db:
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


def _revisions(prefs, names):
    return {name: prefs.revision(page_settings.key(name)) for name in names}


def read():
    prefs = preferences.read("profile")
    file = _profile_file()
    favorites = []
    if file.is_file():
        # 读取未设置的工作台不创建数据库。旧版打开过设置但未收藏时表可能为空。
        with closing(connect(file.as_uri() + "?mode=ro", uri=True, timeout=15)) as db:
            if db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='favorites'"
            ).fetchone():
                favorites = [
                    json.loads(track)
                    for (track,) in db.execute(
                        "SELECT track FROM favorites ORDER BY seq DESC"
                    )
                ]
    settings = prefs.profile()
    # 未选择的格式交给各版页面决定。CLI、旧任务和无格式的直接请求仍按原件执行。
    if prefs.origin("format") == "default":
        settings.pop("format")
    return {
        "settings": settings,
        "settings_revision": _revisions(prefs, page_settings.NAMES),
        "favorites": favorites,
    }


def _update_settings(data):
    changes = data["settings"]
    if not isinstance(changes, dict) or not all(
        page_settings.valid(k, v) for k, v in changes.items()
    ):
        raise error("preferences_invalid")
    previous = data.get("settings_revision")
    if "settings_revision" in data and not isinstance(previous, dict):
        raise error("preferences_invalid")
    with preferences.edit() as prefs:
        # 旧页面只提交已改变的键。支持修订的页面同时核对这些键，不阻止无关项保存。
        if previous is not None and any(
            previous.get(k) != v for k, v in _revisions(prefs, changes).items()
        ):
            raise error("setup_changed", diagnostics.Conflict)
        if changes:
            prefs.save(page_settings.changes(changes))
        return {"ok": True, "settings_revision": _revisions(prefs, changes)}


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
    """保留工作台的查询入口，只返回收藏时已入库的位置。"""
    with database() as db:
        row = db.execute("SELECT track FROM favorites WHERE key=?", (key,)).fetchone()
    if not row:
        return None
    track = json.loads(row[0])
    return track if "library" in track["scope"] else None


def update(data):
    if not isinstance(data, dict):
        raise error("profile_request_invalid", TypeError)
    if "settings" in data and data.keys() <= {"settings", "settings_revision"}:
        return _update_settings(data)
    if data.keys() == {"favorite", "active"}:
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
    raise error("profile_update_conflict")
