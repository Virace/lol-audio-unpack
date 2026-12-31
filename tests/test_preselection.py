"""工作台启动、首选存储和窗口间的设置冲突。只在隔离的配置及目录中运行。"""

import os
import unittest
from contextlib import redirect_stdout
from email.message import Message
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import BoundedSemaphore
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from lol_audio_unpack.app import diagnostics, paths, preferences, preflight
from lol_audio_unpack.messages import known_error_code
from lol_audio_unpack.web import __main__ as launch
from lol_audio_unpack.web import jobs, resources, sources, upload
from lol_audio_unpack.web.preselection import Preselection
from lol_audio_unpack.web.routes import dispatch
from lol_audio_unpack.web.setup import PLAYBACK_SLOTS, Setup


class PreselectionTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(
            patch.dict(os.environ, LAU_CONFIG_DIR=str(self.home / "config"))
        )
        self.enterContext(
            patch.object(paths, "default_root", return_value=self.home / "store")
        )
        self.enterContext(patch.object(sources, "cache_portraits"))
        # 只验证各窗口拿到的目录、候选和实际保存值，不模拟 WAD 或清单格式。
        self.a, self.b = self.home / "A", self.home / "B"
        for game in (self.a, self.b):
            (game / "Game/DATA/FINAL").mkdir(parents=True)
        self.enterContext(
            patch.object(paths, "audio_locales", return_value=["en_US", "zh_CN"])
        )
        self.enterContext(
            patch.object(
                sources,
                "open_game",
                side_effect=lambda root, code, available: {"locale": code},
            )
        )

    def server(self, **options):
        return SimpleNamespace(
            setup=Setup(Preselection(**options) if options else None),
            jobs=SimpleNamespace(snapshot=lambda: None),
            previews=Mock(pending=False),
            playback=BoundedSemaphore(PLAYBACK_SLOTS),
            manifests=Mock(),
            manifest_versions=Mock(),
        )

    def initial(self, server, **fields):
        return dispatch(server, "init", {"discover": False, **fields})

    def test_hardlink_preview_uses_existing_parents_without_writes(self):
        server = self.server()
        output = self.b / "new" / "clips"
        query = {"library": str(self.a / "library"), "output": str(output)}
        self.assertIn(
            "hardlinkPreview", resources.describe()["capabilities"]["features"]
        )
        with patch.object(preflight, "_supports_links", return_value=True) as check:
            self.assertEqual(
                dispatch(server, "hardlink-preview", query), {"status": "available"}
            )
            check.assert_called_once_with(self.b)
        with patch.object(preflight, "_supports_links", return_value=None):
            self.assertEqual(
                dispatch(server, "hardlink-preview", {"output": str(output)}),
                {"status": "unknown"},
            )
        self.assertFalse(output.parent.exists())
        self.assertFalse((self.a / "library").exists())
        for bad in ({}, {"output": "relative"}, dict(query, library=7)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                dispatch(server, "hardlink-preview", bad)

    def test_hardlink_rejection_precedes_task_and_submission_receipt(self):
        server = self.server()
        server.jobs = jobs.Jobs()
        output = self.b / "clips"
        item = {
            "scope": {"library": "recorded"},
            "id": 7,
            "stamp": "recorded",
            "source": "a",
        }
        payload = {
            "kind": "selection",
            "action": "export",
            "label": "link",
            "submission": "once",
            "items": [item],
            "output": str(output),
            "format": "wem",
            "hardlink": True,
        }
        stat = Path.stat
        for status, code in (
            ("different_volume", "hardlink_volume_mismatch"),
            ("unsupported", "hardlink_unsupported"),
        ):

            def volume(path, *args, different=status == "different_volume", **kwargs):
                info = stat(path, *args, **kwargs)
                if different and path == self.b:
                    return os.stat_result((*info[:2], info.st_dev ^ 1, *info[3:]))
                return info

            with (
                self.subTest(status=status),
                patch.object(Path, "stat", volume),
                patch.object(preflight, "_supports_links", return_value=False),
                patch.object(jobs, "Thread") as thread,
            ):
                self.assertEqual(
                    dispatch(server, "hardlink-preview", {"output": str(output)}),
                    {"status": status},
                )
                with self.assertRaises(ValueError) as caught:
                    dispatch(server, "start", payload.copy())
                self.assertEqual(known_error_code(caught.exception), code)
                self.assertIsNone(server.jobs.snapshot())
                self.assertFalse(server.jobs.receipts)
                thread.assert_not_called()
                self.assertFalse(output.exists())

    def test_temporary_source_and_output_are_accepted_per_window(self):
        paths.save(
            {
                "client": str(self.b),
                "locale": "en_US",
                "previous_clients": {str(self.a): "zh_CN"},
            }
        )
        output = str(self.home / "clips")
        server = self.server(game=str(self.a / "Game"), output=output)
        first = self.initial(server)
        token = first["preselection"]["id"]
        self.assertEqual((first["gamePath"], first["locale"]), (str(self.a), "zh_CN"))
        self.assertEqual(first["paths"]["output"], output)
        self.assertTrue(first["onboarding"])
        self.assertFalse(paths.default_root().exists())

        dispatch(
            server,
            "setup",
            {
                "action": "output",
                "root": "",
                "previous_root": "",
                "onboarding": True,
                "settings_revision": first["settings_revision"],
            },
        )
        opened = dispatch(
            server, "open", {"path": first["gamePath"], "locale": first["locale"]}
        )
        self.assertEqual(opened["scope"]["client"], str(self.a))
        current = self.initial(server, accepted_preselection=token)
        self.assertFalse(current["onboarding"])
        self.assertEqual(current["accepted_preselection"], token)
        self.assertNotIn("preselection", current)
        self.assertEqual(
            (current["gamePath"], current["locale"]), (str(self.b), "en_US")
        )
        self.assertEqual(
            current["paths"]["output"], str(paths.default_root() / "exports")
        )
        self.assertEqual(self.initial(server)["gamePath"], str(self.a))
        restarted = self.server(game=str(self.b))
        self.assertNotEqual(
            self.initial(restarted, accepted_preselection=token)["preselection"]["id"],
            token,
        )

    def test_occupied_output_does_not_block_browsing(self):
        output = self.home / "occupied"
        output.write_bytes(b"existing")
        server = self.server(game=str(self.a), locale="zh_CN", output=str(output))
        state = self.initial(server)
        preset = state["preselection"]
        self.assertEqual(preset["output_error"]["error_code"], "folder_path_occupied")
        self.assertNotIn("error", preset)
        self.assertEqual(state["paths"]["output"], str(output))
        self.assertEqual((state["gamePath"], state["locale"]), (str(self.a), "zh_CN"))
        self.assertEqual(output.read_bytes(), b"existing")
        self.assertFalse(paths.default_root().exists())

    def test_bad_locale_preserves_choice_and_never_falls_back(self):
        paths.save({"root": "", "client": str(self.b), "locale": "en_US"})
        server = self.server(game=str(self.a), locale="fr_FR")
        state = self.initial(server)
        self.assertEqual(state["client"]["path"], str(self.a))
        self.assertIsNone(state["locale"])
        problem = state["preselection"]["error"]
        self.assertEqual(problem["error_code"], "audio_locale_unavailable")
        self.assertEqual(problem["error_params"]["available"], ["en_US", "zh_CN"])
        with preferences.edit() as prefs:
            prefs.save({"web.startup_source": "library"})
        state = self.initial(self.server(locale="zh_CN"))
        self.assertEqual(state["preselection"]["kind"], "locale")
        self.assertIsNone(state["gamePath"])
        self.assertEqual(paths.settings()["client"], str(self.b))

    def test_manifest_locale_error_keeps_inspected_source_for_correction(self):
        server = self.server(game_manifest="71598DE0893FA296", locale="fr_FR")
        server.manifests.inspect.return_value = {
            "source_ref": "inspected",
            "locale": "zh_CN",
            "locales": ["zh_CN", "en_US"],
        }
        token = self.initial(server)["preselection"]["id"]
        result = dispatch(server, "inspect-manifest", {"preselection_id": token})
        self.assertEqual(result["source_ref"], "inspected")
        self.assertEqual(
            result["locale_error"]["error_code"], "audio_locale_unavailable"
        )
        self.assertEqual(result["locale_error"]["error_params"]["requested"], "fr_FR")
        server.manifests.open.assert_not_called()

    def test_obsolete_window_cannot_overwrite_same_field_after_switching_back(self):
        paths.save({"root": "", "client": str(self.a), "locale": "zh_CN"})
        server = self.server()
        old = revision = self.initial(server)["settings_revision"]
        for path in (self.b, self.a):
            result = dispatch(
                server,
                "setup",
                {
                    "action": "client",
                    "path": str(path),
                    "locale": "zh_CN",
                    "settings_revision": revision,
                },
            )
            revision = result["settings_revision"]
        target = str(self.home / "new storage")
        dispatch(
            server,
            "setup",
            {"action": "output", "root": target, "settings_revision": old},
        )
        with self.assertRaises(diagnostics.Conflict) as problem:
            dispatch(
                server,
                "setup",
                {
                    "action": "client",
                    "path": str(self.b),
                    "locale": "en_US",
                    "settings_revision": old,
                },
            )
        self.assertEqual(problem.exception.error_code, "setup_changed")
        self.assertEqual(paths.settings()["root"], target)
        self.assertEqual(paths.settings()["client"], str(self.a))

    def test_headless_bad_path_is_recoverable_after_listening(self):
        server = MagicMock(server_port=17632)
        first = {}

        def serve():
            first.update(self.initial(server))
            self.assertEqual(
                dispatch(server, "inspect-client", {"path": str(self.b)})["path"],
                str(self.b),
            )

        server.serve_forever.side_effect = serve
        args = SimpleNamespace(
            path=Path(__file__), headless=True, locale="zh_CN", port=0
        )
        with (
            redirect_stdout(StringIO()),
            patch.object(
                launch, "_assets", side_effect=AssertionError("无头模式不能读取页面")
            ),
            patch("webbrowser.open") as browser,
        ):
            launch.run(
                launch.web_parser("lau web"), args, server_type=lambda *args: server
            )
        browser.assert_not_called()
        self.assertEqual(
            first["preselection"]["error"]["error_code"], "client_folder_required"
        )
        self.assertFalse((paths.config_dir() / "settings.json").exists())

    def test_manifest_correction_keeps_only_the_authorized_side(self):
        game = self.home / "game.manifest"
        game.write_bytes(b"GAME input")
        server = self.server(game_manifest=str(game), lcu_manifest="0000000000000001")
        server.manifests.inspect.side_effect = lambda value: value
        offer = self.initial(server)["preselection"]
        server.manifests.inspect.assert_not_called()
        server.manifest_versions.select.assert_not_called()
        token = offer["id"]
        initial = dispatch(server, "inspect-manifest", {"preselection_id": token})
        self.assertEqual(
            (initial.game, initial.lcu), (b"GAME input", "0000000000000001")
        )

        raw = (
            '--sample\r\nContent-Disposition: form-data; name="game_preselection"\r\n\r\n'
            f'{token}\r\n--sample\r\nContent-Disposition: form-data; name="lcu_manifest_id"\r\n'
            "\r\n0000000000000002\r\n--sample--\r\n"
        ).encode()
        headers = Message()
        headers["Content-Type"] = "multipart/form-data; boundary=sample"
        headers["Content-Length"] = str(len(raw))
        data = upload.read_request(BytesIO(raw), headers, "inspect-manifest")
        fixed = dispatch(server, "inspect-manifest", data)
        self.assertEqual((fixed.game, fixed.lcu), (b"GAME input", "0000000000000002"))
        alone = dispatch(server, "inspect-manifest", {"game": data["game"]})
        self.assertIsNone(alone.lcu)
        with patch("lol_audio_unpack.web.preselection.local_part") as read:
            for bad in (
                {"preselection_id": token, "path": str(game)},
                {"game": {"preselection": "other"}},
                {"game": data["game"], "lcu": {"preselection": token}},
            ):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    dispatch(server, "inspect-manifest", bad)
            read.assert_not_called()
