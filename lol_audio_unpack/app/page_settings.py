"""工作台保存的单项偏好。读旧数据和接收新设置时使用同一套值域。"""

import math

from ..formats import EXPORT_FORMATS, SAMPLE_FORMATS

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
NAMES = _FLAGS | _OPTIONS.keys() | {"device", "left", "right", "volume", "speed"}


def valid(name, value):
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


def key(name):
    return name if name in {"format", "sample_format"} else f"web.{name}"


def changes(values):
    """工作台协议用 wem 表示原件，保存时和命令行统一为 original。"""
    return {
        key(name): "original" if name == "format" and value == "wem" else value
        for name, value in values.items()
    }
