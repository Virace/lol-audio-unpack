"""同一安装的页面、终端和自动检查共用已验结果，单次换渠道不改变默认偏好。"""

import json
import os
import sqlite3
import time
import unittest
from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from lol_audio_unpack import cli_update
from lol_audio_unpack.app import diagnostics, preferences
from lol_audio_unpack.updates import check, manifest, network, service


class UpdateChannelTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, LAU_CONFIG_DIR=str(self.folder)))
        self.key = Ed25519PrivateKey.generate()
        public = self.key.public_key().public_bytes_raw()
        self.enterContext(patch.object(check, "PUBLIC_KEYS", (public,)))
        self.install = check.Installation("4.1.0-pre.1", "win-amd64")
        self.enterContext(patch.object(check, "installed", return_value=self.install))
        self.web = service.Updates(self.install)
        self.fetch = self.enterContext(patch.object(network, "fetch"))

    def sample(self, version, revision=2):
        file = (
            Path(__file__).resolve().parents[1] / "tools/examples/update-example.json"
        )
        payload = json.loads(file.read_text("utf-8").replace("4.1.0", version))[
            "payload"
        ]
        payload.update(
            channel="preview" if "-" in version else "stable",
            revision=revision,
            published_at="2026-01-01T00:00:00Z",
        )
        return manifest.encode(
            {
                "payload": payload,
                "key_id": manifest.key_id(self.key.public_key()),
                "signature": b64encode(
                    self.key.sign(manifest.signed_bytes(payload))
                ).decode(),
            }
        )

    def status(self):
        return self.web.request("lau-update-status", {})

    def test_source_checkout_has_no_update_or_settings_writes(self):
        with patch.object(check, "installed", return_value=None):
            result = cli_update.execute()
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["error_code"], "lau_update_unavailable")
        self.fetch.assert_not_called()
        self.assertFalse(list(self.folder.iterdir()))

    def test_history_failure_reports_selected_channel_without_network(self):
        with preferences.edit() as prefs:
            prefs.save({"update.channel": "stable"})
        # 安装是预览版。检查记录库无法打开，也不能把选择的稳定版改报成安装渠道。
        (self.folder / "v4-updates.sqlite3").mkdir()
        for option, expected in ((None, "stable"), ("preview", "preview")):
            with self.subTest(option=option):
                result = cli_update.execute(option)
                self.assertEqual(result["status"], "failed")
                self.assertEqual(result["error_code"], "lau_update_save_failed")
                self.assertEqual(result["channel"], expected)
                self.assertIsNone(result["asset"])
        self.fetch.assert_not_called()

    def test_update_does_not_depend_on_game_path(self):
        saved = self.folder / "settings.json"
        original = b'{"game":"relative","update.channel":"stable"}'
        saved.write_bytes(original)
        self.fetch.side_effect = [self.sample("4.1.0"), None]
        result = cli_update.execute()
        self.assertEqual(result["channel"], "stable")
        self.assertEqual(result["result"], "available")
        self.assertEqual(saved.read_bytes(), original)

    def test_failed_history_read_keeps_channel_selected_before_preference_change(self):
        with preferences.edit() as prefs:
            prefs.save({"update.channel": "stable"})

        def change_during_read(db, install, lane):
            self.assertEqual(lane, "stable")
            with preferences.edit() as prefs:
                prefs.save({"update.channel": "preview"})
            raise sqlite3.OperationalError

        with patch.object(service.history, "_read", side_effect=change_during_read):
            result = cli_update.execute()
        self.assertEqual(result["error_code"], "lau_update_save_failed")
        self.assertEqual(result["channel"], "stable")
        self.assertEqual(preferences.read().values["update.channel"], "preview")
        self.fetch.assert_not_called()

    def test_override_keeps_reminder_and_both_version_floors(self):
        self.fetch.side_effect = [
            self.sample("4.2.0-pre.1"),
            None,
            self.sample("4.1.0"),
            None,
            self.sample("4.1.0", 1),
            self.sample("4.2.0-pre.1", 1),
        ]
        preview = cli_update.execute()
        status = self.status()
        self.assertEqual(preview["asset"], status["asset"])
        skipped = self.web.request(
            "lau-update-reminder",
            {
                "revision": status["revision"],
                "version": "4.2.0-pre.1",
                "action": "skip",
            },
        )
        stable = cli_update.execute("stable")
        self.assertEqual(stable["channel"], "stable")
        self.assertEqual(stable["status"], "ok", stable)
        self.assertEqual(
            stable["asset"]["filename"], "lol-audio-unpack-4.1.0-win-amd64.zip"
        )
        self.assertEqual(self.status(), skipped)
        self.assertFalse((self.folder / "settings.json").exists())
        switched = self.web.request(
            "lau-update-settings",
            {
                "revision": skipped["revision"],
                "channel": "stable",
                "auto_check": False,
                "route": {"id": "preset-ghproxy"},
            },
        )
        self.assertIsNone(switched["asset"])
        self.assertIsNone(switched["reminder"]["skipped_version"])
        self.assertFalse(switched["auto_check"])
        self.assertEqual(self.web.start(automatic=True), switched)
        self.assertEqual(self.fetch.call_count, 4)
        for lane in ("stable", "preview"):
            with self.subTest(channel=lane):
                blocked = cli_update.execute(None if lane == "stable" else lane)
                self.assertEqual(blocked["channel"], lane)
                self.assertEqual(blocked["error_code"], "lau_update_rollback")
                self.assertIsNone(blocked["asset"])
                self.fetch.assert_called_with(
                    "https://ghproxy.net/https://raw.githubusercontent.com/Virace/"
                    f"lol-audio-unpack/refs/heads/lau-updates/{lane}.json"
                )
        self.assertEqual(self.status()["channel"], "stable")
        with self.assertRaises(diagnostics.Conflict):
            self.web.request(
                "lau-update-settings",
                {"revision": skipped["revision"], "auto_check": True},
            )

    def test_stable_installation_can_opt_into_a_later_preview(self):
        install = check.Installation("4.1.0", "win-amd64")
        self.web = service.Updates(install)
        before = self.status()
        self.assertEqual(before["channel"], "stable")
        selected = self.web.request(
            "lau-update-settings",
            {"revision": before["revision"], "channel": "preview"},
        )
        self.assertEqual(self.status(), selected)
        self.assertIsNone(selected["asset"])
        self.assertEqual(selected["route"]["selected"], "github")
        self.fetch.side_effect = [self.sample("4.2.0-pre.1"), None]
        with patch.object(check, "installed", return_value=install):
            result = cli_update.execute()
        self.assertEqual(result["channel"], "preview")
        self.assertEqual(result["result"], "available")
        self.assertEqual(result["asset"], self.status()["asset"])
        self.assertEqual(result["release"], self.status()["release"])
        self.assertFalse(result["downgrade"])

    def test_cli_waits_for_web_check_and_stable_can_finish_independently(self):
        pending, finish = Event(), Event()

        def fetch(url, *, size=None):
            if size is not None:
                return None
            if url.endswith("stable.json"):
                return self.sample("4.1.0")
            pending.set()
            if not finish.wait(5):
                raise TimeoutError
            return self.sample("4.2.0-pre.1")

        def wait(seconds):
            # 让网络回包严格晚于第二个用户开始等待，避免靠机器快慢碰运气。
            finish.set()
            time.sleep(min(0.01, seconds))

        self.fetch.side_effect = fetch
        try:
            self.assertEqual(
                self.web.request("check-lau-update", {})["phase"], "checking"
            )
            self.assertTrue(pending.wait(5))
            self.assertEqual(cli_update.execute("stable")["status"], "ok")
            self.assertEqual(self.status()["phase"], "checking")
            with patch.object(service, "sleep", wait):
                result = cli_update.execute()
            self.assertEqual(result["status"], "ok")
            self.assertEqual(result["release"]["version"], "4.2.0-pre.1")
            self.assertEqual(result["asset"], self.status()["asset"])
            self.assertEqual(self.fetch.call_count, 4)
            self.assertEqual(
                [
                    call.kwargs["size"]
                    for call in self.fetch.call_args_list
                    if "size" in call.kwargs
                ],
                [1000002, 1000002],
            )
        finally:
            finish.set()

    def test_channel_switch_discards_late_result_even_if_switched_back(self):
        pending, finish = Event(), Event()
        with preferences.edit() as prefs:
            prefs.save({"update.channel": "stable"})

        def fetch(url, *, size=None):
            pending.set()
            if not finish.wait(5):
                raise TimeoutError
            return self.sample("4.2.0")

        self.fetch.side_effect = fetch
        with ThreadPoolExecutor(max_workers=1) as pool:
            job = pool.submit(cli_update.execute)
            try:
                self.assertTrue(pending.wait(5))
                for lane in ("preview", "stable"):
                    with preferences.edit() as prefs:
                        prefs.save({"update.channel": lane})
            finally:
                finish.set()
            late = job.result(timeout=5)
            self.assertEqual(late["error_code"], "lau_update_changed")
            self.assertEqual(late["channel"], "stable")
        self.assertIsNone(self.status()["asset"])
        self.assertEqual(self.status()["phase"], "idle")

    def test_independent_settings_merge_without_restoring_stale_downloads(self):
        self.fetch.side_effect = [self.sample("4.2.0-pre.1"), None]
        cli_update.execute()
        before = self.status()
        with preferences.edit() as prefs:
            prefs.save({"update.auto_check": False})
        self.assertEqual(self.status()["asset"], before["asset"])
        route = {"revision": before["revision"], "route": {"id": "preset-ghproxy"}}
        changed = self.web.request("lau-update-settings", route)
        self.assertFalse(changed["auto_check"])
        self.assertEqual(changed["route"]["selected"], "preset-ghproxy")
        self.assertIsNone(changed["asset"])
        with self.assertRaises(diagnostics.Conflict):
            self.web.request(
                "lau-update-settings", {**route, "route": {"id": "github"}}
            )
        self.assertEqual(self.status(), changed)

    def test_legacy_signed_channel_keeps_its_floor_after_settings_import(self):
        # 808b136 的更新检查和偏好在同一行。旧版本没有可选渠道。
        saved = {
            "identity": ["4.1.0-pre.1", "win-amd64", "full"],
            "revision": "prior-check",
            "auto_check": False,
            "route": {"selected": "github", "prefix": None},
            "reminder": {"skipped_version": "4.2.0-pre.1", "remind_after": None},
            "pending": "previous-process",
            "started": int(time.time()),
            "expires": 86401,
            "success": 1,
            "code": None,
            "checked": {"preview": "preview"},
            "baselines": {"preview": self.sample("4.2.0-pre.1", 5).decode()},
        }
        with closing(sqlite3.connect(self.folder / "v4-updates.sqlite3")) as db, db:
            db.execute(
                "CREATE TABLE updates(id INTEGER PRIMARY KEY, data TEXT NOT NULL)"
            )
            db.execute("INSERT INTO updates VALUES (1, ?)", (json.dumps(saved),))
        before = self.status()
        self.assertEqual(before["phase"], "idle")
        self.assertTrue(before["stale"])
        self.assertIsNone(before["asset"])
        self.assertFalse(before["auto_check"])
        self.assertEqual(before["reminder"], saved["reminder"])
        with preferences.edit() as prefs:
            prefs.save({"update.channel": "stable"})
        self.fetch.return_value = self.sample("4.2.0-pre.1", 4)
        blocked = cli_update.execute("preview")
        self.assertEqual(blocked["error_code"], "lau_update_rollback")
        self.assertIsNone(blocked["asset"])
        self.assertFalse(self.status()["auto_check"])

    def test_lower_stable_is_an_explicit_downgrade_not_an_upgrade(self):
        with preferences.edit() as prefs:
            prefs.save({"update.channel": "stable"})
        self.fetch.side_effect = [
            self.sample("4.0.0"),
            None,
            self.sample("3.9.0", 3),
            manifest.Missing("404"),
        ]
        result = cli_update.execute()
        self.assertEqual(result["status"], "ok")
        self.assertTrue(result["downgrade"])
        self.assertEqual(result["version"], "4.1.0-pre.1")
        self.assertEqual(result["release"]["version"], "4.0.0")
        self.assertTrue(
            result["asset"]["download_url"].endswith(
                "/lol-audio-unpack-4.0.0-win-amd64.zip"
            )
        )
        self.assertEqual(self.status()["result"], "no_match")
        self.assertIsNone(self.status()["asset"])
        for code in ("lau_update_rollback", "lau_update_missing"):
            failed = cli_update.execute()
            self.assertEqual(failed["status"], "failed")
            self.assertEqual(failed["error_code"], code)
            self.assertIsNone(failed["asset"])
