"""终端公开的配置项。参数检查不打开来源，明确保存时再校验目录与配音。"""

import sys

from .app import paths, preferences
from .formats import SAMPLE_FORMATS
from .lookup.query import audio_locale
from .messages import error

_ENUMS = {
    "format": ("original", "wem", "wav", "both"),
    "sample_format": SAMPLE_FORMATS,
    "update.channel": ("stable", "preview"),
}
_BOOL = {"web.open_browser", "update.auto_check"}


def _parse(key, value):
    if not isinstance(value, str) or not value.strip():
        raise error("settings_value_invalid", key=key)
    if key in _BOOL:
        if value.casefold() not in ("true", "false"):
            raise error("settings_choices", key=key, available=["true", "false"])
        return value.casefold() == "true"
    if key in _ENUMS and value not in _ENUMS[key]:
        raise error("settings_choices", key=key, available=_ENUMS[key])
    if key == "format" and value == "wem":
        return "original"
    return value


def validate(action, key=None, value=None, *, locale=None, show_origin=False):
    """只检查配置命令的语法和值域，源目录不存在或配音不匹配由实际操作报告。"""
    if action not in ("get", "set", "unset") or (action != "get" and key is None):
        raise error("settings_action_invalid")
    if key is not None and key not in preferences.PUBLIC:
        raise error("settings_key_invalid", key=key, available=preferences.PUBLIC)
    if show_origin and action != "get":
        raise error("settings_origin_invalid")
    if locale is not None and (action, key) != ("set", "game"):
        raise error("settings_locale_invalid")
    if action == "set":
        return _parse(key, value)
    if value is not None:
        raise error("settings_action_invalid")
    return None


def _game(prefs, key, value, locale):
    storage = prefs.storage()
    if key == "locale":
        if not storage.get("client"):
            raise error("settings_game_required")
        value, locale = storage["client"], value
    root = paths.client_root(paths.local_path(paths.command_path(value)))
    game = root / "Game"
    if locale is None:
        locale = prefs.locale_for(root)
    locale = audio_locale(locale, paths.client_locales(game))
    prefs.save_storage(preferences.with_game(storage, root, locale))


def _apply(prefs, action, key, value, locale):
    if action == "unset":
        if key == "game":
            prefs.save_storage(preferences.with_game(prefs.storage(), None, None))
        else:
            prefs.save({}, remove=(key,))
    elif key in ("game", "locale"):
        _game(prefs, key, value, locale)
    else:
        if key == "output":
            path = paths.local_path(paths.command_path(value))
            paths.check_output_path(path)
            value = str(path)
        prefs.save({key: value})


def execute(action, key=None, value=None, *, locale=None, show_origin=False):
    """返回本次操作后公开键的生效值。未安装时不推断更新渠道。"""
    value = validate(action, key, value, locale=locale, show_origin=show_origin)
    keys = (key,) if key is not None else preferences.PUBLIC
    if action == "get":
        prefs = preferences.read_keys(keys)
    else:
        with preferences.edit() as prefs:
            _apply(prefs, action, key, value, locale)
    values = prefs.values
    config = {name: values[name] for name in keys}
    origins = {name: prefs.origin(name) for name in keys}
    if (
        "update.channel" in keys
        and not config["update.channel"]
        and getattr(sys, "frozen", False)
    ):
        from .updates.check import installed

        if install := installed():
            config["update.channel"] = install.channel
            origins["update.channel"] = "installed"
    result = {
        "status": "ok",
        "request": {"action": action, "key": key},
        "config": config,
    }
    if show_origin:
        result["origins"] = origins
    return result
