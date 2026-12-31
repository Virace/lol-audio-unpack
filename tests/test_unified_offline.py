"""旧库的浏览关联、明确选择和固定快照。样例正文只用来核对存取，不模拟音频格式。"""

import errno
import json
import sqlite3
import unittest
from contextlib import ExitStack, closing, contextmanager, nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from lol_audio_unpack.app import Request, automatic, collection, run
from lol_audio_unpack.app.collection import batch
from lol_audio_unpack.app.library import Objects, begin_version, fingerprint
from lol_audio_unpack.app.request import prepare
from lol_audio_unpack.lookup.game_files import GameFiles
from lol_audio_unpack.lookup.resources import Client, Clip
from lol_audio_unpack.messages import error, known_error_code


def clip(source, **fields):
    data = source.encode()
    return Clip(
        dict(source=source, path=source, bytes=len(data), **fields), lambda: data
    )


def declaration(number, source, **fields):
    event = dict(
        name="Play_voice",
        category="VO",
        hash=10,
        status="complete",
        actions=[1027],
        **fields,
    )
    return event, {number: {source}}


class OfflineTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))

    def query(self, folder=None, **options):
        return run(
            Request(client=folder or self.root, offline=True, unified=True, **options)
        )

    def process(
        self,
        positions,
        *,
        comparing=False,
        relations=(),
        result=None,
        client=None,
        **kwargs,
    ):
        args = Request(
            client=client or self.root, champion="Annie", unified=True, jobs=1, **kwargs
        )
        if comparing:
            args.compare = self.root
        else:
            args.collect = self.root
        if result is None:
            result = {}
        result.update(status="ok", versions={"code": "16.24"}, locale="zh_CN")
        if len(args.skin_ids) > 1:
            result["skin_ids"] = list(args.skin_ids)
        with ExitStack() as stack:
            batch(args, Client(stack), positions, relations, result, None, None)
        return result

    def test_automatic_candidates_include_only_published_targets(self):
        # 16.24 已有库中的三个目标，另加入尚未完成首次登记的第四项。
        db = self.enterContext(closing(sqlite3.connect(":memory:")))
        db.execute("CREATE TABLE targets(name, scope, revision, prime)")
        for name in ("Aphelios", "map-0", "Yasuo", "Pending"):
            db.execute(
                "INSERT INTO targets VALUES (?,?,?,NULL)",
                (
                    name.lower(),
                    json.dumps({"hero": {"alias": name}}),
                    name != "Pending",
                ),
            )
        folder = self.root / "versions" / "auto-local"
        with patch.object(automatic, "open_index", return_value=nullcontext(({}, db))):
            for name in (None, "Unknown"):
                result = self.query(folder, champion=name)
                self.assertEqual(result["status"], "failed")
                self.assertCountEqual(
                    result["error_params"]["available"],
                    ["Yasuo", "Aphelios", "--map 0"],
                )

    def test_version_paths_can_be_passed_back_directly(self):
        plan = {"targets": {"Annie": None, "map-11": []}}
        expected = [
            begin_version(self.root, {"code": version}, plan, None, lambda: None).folder
            for version in ("16.23", "16.24")
        ]
        paths = self.query()["error_params"]["available"]
        self.assertCountEqual(paths, list(map(str, expected)))
        for path in paths:
            self.assertCountEqual(
                self.query(Path(path))["error_params"]["available"],
                ["Annie", "--map 11"],
            )

    def test_explicit_skins_and_lobby_are_independent(self):
        # 对应旧库安妮 1、2 号和选人音频。浏览时三类大厅位置都挂在两款皮肤下。
        positions = {
            1: [
                clip(kind, skins=[1, 2], lobby=kind)
                for kind in ("choose", "ban", "sfx")
            ],
            2: [clip("shared", skins=[1, 2])],
        }
        self.process(positions, skin_ids=[1, 2], lobby=True)
        for options, expected, status in (
            ({}, {1, 2}, "ok"),
            ({"skin_ids": [1, 2]}, {2}, "ok"),
            ({"category": "Lobby"}, {1}, "ok"),
            ({"skin_ids": [1], "category": "Lobby"}, {1, 2}, "ok"),
            ({"skin_ids": [1, 999]}, {2}, "partial"),
            ({"skin_ids": [999], "category": "Lobby"}, {1}, "partial"),
            ({"skin_ids": [999]}, set(), "failed"),
        ):
            with self.subTest(options=options):
                result = self.query(**options)
                self.assertEqual(result["status"], status)
                items = {c["id"]: c["locations"] for c in result.get("candidates", ())}
                self.assertEqual(set(items), expected)
                if 1 in expected:
                    self.assertCountEqual(
                        [loc["source"] for loc in items[1]], ["choose", "ban", "sfx"]
                    )
        legacy = run(Request(client=self.root, offline=True, skin_ids=[1]))
        self.assertCountEqual([c["id"] for c in legacy["candidates"]], [1, 2])

    def test_same_event_preserves_each_skin_and_physical_source(self):
        # a 在两款皮肤中都有，但仅第 1 款通过当前事件播放 a。
        self.process(
            {42: [clip("a", skins=[1, 2]), clip("b", skins=[2])]},
            skin_ids=[1, 2],
            relations=[
                declaration(42, "a", skins=[1]),
                declaration(42, "b", skins=[2]),
            ],
        )
        result = self.query(event="Play_voice")
        self.assertEqual(result["status"], "partial")
        self.assertCountEqual(
            [
                (loc["source"], loc["skins"])
                for loc in result["candidates"][0]["locations"]
            ],
            [("a", [1]), ("b", [2])],
        )
        second = self.query(event="Play_voice", skin_ids=[2])
        self.assertEqual(second["status"], "ok")
        self.assertEqual(second["relation"]["targets"], [[42, "b"]])

    def test_saved_ids_can_cover_fewer_skins_and_lobby_parts(self):
        self.process(
            {
                1: [clip("choose", skins=[1, 2], lobby="choose")],
                2: [clip("one", skins=[1])],
                3: [clip("two", skins=[2])],
            },
            skin_ids=[1, 2],
            lobby=True,
            select_ids=[1, 2],
            relations=[declaration(3, "two", skins=[2])],
        )
        self.assertEqual(self.query()["status"], "ok")
        media = self.query(skin_ids=[1, 2])
        self.assertEqual(media["status"], "partial")
        self.assertEqual(media["issues"][0]["error_params"]["requested"], [2])
        self.assertEqual([c["id"] for c in media["candidates"]], [2])
        events = self.query(events="", skin_ids=[2])
        self.assertEqual(events["events"][0]["name"], "Play_voice")
        self.assertEqual(events["events"][0]["targets"], [])
        lobby = self.query(category="Lobby")
        self.assertEqual(lobby["status"], "partial")
        self.assertCountEqual(
            lobby["issues"][0]["error_params"]["missing"], ["ban", "sfx"]
        )
        # 明确定位这条已经保存的“选用”音频时，不要求另两类也入库。
        request = prepare(
            Request(
                client=self.root,
                unified=True,
                offline=True,
                category="Lobby",
                select_ids=[1],
                source="choose",
                pcm=True,
            )
        )
        result = {"status": "ok"}
        locations, _ = collection.query_offline(request, result)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(locations[1][0].read(), b"choose")

    def test_saved_id_does_not_supply_another_skins_same_event(self):
        self.process(
            {1: [clip("one", skins=[1])], 2: [clip("two", skins=[2])]},
            skin_ids=[1, 2],
            select_ids=[1],
            relations=[
                declaration(1, "one", skins=[1]),
                declaration(2, "two", skins=[2]),
            ],
        )
        options = {"event": "Play_voice", "skin_ids": [1, 2]}
        result = self.query(**options)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["issues"][0]["skins"], [2])
        self.assertEqual(result["candidates"][0]["locations"][0]["skins"], [1])
        self.assertEqual(
            self.query(event="Play_voice", skin_ids=[2])["status"], "failed"
        )
        selected = self.query(**options, select_ids=[1], wem=self.root / "one.wem")
        self.assertEqual(selected["status"], "ok")

    def test_missing_original_is_not_a_successful_offline_query(self):
        self.process({1: [clip("one")]}, skin_ids=[0])
        with patch.object(Objects, "path", return_value=self.root / "missing.wem"):
            result = self.query()
            legacy = run(Request(client=self.root, offline=True))
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["error_code"], "offline_file_size_invalid")
        self.assertEqual(legacy["status"], "partial")
        self.assertEqual(legacy["candidates"][0]["id"], 1)

    def test_unavailable_location_never_resolves_a_duplicate_or_blocks_siblings(self):
        self.process({1: [clip("a"), clip("b")], 2: [clip("c")]}, skin_ids=[0])
        path = Objects.path
        blocked = fingerprint(b"b")
        checked = []

        def inspect(objects, digest, **kwargs):
            checked.append(digest)
            if digest == blocked:
                raise error("library_object_symlink", path="b")
            return path(objects, digest, **kwargs)

        with patch.object(Objects, "path", inspect):
            listing = self.query()
            self.assertEqual(listing["status"], "partial")
            self.assertEqual(listing["issues"][0]["source"], "b")
            self.assertEqual([row["id"] for row in listing["candidates"]], [1, 2])
            output = self.root / "picked.wem"
            ambiguous = self.query(select_ids=[1], wem=output)
            self.assertEqual(ambiguous["error_code"], "media_source_required")
            self.assertEqual(ambiguous["error_params"]["available"], ["a", "b"])
            bad = self.query(select_ids=[1], source="b", wem=output)
            self.assertEqual(bad["error_code"], "library_object_symlink")
            self.assertFalse(output.exists())
            checked.clear()
            good = self.query(select_ids=[1], source="a", wem=output)
            self.assertEqual(good["status"], "ok")
            self.assertEqual(output.read_bytes(), b"a")
            self.assertEqual(set(checked), {fingerprint(b"a")})
            for run_index in range(2):
                exported = self.query(export=self.root / "out", keep_ogg=True)
                self.assertEqual(exported["status"], "partial")
                self.assertEqual(exported["batch"]["completed"], 2)
                self.assertEqual(exported["batch"]["reused"], 2 * run_index)
                self.assertEqual(exported["batch"]["unavailable"], 1)
                self.assertEqual(exported["export_errors"][0]["source"], "b")

    def test_incomplete_selection_is_never_published_as_a_baseline(self):
        positions = {1: [clip("a")], 2: [clip("b"), clip("ambiguous")]}
        selection = {"skin_ids": [0], "select_ids": [3, 2, 1]}
        failed = self.process(positions, **selection)
        self.assertEqual(failed["status"], "partial")
        self.assertEqual(failed["batch"]["completed"], 1)
        self.assertEqual(failed["batch"]["unavailable"], 2)
        self.assertCountEqual(
            [issue["error_code"] for issue in failed["issues"]],
            ["media_source_required", "media_id_unavailable"],
        )
        self.assertEqual(
            failed["issues"][1]["error_params"]["available"], ["b", "ambiguous"]
        )
        self.assertNotIn("collection", failed)
        self.assertEqual(self.query()["status"], "failed")
        positions.update({2: [clip("b")], 3: [clip("c")]})
        with self.assertRaises(ValueError) as caught:
            self.process(positions, snapshot="new", **selection)
        self.assertEqual(known_error_code(caught.exception), "snapshot_scope_mismatch")
        retry = self.process(positions, **selection)
        self.assertEqual(retry["status"], "ok")
        self.assertEqual(retry["batch"]["reused"], 1)
        self.assertCountEqual([c["id"] for c in self.query()["candidates"]], [1, 2, 3])

    def test_failed_current_id_is_not_a_content_or_event_deletion(self):
        positions = {1: [clip("a")], 2: [clip("b")]}
        options = {
            "skin_ids": [0],
            "select_ids": [1, 2],
            "relations": [declaration(2, "b")],
        }
        self.process(positions, **options)
        result = self.process({1: positions[1]}, comparing=True, **options)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["content_counts"], {"same": 1, "unverified": 1})
        self.assertEqual(result["event_counts"], {"unverified": 1})
        with self.assertRaises(ValueError) as caught:
            self.process(
                positions,
                comparing=True,
                all_skins=True,
                lobby=True,
                client=GameFiles("version", {}, [], None, prefetch=None).root,
            )
        self.assertEqual(
            known_error_code(caught.exception), "comparison_scope_mismatch"
        )
        params = caught.exception.error_params
        self.assertEqual(params["saved"]["skin"], 0)
        self.assertEqual(params["legacy_command"][1], "CLIENT")
        self.assertIn("--skin", params["legacy_command"])
        self.assertNotIn("--lobby", params["legacy_command"])

    def test_new_event_scope_does_not_suggest_an_invalid_legacy_command(self):
        # 旧路径式拒绝跨皮肤的单事件，不能提示原样粘贴一条必定失败的命令。
        positions = {1: [clip("value", skins=[1, 2])]}
        self.process(positions, skin_ids=[1, 2], event="Play_voice")
        with self.assertRaises(ValueError) as caught:
            self.process(positions, skin_ids=[1], event="Play_voice", comparing=True)
        self.assertEqual(
            known_error_code(caught.exception), "comparison_scope_mismatch"
        )
        params = caught.exception.error_params
        self.assertEqual(params["saved"]["skins"], [1, 2])
        self.assertNotIn("legacy_command", params)

    def test_same_explicit_skin_can_gain_a_second_event_declaration(self):
        # 16.24 伊芙琳同名事件同时出现在 VO 和 SFX，旧版只含一条时归属在范围里。
        options = {"event": "Play_voice", "skin_ids": [0]}
        self.process({1: [clip("a")]}, relations=[declaration(1, "a")], **options)
        first, links = declaration(1, "a", skins=[0])
        result = self.process(
            {1: [clip("a", skins=[0])]},
            result={"skin_ids": [0]},
            relations=[(first, links), (dict(first, category="SFX"), links)],
            comparing=True,
            **options,
        )
        self.assertEqual(result["content_counts"], {"same": 1})
        self.assertEqual(result["event_counts"], {"same": 1, "new": 1})
        self.assertFalse(result["changes"][0].get("skins_changed"))

    def test_disconnected_baseline_stops_reads_but_one_bad_file_does_not(self):
        positions = {n: [clip(str(n))] for n in range(10)}
        self.process(positions, skin_ids=[0])
        read = Objects.read

        def failing(objects, item):
            if item["id"] == 0:
                raise OSError(errno.EIO, "read failed")
            return read(objects, item)

        with patch.object(Objects, "read", failing):
            result = self.process(positions, skin_ids=[0], comparing=True)
        self.assertEqual(result["content_counts"], {"same": 9, "unverified": 1})
        with (
            patch.object(
                Objects, "read", side_effect=OSError(errno.ENODEV, "lost")
            ) as lost,
            self.assertRaises(OSError) as caught,
        ):
            self.process(positions, skin_ids=[0], comparing=True)
        self.assertEqual(caught.exception.errno, errno.ENODEV)
        lost.assert_called_once()

    def test_current_hashes_alone_are_not_completed_comparisons(self):
        positions = {1: [clip("a")], 2: [clip("b")]}
        self.process(positions, skin_ids=[0])

        @contextmanager
        def disconnected(*_):
            # 固定模拟后台旧件读完才通知断开，当前侧此时已取得全部摘要。
            yield {}
            raise OSError(errno.ENODEV, "lost")

        result = {}
        with (
            patch.object(collection, "verify_originals", disconnected),
            self.assertRaises(OSError),
        ):
            self.process(positions, skin_ids=[0], comparing=True, result=result)
        self.assertEqual(result["batch"]["completed"], 0)
        self.assertEqual(result["batch"]["unavailable"], 2)
        self.assertNotIn("changes", result)

    def test_missing_container_cannot_prove_shared_membership_changed(self):
        self.process(
            {1: [clip("shared", skins=[1, 2])], 2: [clip("lost", skins=[2])]},
            skin_ids=[1, 2],
            relations=[declaration(1, "shared", skins=[1, 2])],
        )
        result = self.process(
            {1: [clip("shared", skins=[1])]},
            skin_ids=[1, 2],
            relations=[declaration(1, "shared", skins=[1])],
            comparing=True,
            result={
                "issues": [{"path": "lost", "error_code": "media_container_invalid"}]
            },
        )
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["content_counts"], {"same": 1, "unverified": 1})
        self.assertEqual(result["relation_counts"], {"unverified": 1})
        self.assertIsNone(result["changes"][0]["skins_changed"])
        self.assertTrue(
            all(change["change"] == "unverified" for change in result["event_changes"])
        )

    def test_one_bad_read_keeps_the_other_object_without_publishing(self):
        broken = clip("a")
        broken.load = lambda: b""
        positions = {1: [broken], 2: [clip("b")]}
        result = self.process(positions, skin_ids=[0])
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["issues"][0]["error_code"], "media_size_mismatch")
        self.assertEqual(result["batch"]["completed"], 1)
        self.assertEqual(self.query()["status"], "failed")
        positions[1] = [clip("a")]
        retry = self.process(positions, skin_ids=[0])
        self.assertEqual(retry["status"], "ok")
        self.assertEqual(retry["batch"]["reused"], 1)

    def test_full_volume_stops_even_same_digest_writes(self):
        original = collection.store
        attempts = []

        def save(path, data, check):
            if path.suffix == ".wem":
                attempts.append(data)
                raise OSError(errno.ENOSPC, "full")
            return original(path, data, check)

        positions = {1: [clip("a")], 2: [clip("a")], 3: [clip("b")]}
        result = {}
        with (
            patch.object(collection, "store", save),
            self.assertRaises(OSError) as caught,
        ):
            self.process(positions, skin_ids=[0], result=result)
        self.assertEqual(caught.exception.errno, errno.ENOSPC)
        self.assertEqual(attempts, [b"a"])
        self.assertEqual(result["batch"]["unavailable"], 1)
        self.assertEqual(result["batch"]["unstarted"], 2)
        self.assertNotIn("collection", result)
