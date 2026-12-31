"""统一命令的外部行为。游戏目录只用于枚举文件名，实际格式另用同版实样核对。"""

import io
import json
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from lol_audio_unpack import cli_version
from lol_audio_unpack.__main__ import main
from lol_audio_unpack.app import layout, paths, preferences
from lol_audio_unpack.app.request import Request
from lol_audio_unpack.cli_help import COMMANDS, SUBCOMMANDS
from lol_audio_unpack.cli_output import Progress
from lol_audio_unpack.cli_parser import translator
from lol_audio_unpack.lookup.resources import Clip


def command(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(list(map(str, argv)))
    return code, out.getvalue(), err.getvalue()


class UnifiedCommandTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.config = self.root / "settings"
        self.enterContext(
            patch.dict(os.environ, LAU_CLI_LANG="zh", LAU_CONFIG_DIR=str(self.config))
        )
        self.enterContext(
            patch.object(paths, "default_root", return_value=self.root / "output")
        )
        self.game = self.root / "export"
        champions = self.game / "Game/DATA/FINAL/Champions"
        champions.mkdir(parents=True)
        for name in ("Annie", "Annie.zh_CN", "Annie.en_US"):
            (champions / f"{name}.wad.client").touch()

    def test_help_uses_local_build_and_actual_workbench(self):
        folder = self.root / "lib/lol_audio_unpack"
        page = folder / "web/dist"
        constants = SimpleNamespace(
            LAU_SERVER_VERSION="4.0.0-pre.2", LAU_SERVER_REVISION="123abcd"
        )
        self.enterContext(patch.dict(sys.modules, BUILD_CONSTANTS=constants))
        self.enterContext(patch.object(sys, "frozen", True, create=True))
        self.enterContext(patch.object(sys, "executable", str(self.root / "lau.exe")))
        self.enterContext(
            patch.object(cli_version, "__file__", str(folder / "cli_version.py"))
        )
        cli_version.version.cache_clear()
        self.addCleanup(cli_version.version.cache_clear)
        with patch(
            "lol_audio_unpack.updates.service.launch",
            side_effect=AssertionError("帮助不能触发更新"),
        ):
            code, home, err = command()
            self.assertEqual((code, err), (0, ""))
            self.assertIn(
                "4.0.0-pre.2 (123abcd) · Workbench 未安装", home.splitlines()[0]
            )
            self.assertNotIn("--lobby", home)
            self.assertNotIn("--all-skins", home)
            for args in (("-h",), ("--help",), ("help",)):
                self.assertEqual(command(*args), (0, home, ""))
            page.mkdir(parents=True)
            (page / "index.html").touch()
            for web, revision in (("1.3.0", "abc1234"), ("1.4.0", "def5678")):
                manifest = {"web": web, "commit": revision}
                (self.root / "BUILD.json").write_text(
                    json.dumps({"workbench": {"manifest": manifest}}), encoding="utf8"
                )
                self.assertIn(
                    f"Workbench {web} ({revision})",
                    command("--help")[1].splitlines()[0],
                )
            for name in (*COMMANDS, *SUBCOMMANDS):
                topic = name.split()
                page = command("help", *topic)
                self.assertEqual(page[0], 0)
                for flag in ("-h", "--help"):
                    self.assertEqual(page, command(*topic, flag), name)
            self.assertEqual(command("--web", "--help"), command("web", "--help"))
        self.assertFalse(self.config.exists())

    def test_conflicts_report_once_before_opening_sources(self):
        cases = (
            ("export", "Annie", "--all"),
            ("export", "Annie", "--format", "original", "--sample-format", "pcm16"),
            ("--champion", "Annie", "--export", "export", "--output", "output"),
            ("--champion", "Annie", "--media", "--event", "name"),
            ("--champion", "Annie", "--play", "--select", "1", "--pcm"),
            (
                "--champion",
                "Annie",
                "--select",
                "1",
                "--source",
                "a",
                "--location",
                "b",
                "--pcm",
            ),
            (
                "export",
                "Annie",
                "--format",
                "both",
                "--sample-format",
                "float",
                "--wav-format",
                "pcm16",
            ),
            ("export", "--target", "map:abc"),
            ("export", "--target", "map:*"),
            ("list", "media", "--map", "0", "--skin", "1"),
            ("list", "media", "--library", "saved", "--locale", "zh_CN"),
            ("list", "media", "Annie", "--play", "--select", "1"),
            ("search", "Annie", "R", "--category", "Lobby"),
            ("list", "locales", "--locale", "zh_CN"),
            ("list", "versions", "--game", "game"),
            ("export", "--target", "Annie:1", "--select", "2"),
            ("--game", "a", "--game", "b", "list", "maps"),
            ("--cdn", "16.24", "export", "Annie", "--game-manifest", "bad"),
            ("--lcu-manifest", "bad", "list", "locales"),
            ("export", "--all", "--all-maps"),
            ("--target", "Annie", "--all-champions"),
            ("--champion", "Annie", "--select", "1"),
            ("--output", "clips"),
            ("--champion", "Annie", "--exp", "clips"),
            ("--champion", "Annie", "--events", "--summary"),
            ("--champion", "Annie", "--skin", "1", "--skin", "-1", "--export"),
            ("collect", "Annie", "--jobs", "9"),
            ("compare", "Annie", "--against", "archive", "--summary", "--changes-only"),
            ("audit", "Annie", "--event", "test"),
            ("config", "get", "--locale", "zh_CN"),
            ("update", "--channel", "rc"),
            ("exprot", "Annie", "--export", "clips"),
        )
        with (
            patch(
                "lol_audio_unpack.app.preferences.read",
                side_effect=AssertionError("不能读取偏好"),
            ),
            patch(
                "lol_audio_unpack.cli_cdn.open_source",
                side_effect=AssertionError("不能检测清单"),
            ),
            patch.object(
                paths, "client_root", side_effect=AssertionError("不能读取客户端")
            ),
        ):
            for argv in cases:
                with self.subTest(argv=argv):
                    code, out, err = command(*argv, "--json")
                    self.assertEqual((code, err), (2, ""))
                    failure = json.loads(out)
                    self.assertEqual(failure["stage"], "arguments")
                    self.assertTrue(failure["error_code"])
                    self.assertTrue(failure["hint"])
            code, out, err = command(
                "export",
                "Annie",
                "--all",
                "--cdn",
                "16.24",
                "--game",
                "./game",
                "--json",
            )
            self.assertEqual((code, err), (2, ""))
            self.assertGreaterEqual(len(json.loads(out)["error_params"]["problems"]), 2)
            self.assertEqual(command("update", "--channel", "rc")[0], 2)
            self.assertEqual(command("--web", "--media")[0], 2)
        self.assertFalse(self.config.exists())

    def test_same_game_and_selection_in_both_spellings(self):
        # 适配层止于已验证的业务请求，避免为检查参数访问实际 WAD。
        def receive(args, progress, *, cli):
            return {
                "request": {
                    "client": args.client,
                    "champion": args.champion,
                    "skin_ids": args.skin_ids,
                    "lobby": args.lobby,
                    "all_skins": args.all_skins,
                    "format": args.format,
                    "export": args.export,
                },
                "status": "ok",
            }

        with patch("lol_audio_unpack.cli_actions.run_prepared", side_effect=receive):
            prefix = ("--game", self.game, "--locale", "zh_CN")
            tail = (
                "--skin",
                "2",
                "--skin",
                "1",
                "--skin",
                "2",
                "--category",
                "Lobby",
                "--format",
                "wav",
                "--json",
            )
            for argv in (
                (*prefix, "export", "Annie", "--output", "web", *tail),
                ("export", "Annie", *prefix, *tail, "--output", "web"),
                (*prefix, "--champion", "Annie", "--export", "web", *tail),
            ):
                with self.subTest(argv=argv):
                    code, out, err = command(*argv)
                    self.assertEqual((code, err), (0, ""))
                    self.assertEqual(
                        json.loads(out)["request"],
                        {
                            "command": "export",
                            "client": str(self.game),
                            "champion": "Annie",
                            "skin_ids": [1, 2],
                            "all_skins": False,
                            "lobby": True,
                            "format": "wav",
                            "export": str(Path.cwd() / "web"),
                        },
                    )
            for scope, expected in (
                ((), (True, True)),
                (("--skin", "0"), (False, False)),
                (("--category", "Lobby"), (False, True)),
            ):
                code, out, err = command(
                    "list", "media", "Annie", *prefix, *scope, "--json"
                )
                r = json.loads(out)["request"]
                self.assertEqual(
                    (code, err, r["all_skins"], r["lobby"]), (0, "", *expected)
                )
        self.assertFalse(self.config.exists())

    def test_path_script_still_defaults_to_base_skin_and_json(self):
        with patch("lol_audio_unpack.app.run.query", return_value=({}, ())):
            with patch("pathlib.Path.cwd", return_value=self.root):
                code, out, err = command("./export", "Annie", "--media")
            self.assertEqual((code, err), (0, ""))
            request = json.loads(out)["request"]
            self.assertEqual(request["skin_ids"], [0])
            self.assertFalse(request["lobby"])
            self.assertNotIn("unified", request)
            code, out, err = command(
                self.game, "Annie", "--all-skins", "--lobby", "--media"
            )
            self.assertEqual((code, err), (0, ""))
            self.assertTrue(json.loads(out)["request"]["lobby"])

    def test_locale_candidates_and_directory_overrides_are_temporary(self):
        self.assertEqual(
            command("config", "set", "game", self.game, "--locale", "zh_CN")[0], 0
        )
        original = (self.config / "settings.json").read_bytes()
        code, out, err = command("list", "locales", "--json")
        self.assertEqual(
            (code, err, json.loads(out)["locales"]), (0, "", ["en_US", "zh_CN"])
        )
        code, out, err = command(
            "list", "skins", "Annie", "--locale", "fr_FR", "--json"
        )
        result = json.loads(out)
        self.assertEqual(
            (code, err, result["error_code"]), (1, "", "audio_locale_unavailable")
        )
        self.assertEqual(result["error_params"]["available"], ["en_US", "zh_CN"])
        code, out, err = command(
            "list", "maps", "--game", self.root / "missing", "--json"
        )
        self.assertEqual(
            (code, err, json.loads(out)["error_code"]), (1, "", "game_path_invalid")
        )
        self.assertEqual((self.config / "settings.json").read_bytes(), original)

    def test_human_results_keep_skin_numbers_and_every_distinct_source(self):
        options = ("--game", self.game, "--locale", "zh_CN")

        def query(args, client, result, catalog):
            if args.skins:
                result["skins"] = [{"id": 1001, "skin": 1, "name": "哥特萝莉 安妮"}]
                return {}, ()
            return {
                n: [Clip({"source": f"source-{n}/{i}"}, lambda: b"") for i in range(2)]
                for n in range(4)
            }, ()

        with patch("lol_audio_unpack.app.run.query", side_effect=query):
            code, out, err = command("list", "skins", "Annie", *options)
            self.assertEqual((code, err), (0, ""))
            self.assertIn("--skin 1 ", out)
            code, out, err = command("--champion", "Annie", "--media", *options)
            self.assertEqual((code, err), (3, ""))
            for n in range(4):
                for i in range(2):
                    self.assertIn(f"source-{n}/{i}", out)

    def test_ambiguous_export_lists_each_location_and_one_correction(self):
        sources = ("choose/1.ogg", "ban/1.ogg", "sfx/1.ogg")
        positions = {1: [Clip({"source": name}, lambda: b"") for name in sources]}
        args = (
            "export",
            "Annie",
            "--game",
            self.game,
            "--locale",
            "zh_CN",
            "--category",
            "Lobby",
            "--select",
            "1",
        )
        with patch("lol_audio_unpack.app.run.query", return_value=(positions, ())):
            for flags in ((), ("--summary",)):
                code, out, err = command(*args, *flags)
                self.assertEqual((code, out), (1, ""))
                for name in sources:
                    self.assertEqual(err.count(name), 1, err)
                self.assertEqual(err.count("--location"), 1, err)
            code, out, err = command(*args, "--summary", "--json")
            self.assertEqual((code, err), (1, ""))
            result = json.loads(out)
            self.assertEqual(result["choice"], "source")
            self.assertEqual(result["error_params"]["available"], list(sources))
            self.assertEqual(result["exceptions"]["total"], 1)
            self.assertIn("--location", result["hint"])

    def test_summary_groups_actual_failures_and_separates_progress(self):
        def run(args, progress, *, cli):
            progress({"phase": "start", "target": "Annie"})
            rows = [{"target": "Annie", "status": "ok"}]
            for i in range(5):
                rows.append(
                    {
                        "target": str(i),
                        "status": "failed",
                        "error_code": "game_archive_missing",
                        "error": "missing",
                    }
                )
            rows[-1]["shared_with"] = "0"
            return {
                "status": "partial",
                "request": {"champion": "Annie"},
                "targets": rows,
                "totals": {
                    "planned": 6,
                    "statuses": {"ok": 1, "failed": 5},
                    "unstarted": 0,
                },
            }

        with patch("lol_audio_unpack.cli_actions.run_prepared", side_effect=run):
            code, out, err = command(
                "--game",
                self.game,
                "--locale",
                "zh_CN",
                "--all",
                "--summary",
                "--progress",
                "--json",
            )
            data = json.loads(out)
            self.assertEqual((code, json.loads(err)["phase"]), (3, "start"))
            self.assertNotIn("targets", data)
            self.assertEqual(data["exceptions"]["total"], 4)
            self.assertEqual(len(data["exceptions"]["examples"]), 3)
            self.assertEqual(data["totals"]["planned"], 6)
        with patch(
            "lol_audio_unpack.cli_actions.run_prepared", side_effect=KeyboardInterrupt
        ):
            code, out, err = command(
                "list",
                "media",
                "Annie",
                "--game",
                self.game,
                "--locale",
                "zh_CN",
                "--json",
            )
            self.assertEqual(
                (code, err, json.loads(out)["status"]), (130, "", "cancelled")
            )

    def test_interactive_download_uses_bytes_without_an_invented_percentage(self):
        with (
            patch("lol_audio_unpack.cli_output.monotonic", side_effect=[0, 0.1, 0.5]),
            redirect_stderr(io.StringIO()) as stream,
        ):
            progress = Progress(False, translator("en"))
            progress({"phase": "download", "network_bytes": 20})
            self.assertEqual(stream.getvalue(), "")
            progress({"phase": "download", "network_bytes": 1000})
            progress.finish()
        self.assertIn("1,000 B", stream.getvalue())
        self.assertNotIn("%", stream.getvalue())

    def test_summary_retains_real_ambiguity_without_counting_lobby(self):
        def query(args, client, result, catalog):
            clips = {
                n: [Clip({"source": f"Map11/{n}/{i}"}, lambda: b"") for i in range(2)]
                for n in range(4)
            }
            clips[4] = [
                Clip({"lobby": kind, "source": kind}, lambda: b"")
                for kind in ("choose", "ban", "sfx")
            ]
            clips[5] = []
            return clips, ()

        with patch("lol_audio_unpack.app.run.query", side_effect=query):
            code, out, err = command(
                "list",
                "media",
                "Annie",
                "--game",
                self.game,
                "--locale",
                "zh_CN",
                "--summary",
                "--json",
            )
        self.assertEqual((code, err), (3, ""))
        data = json.loads(out)
        self.assertEqual(data["totals"]["multiple_sources"], 4)
        issues = data["exceptions"]
        self.assertEqual(issues["total"], 5)
        self.assertEqual(
            issues["reasons"],
            {"media_source_required": 4, "media_candidate_missing": 1},
        )
        self.assertEqual(len(issues["examples"]), 3)
        self.assertEqual(
            issues["examples"][0]["error_params"]["available"],
            ["Map11/0/0", "Map11/0/1"],
        )

    def test_explicit_offline_export_does_not_need_the_old_profile(self):
        self.config.mkdir()
        (self.config / "profile.sqlite3").write_bytes(b"broken")

        def run(args, progress, *, cli):
            return {"request": {"format": args.format}, "status": "ok"}

        with patch("lol_audio_unpack.cli_actions.run_prepared", side_effect=run):
            code, out, err = command(
                "export",
                "Annie",
                "--library",
                self.root,
                "--output",
                self.root / "other",
                "--format",
                "original",
                "--json",
            )
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(json.loads(out)["request"]["format"], "original")

    def test_explicit_paths_survive_bad_unrelated_defaults_at_publication(self):
        self.config.mkdir()
        state = self.config / "settings.json"
        options = (
            "export",
            "Annie",
            "--game",
            self.game,
            "--locale",
            "zh_CN",
            "--format",
            "original",
            "--json",
        )
        target = self.root / "chosen"
        state.write_text(json.dumps({"locale": 9, "output": "bad-path"}))
        saved = state.read_bytes()

        def receive(args, *a, **kw):
            self.assertEqual(Path(paths.layout()["output"]), target)
            self.assertEqual(args.export, target)

        with patch("lol_audio_unpack.app.run.execute", side_effect=receive) as execute:
            code, out, err = command(*options, "--output", target)
            self.assertEqual((code, err), (0, ""), out)
            execute.assert_called_once()
            self.assertEqual(command(*options)[0], 1)
        self.assertEqual(state.read_bytes(), saved)
        state.write_text(json.dumps({"root": "bad-path"}))
        self.assertEqual(command(*options, "--output", target)[0], 1)

    def test_occupied_single_output_does_not_discard_an_independent_delivery(self):
        import pyvgmstream

        original = self.root / "one.wem"
        wave = self.root / "one.wav"
        for path in (self.game / "Game/DATA/FINAL/Champions").iterdir():
            path.write_bytes(b"archive")
        original.write_bytes(b"edited")
        options = (
            "--game",
            self.game,
            "--locale",
            "zh_CN",
            "--champion",
            "Annie",
            "--select",
            "42",
            "--wem",
            original,
            "--wav",
            wave,
            "--json",
        )
        clips = {42: [Clip({"source": "Annie.wad.client/42"}, lambda: b"raw")]}
        with (
            patch("lol_audio_unpack.app.run.query", return_value=(clips, ())),
            patch("lol_audio_unpack.app.automatic.Originals") as originals,
            patch("pyvgmstream.open_stream_from_buffer") as decode,
            patch("lol_audio_unpack.app.delivery._play") as play,
        ):
            originals.return_value.read.return_value = b"raw"
            decoder = decode.return_value.__enter__.return_value
            decoder.sample_format = pyvgmstream.SampleFormat.PCM16
            decoder.sample_size = 2
            decoder.channels = decoder.play_samples = 1
            decoder.sample_rate = 44100
            decoder.read_frames.return_value = b"00"
            decoder.write_wav.side_effect = lambda f, **kw: f.write(b"wave")
            code, out, err = command(*options)
            self.assertEqual((code, err), (3, ""))
            result = json.loads(out)
            self.assertEqual(result["issues"][0]["error_code"], "file_already_exists")
            self.assertEqual(wave.read_bytes(), b"wave")
            self.assertEqual(original.read_bytes(), b"edited")
            self.assertEqual(command(*options)[0], 1)
            self.assertEqual(command(*options, "--play")[0], 3)
            play.assert_called_once()
            self.assertEqual(play.call_args.args[0], b"wave")

    def test_default_export_and_originals_use_the_same_storage_after_binding(self):
        store = self.root / "new store"
        store.mkdir()
        resolve = paths.client_root

        def change_during_binding(path):
            with preferences.edit() as pref:
                pref.save({"root": str(store)})
            return resolve(path)

        def receive(args, progress, *, cli):
            self.assertEqual(Path(paths.layout()["library"]), store / "library")
            self.assertEqual(args.export, store / "exports")
            return {"request": {}, "status": "ok"}

        with (
            patch.object(paths, "client_root", side_effect=change_during_binding),
            patch("lol_audio_unpack.cli_actions.run_prepared", side_effect=receive),
        ):
            code, _, err = command(
                "export", "Annie", "--game", self.game, "--locale", "zh_CN", "--json"
            )
        self.assertEqual((code, err), (0, ""))

    def test_failed_source_still_has_a_summary_without_inventing_a_plan(self):
        dest = self.root / "new"
        code, out, err = command(
            "export",
            "--all",
            "--game",
            self.root / "missing",
            "--output",
            dest,
            "--summary",
            "--json",
        )
        self.assertEqual((code, err), (1, ""))
        data = json.loads(out)
        self.assertEqual(data["stage"], "source")
        self.assertEqual(data["exceptions"]["reasons"], {"game_path_invalid": 1})
        self.assertEqual(data["totals"]["planned"], 0)
        self.assertEqual(data["output"], str(dest))
        self.assertGreaterEqual(data["total_ms"], 0)
        self.assertFalse(dest.exists())
        self.assertFalse(self.config.exists())

    def test_interactive_scope_limit_precedes_download_consent(self):
        def confirm(*args, **kwargs):
            self.assertIn("GAME only", sys.stderr.getvalue())
            raise KeyboardInterrupt

        source = SimpleNamespace(
            root=self.game,
            describe=lambda: {"kind": "cdn", "limitations": ["GAME only"]},
            confirm=confirm,
        )
        with (
            patch("lol_audio_unpack.__main__.terminal", return_value=True),
            patch("lol_audio_unpack.cli_cdn.open_source") as opening,
        ):
            opening.return_value.__enter__.return_value = source
            code, out, err = command(
                "export", "--all", "--game-manifest", "0000000000000001"
            )
        self.assertEqual(code, 130)
        self.assertEqual((out + err).count("GAME only"), 1)
        self.assertFalse(self.config.exists())

    def test_guidance_only_suggests_valid_actions_and_reports_path_conflicts(self):
        for argv in [("list", "skins"), ("search", "R")]:
            code, out, err = command(*argv, "--json")
            self.assertEqual((code, err), (2, ""))
            self.assertNotIn("--map", json.loads(out)["error"])
        code, out, _ = command("--champion", "Annie", "--select", "1", "--json")
        self.assertEqual(code, 2)
        self.assertNotIn("--media", json.loads(out)["error"])
        code, out, _ = command(
            "--champion",
            "Annie",
            "--wem",
            "same",
            "--wav",
            "./same",
            "--select",
            "1",
            "--format",
            "wav",
            "--json",
        )
        self.assertEqual(code, 2)
        for option in ("--format", "--wem", "--wav"):
            self.assertIn(option, json.loads(out)["error"])

    def test_annie_two_q_declarations_keep_a_stable_export_name(self):
        # 16.24 安妮皮肤 1 的同一位置有两个完整的 Q 声明。首次查询和库内读取顺序可不同。
        key = (687181633, "Base/Annie_Base_VO_audio.wpk")
        names = ["Play_vo_Annie_Spell3DQCast", "Play_vo_AnnieQ_cast3D"]
        rows = [
            {"name": name, "category": "Annie_Base_VO", "targets": [key]}
            for name in names
        ]
        for unified, version, order, expected in (
            (True, None, rows, names[1]),
            (True, None, rows[::-1], names[1]),
            (True, False, rows, names[1]),
            (False, None, rows, names[0]),
        ):
            with self.subTest(unified=unified, version=version):
                opts = Request(
                    client=self.root,
                    offline=True,
                    unified=unified,
                    include_version=version,
                )
                events = layout._event_groups(opts, [], order, "unlinked")
                self.assertEqual(next(iter(events[key])), expected)
