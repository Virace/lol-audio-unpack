"""统一配置只导入偏好。各用例使用独立可写目录，不读取个人设置或安装。"""

import json
import os
import sqlite3
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from lol_audio_unpack import cli_config
from lol_audio_unpack.__main__ import main
from lol_audio_unpack.app import diagnostics, migration, paths, preferences
from lol_audio_unpack.app.library import versions
from lol_audio_unpack.web import delivery, profile


class PreferenceTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.config = self.base / "config"
        self.enterContext(patch.dict(os.environ, LAU_CONFIG_DIR=str(self.config)))
        self.enterContext(
            patch.object(paths, "default_root", return_value=self.base / "output")
        )

    def test_read_is_passive_and_unset_does_not_reimport_legacy(self):
        values = cli_config.execute("get")["config"]
        self.assertEqual(values["output"], str(self.base / "output/exports"))
        self.assertNotIn("format", profile.read()["settings"])
        self.assertEqual(values["format"], "original")
        self.assertEqual(delivery.bind_formats({})["format"], "wem")
        self.assertFalse(self.config.exists())

        # pre.1 保存的三份配置与后来加入的更新状态。收藏和检查结果不能流入偏好。
        self.config.mkdir()
        root = self.base / "external"
        context = {
            "client": str(self.base / "game"),
            "locale": "zh_CN",
            "root": str(root),
        }
        (self.config / "v4-output.json").write_text(json.dumps(context))
        (self.config / "diagnostics.json").write_text('{"level":"info"}')
        with closing(sqlite3.connect(self.config / "profile.sqlite3")) as db, db:
            db.execute(
                "CREATE TABLE settings(name TEXT PRIMARY KEY, value TEXT NOT NULL)"
            )
            db.executemany(
                "INSERT INTO settings VALUES (?,?)",
                [("format", '"wav"'), ("theme", '"clean"'), ("open_browser", "true")],
            )
            db.execute("CREATE TABLE favorites(seq INTEGER PRIMARY KEY, track TEXT)")
            db.execute(
                "INSERT INTO favorites VALUES (1, ?)", ('{"key":"favorite-key"}',)
            )
        with closing(sqlite3.connect(self.config / "v4-updates.sqlite3")) as db, db:
            db.execute(
                "CREATE TABLE updates(id INTEGER PRIMARY KEY, data TEXT NOT NULL)"
            )
            state = {
                "route": {"selected": "github", "prefix": None},
                "auto_check": False,
                "checked": {"preview": "preview"},
            }
            db.execute("INSERT INTO updates VALUES (1, ?)", (json.dumps(state),))
        original = {p: p.read_bytes() for p in self.config.iterdir()}
        first = cli_config.execute("get", show_origin=True)
        self.assertEqual(first["origins"]["game"], "legacy")
        self.assertEqual(
            first["config"],
            {
                "game": context["client"],
                "locale": "zh_CN",
                "output": str(root / "exports"),
                "format": "wav",
                "sample_format": "pcm16",
                "web.open_browser": True,
                "update.channel": None,
                "update.auto_check": False,
            },
        )
        self.assertEqual(set(self.config.iterdir()), original.keys())

        cli_config.execute("unset", "format")
        cli_config.execute("unset", "web.open_browser")
        cli_config.execute("set", "update.channel", "stable")
        saved = (self.config / "settings.json").read_text(encoding="utf-8")
        self.assertNotIn("favorite-key", saved)
        self.assertNotIn("checked", saved)
        self.assertEqual(profile.read()["favorites"], [{"key": "favorite-key"}])
        self.assertEqual(
            profile.startup_settings("theme", "open_browser"),
            {"theme": "clean", "open_browser": False},
        )
        self.assertEqual(preferences.read().values["log.level"], "info")
        self.assertEqual(
            cli_config.execute("get", "format", show_origin=True)["origins"]["format"],
            "default",
        )
        self.assertNotIn("format", profile.read()["settings"])
        self.assertEqual(delivery.bind_formats({})["format"], "wem")
        self.assertEqual({p: p.read_bytes() for p in original}, original)

    def test_page_uses_saved_formats_only_and_does_not_change_cli_defaults(self):
        profile.update({"settings": {"theme": "clean", "sample_format": "pcm24"}})
        document = profile.read()
        self.assertNotIn("format", document["settings"])
        self.assertIn("format", document["settings_revision"])
        self.assertEqual(document["settings"]["sample_format"], "pcm24")
        self.assertEqual(preferences.read().values["format"], "original")
        self.assertEqual(delivery.bind_formats({})["format"], "wem")
        for fmt, expected in (("original", "wem"), ("wav", "wav"), ("both", "both")):
            cli_config.execute("set", "format", fmt)
            self.assertEqual(profile.read()["settings"]["format"], expected)
            self.assertEqual(delivery.bind_formats({})["format"], expected)
        profile.update({"settings": {"format": "wem"}})
        self.assertEqual(preferences.read().values["format"], "original")
        self.assertEqual(profile.read()["settings"]["format"], "wem")
        cli_config.execute("unset", "format")
        self.assertNotIn("format", profile.read()["settings"])
        self.assertEqual(profile.read()["settings"]["sample_format"], "pcm24")

    def test_legacy_explicit_wem_survives_passive_page_load(self):
        self.config.mkdir()
        file = self.config / "profile.sqlite3"
        with closing(sqlite3.connect(file)) as db, db:
            db.execute(
                "CREATE TABLE settings(name TEXT PRIMARY KEY, value TEXT NOT NULL)"
            )
            db.execute("INSERT INTO settings VALUES (?,?)", ("format", '"wem"'))
        before = file.read_bytes()
        self.assertEqual(profile.read()["settings"]["format"], "wem")
        self.assertEqual(cli_config.execute("get")["config"]["format"], "original")
        self.assertEqual(file.read_bytes(), before)
        self.assertFalse((self.config / "settings.json").exists())

    def test_original_export_skips_bad_sample_but_saving_still_checks_it(self):
        self.config.mkdir()
        saved = self.config / "settings.json"
        # 用缺失的游戏检验是否进入来源检查，不依赖本机安装，也不会实际导出。
        command = ["export", "Annie", "--game", str(self.base / "absent"), "--json"]

        def exported(*extra):
            with redirect_stdout(StringIO()) as output, redirect_stderr(StringIO()):
                self.assertEqual(main([*command, *extra]), 1)
            return json.loads(output.getvalue())["error_code"]

        with closing(sqlite3.connect(self.config / "profile.sqlite3")) as db, db:
            db.execute(
                "CREATE TABLE settings(name TEXT PRIMARY KEY, value TEXT NOT NULL)"
            )
            db.executemany(
                "INSERT INTO settings VALUES (?,?)",
                [("format", '"wem"'), ("sample_format", "broken")],
            )
        for source, code in (
            ("legacy", "settings_file_invalid"),
            ("saved", "settings_value_invalid"),
        ):
            with self.subTest(source=source):
                if source == "saved":
                    saved.write_text('{"format":"original","sample_format":"bad"}')
                before = saved.read_bytes() if saved.exists() else None
                self.assertEqual(
                    cli_config.execute("get", "format")["config"],
                    {"format": "original"},
                )
                self.assertEqual(exported(), "game_path_invalid")
                self.assertEqual(
                    exported("--format", "wav", "--sample-format", "pcm24"),
                    "game_path_invalid",
                )
                with self.assertRaises(ValueError) as failure:
                    cli_config.execute("get", "sample_format")
                self.assertEqual(failure.exception.error_code, code)
                self.assertEqual(exported("--format", "wav"), code)
                with self.assertRaises(ValueError):
                    cli_config.execute("set", "web.open_browser", "true")
                self.assertEqual(saved.read_bytes() if saved.exists() else None, before)

    def test_client_and_voice_are_checked_together_with_per_folder_history(self):
        a, b = (self.base / name for name in ("a", "b"))
        for root in (a, b):
            (root / "Game/DATA/FINAL").mkdir(parents=True)

        # 只核实已列出的可选语言，不依赖本机 WAD。
        def locales(game):
            return ["en_US", "zh_CN"] if game.parent == a else ["de_DE"]

        with patch.object(paths, "audio_locales", side_effect=locales):
            cli_config.execute("set", "game", str(a / "Game"), locale="zh_CN")
            before = (self.config / "settings.json").read_bytes()
            with self.assertRaises(ValueError) as failure:
                cli_config.execute("set", "game", str(b), locale="zh_CN")
            self.assertEqual(failure.exception.error_code, "audio_locale_unavailable")
            self.assertEqual(failure.exception.error_params["available"], ["de_DE"])
            self.assertEqual((self.config / "settings.json").read_bytes(), before)
            cli_config.execute("set", "game", str(b))
            prefs = preferences.read()
            self.assertEqual(prefs.values["locale"], "de_DE")
            self.assertEqual(prefs.locale_for(a), "zh_CN")
            self.assertIsNone(prefs.locale_for(self.base / "unrelated"))
            cli_config.execute("set", "game", str(a))
            self.assertEqual(paths.settings()["locale"], "zh_CN")
            self.assertNotIn("root", paths.settings())
            cli_config.execute("unset", "locale")
            self.assertIsNone(preferences.read().locale_for(a))
            cli_config.execute("unset", "game")
            self.assertIsNone(preferences.read().values["game"])
            self.assertTrue(a.is_dir())
            with self.assertRaises(ValueError):
                cli_config.execute("set", "locale", "zh_CN")

    def test_old_window_can_save_other_fields_but_cannot_overwrite_changes(self):
        old = profile.read()["settings_revision"]
        previous_log = diagnostics.settings({})["settings_revision"]
        cli_config.execute("set", "format", "both")
        profile.update(
            {"settings": {"sample_format": "pcm24"}, "settings_revision": old}
        )
        self.assertEqual(
            cli_config.execute("get", "sample_format")["config"],
            {"sample_format": "pcm24"},
        )
        self.assertEqual(profile.read()["settings"]["format"], "both")
        cli_config.execute("unset", "format")
        with self.assertRaises(diagnostics.Conflict):
            profile.update(
                {
                    "settings": {"format": "wav", "theme": "clean"},
                    "settings_revision": old,
                }
            )
        self.assertEqual(profile.read()["settings"]["theme"], "hextech")
        self.assertNotIn("format", profile.read()["settings"])
        self.assertEqual(preferences.read().values["format"], "original")
        with preferences.edit() as prefs:
            prefs.save({"log.level": "debug"})
        with self.assertRaises(diagnostics.Conflict):
            diagnostics.settings({"level": "error", "settings_revision": previous_log})
        self.assertEqual(preferences.read().values["log.level"], "debug")

    def test_changed_output_does_not_move_originals_and_failed_save_is_atomic(self):
        custom = self.base / "clips"
        with paths.storage_session() as initial:
            cli_config.execute("set", "output", str(custom))
            self.assertEqual(paths.layout(), initial)
        self.assertEqual(paths.layout()["library"], initial["library"])
        self.assertEqual(paths.layout()["output"], str(custom))
        self.assertFalse(custom.exists())
        saved = self.config / "settings.json"
        original = saved.read_bytes()
        with (
            patch.object(Path, "replace", side_effect=PermissionError),
            self.assertRaises(PermissionError),
        ):
            cli_config.execute("unset", "output")
        self.assertEqual(saved.read_bytes(), original)
        with self.assertRaises(ValueError):
            cli_config.execute("set", "output", str(saved))
        self.assertEqual(saved.read_bytes(), original)
        cli_config.execute("unset", "output")
        self.assertEqual(paths.layout(), initial)

    def test_short_windows_sharing_conflicts_keep_other_settings(self):
        # 多进程同时读取和保存时，Windows 可在读取或原子替换的一侧短暂拒绝访问。
        cli_config.execute("set", "sample_format", "pcm24")
        saved = self.config / "settings.json"
        read, replace = Path.read_bytes, Path.replace
        busy = {"read", "replace"}

        def check(key):
            if key in busy:
                busy.remove(key)
                failure = PermissionError()
                failure.winerror = 5
                raise failure

        def read_when_ready(file):
            if file == saved:
                check("read")
            return read(file)

        def replace_when_ready(file, destination):
            if destination == saved:
                check("replace")
            return replace(file, destination)

        with (
            patch.object(Path, "read_bytes", read_when_ready),
            patch.object(Path, "replace", replace_when_ready),
        ):
            cli_config.execute("set", "format", "both")
        self.assertFalse(busy)
        values = cli_config.execute("get")["config"]
        self.assertEqual((values["format"], values["sample_format"]), ("both", "pcm24"))

    def test_active_task_blocks_migration_and_checkpoint_survives_restart(self):
        source, target = self.base / "source", self.base / "target"
        source.mkdir()
        versions(source / "library", create=True)
        original = (source / "library/library.json").read_bytes()
        self.config.mkdir()
        old = {"root": str(source)}
        new = {"root": str(target)}
        (self.config / "v4-output.json").write_text(json.dumps(old))
        with paths.storage_session(), self.assertRaises(ValueError) as failure:
            migration.move(old, new, lambda **kwargs: None)
        self.assertEqual(failure.exception.error_code, "settings_lock_unavailable")
        self.assertFalse(target.exists())

        def interrupt(**progress):
            if progress.get("done") == 1:
                raise InterruptedError

        with self.assertRaises(InterruptedError):
            migration.move(old, new, interrupt)
        # 旧版迁移优先恢复，不能读取被其他窗口独占的偏好并把默认值当作保存值。
        with closing(sqlite3.connect(self.config / "profile.sqlite3")) as db, db:
            db.execute(
                "CREATE TABLE settings(name TEXT PRIMARY KEY, value TEXT NOT NULL)"
            )
            db.execute("INSERT INTO settings VALUES ('sample_format', ?)", ('"pcm24"',))
            db.commit()
            db.execute("BEGIN EXCLUSIVE")
            with self.assertRaises(ValueError) as failure:
                cli_config.execute("set", "format", "wav")
            self.assertEqual(
                failure.exception.error_code, "library_migration_incomplete"
            )
            self.assertFalse((self.config / "settings.json").exists())
            migration.move(paths.settings(), None, lambda **kwargs: None)
        self.assertEqual(paths.settings(), new)
        self.assertEqual((target / "library/library.json").read_bytes(), original)
        cli_config.execute("set", "format", "wav")
        self.assertEqual(profile.read()["settings"]["sample_format"], "pcm24")
        self.assertEqual(
            cli_config.execute("get", "output")["config"]["output"],
            str(target / "exports"),
        )
