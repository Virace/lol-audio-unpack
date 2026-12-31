"""一次请求读取一份有效偏好。保存时在同一把锁内重读、核对并只合并触及的项。"""

from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from ..formats import DEFAULT_SAMPLE_FORMAT, SAMPLE_FORMATS
from ..messages import error
from . import page_settings, paths, preference_store
from .library import encode, fingerprint

PUBLIC = (
    "game",
    "locale",
    "output",
    "format",
    "sample_format",
    "web.open_browser",
    "update.channel",
    "update.auto_check",
)
_SECTIONS = ("storage", "profile", "updates", "diagnostics")
_GAME = ("client", "locale", "previous_clients")
_STORAGE = (*_GAME, "root")


def _valid_path(value):
    if not isinstance(value, str) or not value.strip():
        return False
    paths.local_path(value)
    return True


def _valid(key, value):
    if key in {"game", "output", "root"}:
        return key == "root" and value == "" or _valid_path(value)
    if key == "previous_clients":
        return isinstance(value, dict) and all(
            _valid_path(p) and (code is None or isinstance(code, str))
            for p, code in value.items()
        )
    if key == "locale":
        return isinstance(value, str) and bool(value.strip())
    if key == "format":
        return value in ("original", "wav", "both")
    if key == "sample_format":
        return value in SAMPLE_FORMATS
    if key.startswith("web."):
        return page_settings.valid(key[4:], value)
    if key == "log.level":
        return value in ("error", "warning", "info", "debug")
    if key == "update.channel":
        return value in ("stable", "preview")
    if key == "update.auto_check":
        return type(value) is bool
    if key == "update.route":
        return (
            isinstance(value, dict)
            and isinstance(value.get("selected"), str)
            and "prefix" in value
            and (value["prefix"] is None or isinstance(value["prefix"], str))
        )
    if key == "_revisions":
        return isinstance(value, dict) and all(
            isinstance(item, str) for item in value.values()
        )
    return False


def _validate(data):
    for key, value in data.items():
        if not _valid(key, value):
            raise error("settings_value_invalid", key=key)


def _changed():
    from .diagnostics import Conflict

    raise error("setup_changed", Conflict)


def with_game(storage, game, locale):
    """只替换默认游戏。旧目录仍是已确认的安装，同一路径的语言只保留一份。"""
    result = dict(storage)
    previous = dict(result.get("previous_clients", {}))
    if old := result.pop("client", None):
        previous[old] = result.get("locale")
    result.pop("locale", None)
    if game:
        previous = {p: code for p, code in previous.items() if Path(p) != Path(game)}
        result["client"] = str(game)
        if locale is not None:
            result["locale"] = locale
    result["previous_clients"] = previous
    return result


class Preferences:
    """只读快照。只有 edit 持有写锁期间可调用 save。"""

    def __init__(self, folder, sections, *, keys=None, sample_for_export=False):
        self.folder = folder
        data, self.moving, self.legacy = preference_store.read(
            folder, sections, keys=keys, sample_for_export=sample_for_export
        )
        if data.get("format") == "wem":
            data["format"] = "original"
        if data.get("locale") is None:
            data.pop("locale", None)
        _validate(data)
        self._saved = data
        self._writable = False

    @property
    def values(self):
        """终端和服务端的默认值。未选渠道由更新服务从实际安装身份补全。"""
        root = self._saved.get("root") or paths.default_root()
        defaults = {
            "game": None,
            "locale": None,
            "output": str(Path(root) / "exports"),
            "format": "original",
            "sample_format": DEFAULT_SAMPLE_FORMAT,
            "web.open_browser": False,
            "update.auto_check": True,
            "update.channel": None,
            "update.route": {"selected": "github", "prefix": None},
            "log.level": "warning",
        }
        return {key: self._saved.get(key, value) for key, value in defaults.items()}

    def origin(self, key):
        if key not in self._saved:
            return "default"
        return "legacy" if self.legacy else "saved"

    def revision(self, key):
        """同项撤销、改回旧值也改变修订。旧数据首次合并不影响无关项。"""
        revisions = self._saved.get("_revisions", {})
        if key in revisions:
            return revisions[key]
        return fingerprint(encode([key, key in self._saved, self._saved.get(key)]))

    def locale_for(self, root):
        """仅按已校正的同一游戏根目录读取配音，不探测其他安装。"""
        root = Path(root)
        if (game := self._saved.get("game")) and Path(game) == root:
            return self._saved.get("locale")
        history = self._saved.get("previous_clients", {})
        return next((code for p, code in history.items() if Path(p) == root), None)

    def storage(self):
        values = {
            key: self._saved[key]
            for key in ("root", "locale", "previous_clients", "output")
            if key in self._saved
        }
        if "game" in self._saved:
            values["client"] = self._saved["game"]
        if self.moving:
            values["moving"] = self.moving
        return values

    def profile(self):
        """只交给页面其可读写的偏好。页面沿用 wem 表示原件。"""
        settings = {
            "theme": "hextech",
            "color_mode": "light",
            "skin_preview": True,
            "skin_preview_art": "loading",
            "display_names": "ui",
            "export_names": "ui",
            "open_browser": False,
            "format": "wem",
            "sample_format": DEFAULT_SAMPLE_FORMAT,
        }
        for name in page_settings.NAMES:
            key = page_settings.key(name)
            if key in self._saved:
                settings[name] = self._saved[key]
        if settings["format"] == "original":
            settings["format"] = "wem"
        return settings

    def save(self, changes, *, remove=()):
        if not self._writable:
            raise RuntimeError("保存设置必须先取得写锁")
        if self.moving:
            raise error("library_migration_incomplete")
        saved = {**self._saved, **changes}
        for key in remove:
            saved.pop(key, None)
        revisions = dict(saved.get("_revisions", {}))
        for key in set(changes).union(remove):
            if (key in self._saved, self._saved.get(key)) != (
                key in saved,
                saved.get(key),
            ):
                revisions[key] = uuid4().hex
        if revisions:
            saved["_revisions"] = revisions
        _validate(saved)
        preference_store.write(self.folder / preference_store.SETTINGS, saved)
        self._saved = saved
        self.legacy = False

    def save_storage(self, current, previous=None):
        """按客户端与存储位置两组核对，页面换库不能把另一窗口已保存的游戏覆盖。"""
        latest = self.storage()
        if previous is None:
            previous = latest
        keys = set()
        for group in (_GAME, ("root",)):
            if any(current.get(k) != previous.get(k) for k in group):
                if any(latest.get(k) != previous.get(k) for k in group):
                    _changed()
                keys.update(group)
        merged = {**latest, **{k: current.get(k) for k in keys}}
        changes = {
            "game" if k == "client" else k: merged[k]
            for k in _STORAGE
            if merged.get(k) is not None
        }
        self.save(
            changes,
            remove={"game" if k == "client" else k for k in _STORAGE} - changes.keys(),
        )


def read(*sections):
    """按需只读旧文件，已有统一配置时使用同一快照。"""
    return Preferences(paths.config_dir(), sections or _SECTIONS)


def read_keys(keys, *, sample_for_export=False):
    """只读本次命令需要的键。旧版未提供渠道选择，仅读渠道时不用打开检查记录。"""
    keys = frozenset(keys)
    sections = set()
    if keys & {"format", "sample_format", "web.open_browser"}:
        sections.add("profile")
    if "update.auto_check" in keys:
        sections.add("updates")
    return Preferences(
        paths.config_dir(), sections, keys=keys, sample_for_export=sample_for_export
    )


@contextmanager
def edit():
    folder = paths.config_dir()
    with preference_store.lock(folder):
        prefs = Preferences(folder, _SECTIONS)
        if prefs.moving:
            raise error("library_migration_incomplete")
        prefs._writable = True
        try:
            yield prefs
        finally:
            prefs._writable = False


@contextmanager
def migration(config):
    """独占盘点至切换，保留原断点。只有新位置生效后才清除恢复标记。"""
    folder = paths.config_dir()
    with preference_store.lock(folder, mode="exclusive"):
        prefs = Preferences(folder, _SECTIONS)
        if prefs.storage() != config:
            _changed()
        checkpoint = folder / preference_store.STORAGE

        def begin(job):
            record = {**config, "moving": job}
            paths._check_move(record, folder)
            preference_store.write(checkpoint, record)
            prefs.moving = job

        yield begin
        target = prefs.moving["next"]
        # 恢复旧版尚未完成的迁移时，先只提交旧断点中的目录。下一次明确保存
        # 才能导入全部偏好，不能用恢复期间未读取的默认值覆盖它们。
        if not (config.get("moving") and prefs.legacy):
            prefs.moving = None
            prefs._writable = True
            prefs.save_storage(target)
        preference_store.write(
            checkpoint, {k: target[k] for k in _STORAGE if k in target}
        )
