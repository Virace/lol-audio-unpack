"""打包前实测反例的最小复现。只验证业务决策，不读取个人设置或改写媒体库。"""

import os
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import BoundedSemaphore, Event
from types import SimpleNamespace
from unittest.mock import patch

from lol_audio_unpack.app import Request, paths
from lol_audio_unpack.app.collection import compare
from lol_audio_unpack.web import audio
from lol_audio_unpack.web.routes import dispatch
from lol_audio_unpack.web.setup import PLAYBACK_SLOTS, Setup


class DeliveryTests(unittest.TestCase):
    def test_missing_reference_is_not_a_verified_comparison(self):
        # 缩减自国服 16.24 的克烈事件。播放动作已确认，引用的媒体仍有缺失。
        event = {
            "name": "Play_sfx_Kled_movement_saddlejingle",
            "hash": 1303011953,
            "category": "Kled_Base_SFX",
            "status": "complete",
            "actions": [1027],
            "targets": [],
        }
        complete = {"items": [], "events": [event], "versions": {}}
        missing = dict(complete, events=[dict(event, missing_media=[222669363])])
        for side in ("previous", "current"):
            with self.subTest(side=side):
                previous = missing if side == "previous" else complete
                current = missing if side == "current" else complete
                result = {"relation_issues": [], "status": "ok"}
                compare(None, previous, current, result)
                self.assertEqual(result["event_counts"], {"unverified": 1})
                self.assertEqual(result["status"], "partial")

    def test_frozen_defaults_follow_program_without_probing_home(self):
        home = Path.cwd().resolve() / "personal"
        target = home / "Desktop" / "export"
        with (
            patch.object(sys, "frozen", True, create=True),
            patch.dict(os.environ, LOCALAPPDATA=str(home)),
            patch.object(Path, "home", side_effect=AssertionError("不应探测个人目录")),
        ):
            os.environ.pop("LAU_CONFIG_DIR", None)
            for base in (home / "Downloads", home / "Desktop"):
                with patch.object(sys, "executable", str(base / "lau.exe")):
                    self.assertEqual(paths.config_dir(), base / "config")
                    self.assertEqual(paths.cache_dir(), base / "cache")
                    self.assertEqual(
                        paths.layout(),
                        {
                            "root": str(base / "output"),
                            "library": str(base / "output/library"),
                            "output": str(base / "output/exports"),
                        },
                    )
                    self.assertEqual(
                        paths.prepare_output(target, needs_library=True), target
                    )
                    os.environ["LAU_CONFIG_DIR"] = str(home / "settings")
                    self.assertEqual(paths.config_dir(), home / "settings")
                    self.assertEqual(paths.cache_dir(), base / "cache")
                    self.assertEqual(paths.layout()["root"], str(base / "output"))
                    del os.environ["LAU_CONFIG_DIR"]

    def test_explicit_offline_output_needs_no_default_store(self):
        target = Path.cwd() / "explicit-output"
        missing = Path.cwd() / "disconnected-storage"
        with patch.object(
            paths, "settings", return_value={"root": str(missing)}
        ) as settings:
            self.assertEqual(paths.prepare_output(target), target)
            with self.assertRaises(ValueError):
                paths.prepare_output(target, needs_library=True)
            with self.assertRaises(ValueError):
                paths.layout()
            settings.return_value = {"moving": {"source": "unused"}}
            with self.assertRaises(ValueError):
                paths.prepare_output(target)


class PlaybackTests(unittest.TestCase):
    def test_switch_waits_for_playback_without_blocking_its_save(self):
        switching, finish_save = Event(), Event()

        class Playback(BoundedSemaphore):
            def __enter__(self):
                switching.set()
                # 给旧版的互相等待设上限，确保回归时测试可以退出。
                if not self.acquire(timeout=3):
                    raise TimeoutError("切换库与试听入队互相等待")
                return self

        with patch.object(paths, "settings", return_value={}):
            server = SimpleNamespace(
                setup=Setup(),
                playback=Playback(PLAYBACK_SLOTS),
                jobs=SimpleNamespace(snapshot=lambda: None),
            )
        previews = server.previews = audio.Previews(server)
        item = {"source": "Yasuo_Base_VO", "save": True}
        with patch.object(
            audio, "preview_request", return_value=Request(client=Path.cwd())
        ):
            key = previews.register(item)

        def retain(item, *, payload):
            if not finish_save.wait(8):
                raise TimeoutError("未收到保存完成信号")

        with (
            patch.object(audio, "retain", side_effect=retain) as saved,
            patch.object(paths, "settings", return_value={}),
            patch.object(
                paths, "validate", side_effect=AssertionError("仍在保存时不能切库")
            ),
            patch.object(paths, "save") as change,
            ThreadPoolExecutor(max_workers=1) as worker,
        ):
            try:
                with server.playback:
                    switching.clear()
                    pending = worker.submit(
                        dispatch,
                        server,
                        "setup",
                        {"action": "library", "root": str(Path.cwd())},
                    )
                    self.assertTrue(switching.wait(3), "切换没有进入播放保护区")
                    previews.queue(previews.get(key), b"audio")
                with self.assertRaises(ValueError):
                    pending.result(timeout=4)
                self.assertEqual(previews.status(key)["status"], "saving")
                change.assert_not_called()
            finally:
                finish_save.set()
                previews.close()
            saved.assert_called_once_with(item, payload=b"audio")
            self.assertEqual(previews.status(key)["status"], "saved")
