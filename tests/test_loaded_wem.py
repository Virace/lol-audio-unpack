"""可见行与试听拿到原件后的处理。用独立文件和真实 SQLite 观察读写边界。"""

import json
import os
import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, patch

from lol_audio_unpack.app import Request, automatic, paths
from lol_audio_unpack.app.library import Objects
from lol_audio_unpack.lookup.media_span import MediaSpan
from lol_audio_unpack.lookup.ranges import Reads, Region
from lol_audio_unpack.lookup.resources import Client
from lol_audio_unpack.web import audio, cache, media_reads, resources
from lol_audio_unpack.web.cdn_media import MediaRead, PlannedMedia
from lol_audio_unpack.web.manifest_sessions import ManifestStore
from lol_audio_unpack.web.media_scope import scope_key


def _body(tail):
    # 只验证 RIFF 声明是否齐全。实际编解码另用客户端原件核对。
    return b"RIFF" + (4 + len(tail)).to_bytes(4, "little") + b"WAVE" + tail


class LoadedWemTests(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(TemporaryDirectory()))
        self.home = home
        self.enterContext(patch.dict(os.environ, LAU_CONFIG_DIR=str(home / "cfg")))
        self.enterContext(
            patch.object(paths, "default_root", return_value=home / "out")
        )
        self.enterContext(patch.object(automatic, "labels_for", return_value={}))
        self.enterContext(patch.object(automatic.portraits, "cache"))
        self.enterContext(patch.object(media_reads.diagnostics, "background"))
        for name in ("probes", "parameters", "positions", "relations"):
            self.enterContext(
                patch.object(
                    cache,
                    name,
                    cache.Recent(
                        8,
                        weight=cache.EventLinks.weight if name == "relations" else len,
                    ),
                )
            )
        self.server = ManifestStore()
        self.addCleanup(self.server.close)
        self.enterContext(self.server.request())
        self.scope = {
            "champion": "Akali",
            "locale": "zh_CN",
            "skin_ids": [14],
            "client": str(home),
        }
        self.args = Request(
            client=home, champion="Akali", locale="zh_CN", skin_ids=[14], media=True
        )
        self.source = "Akali.wad.client/Skin14.wpk"
        self.stamp = "verified"
        self.wad = home / "Game/Akali.wad.client"
        self.wad.parent.mkdir()
        self.full = _body(b"12345678")
        self.parts = [self.full, _body(b"abcde123"), self.full, self.full[:-1]]
        self.wad.write_bytes(b"".join(self.parts))
        self.client = Client(self.enterContext(ExitStack()))
        self.client.track(self.wad)
        self.version = "16.24"
        self.enterContext(
            patch.object(media_reads, "checked_request", side_effect=self.checked)
        )
        self.enterContext(
            patch.object(media_reads, "prepare", side_effect=lambda args: args)
        )
        self.enterContext(
            patch.object(
                media_reads,
                "_probe_info",
                return_value={"rate": 44100, "duration": 1.25},
            )
        )
        self.enterContext(
            patch.object(audio, "preview_request", return_value=self.args)
        )
        self.positions()

    def checked(self, scope, stamp, evidence=None):
        if scope != self.scope or stamp != self.stamp:
            raise ValueError("stale")
        if evidence is not None:
            evidence.update(
                client=self.client,
                result={"locale": "zh_CN", "versions": {"game": self.version}},
            )
        return self.args

    def positions(self):
        key = scope_key(self.args, self.stamp)
        region = Region(str(self.wad), 0, self.wad.stat().st_size, False)
        values = {}
        start = 0
        for i, body in enumerate(self.parts, 1):
            loc = {
                "bytes": len(body),
                "source": self.source,
                "path": "Skin14.wpk",
                "wad": str(self.wad),
            }
            values[i, self.source] = (region, loc, start, None)
            start += len(body)
        cache.positions.put(key, values)
        # 声音 1 同时属于 A 和 B，A 还有另一个位置。
        rows = tuple(
            (
                {"name": event, "hash": i, "category": "SFX"},
                {n: {"Skin14.wpk"} for n in numbers},
            )
            for i, (event, numbers) in enumerate(
                [("A", [1, 2]), ("B", [1]), ("C", [3])]
            )
        )
        cache.relations.put(key, cache.EventLinks(rows, {}, {}))

    def item(self, number):
        return {
            "id": number,
            "source": self.source,
            "scope": self.scope,
            "stamp": self.stamp,
            "save": False,
            "retain_wem": True,
        }

    def probe(self, *numbers, **flags):
        return media_reads.parameters(
            {
                "scope": self.scope,
                "stamp": self.stamp,
                "items": [{"id": n, "source": self.source} for n in numbers],
                **(flags or {"save": False, "retain_wem": True}),
            }
        )

    def objects(self):
        return sorted(
            p.read_bytes()
            for p in Path(paths.layout()["library"]).glob("objects/*/*.wem")
        )

    def remote_store(self, media):
        initialize = automatic.Originals.__init__

        def configure(store, *args, **kwargs):
            initialize(store, *args, **kwargs)
            store.remote = True
            store.media = media
            if media:
                store.coverage = media.coverage

        self.enterContext(patch.object(automatic.Originals, "__init__", configure))
        self.enterContext(patch.object(media_reads, "_media", return_value=media))

    def test_save_reuses_this_read_plan_and_publishes_after_commit(self):
        media = Mock(cache=self.server.cache)
        self.remote_store(media)
        # 用已读区间代替网络。第二次规划可能丢掉真正读到的分片世代。
        first = {}
        for n, body in enumerate(self.parts[:2], 1):
            span = MediaSpan(0, len(body), 0)
            plan = PlannedMedia(None, span, (), bytes([n]))
            first[n, self.source] = MediaRead(plan, body, generations={n: "first"})
        media.prepare.side_effect = [first]
        with patch.object(Reads, "_load", side_effect=AssertionError("重读")):
            rows = self.probe(1, 2)
        self.assertEqual([row["retention"]["status"] for row in rows], ["saved"] * 2)
        media.prepare.assert_called_once()
        media.coverage.committed.assert_called_once()
        proofs = media.coverage.committed.call_args.args[0]
        self.assertEqual(
            [(read.generations, digest) for read, digest in proofs],
            [
                ({n: "first"}, sha256(b).hexdigest())
                for n, b in enumerate(self.parts[:2], 1)
            ],
        )
        self.assertEqual(self.objects(), sorted(self.parts[:2]))

    def test_unindexed_remote_source_does_not_prefetch_retained_bytes(self):
        self.remote_store(None)
        with patch.object(automatic, "prefetch_media") as prefetch:
            rows = self.probe(1, 2)
        prefetch.assert_not_called()
        self.assertEqual([row["retention"]["status"] for row in rows], ["saved"] * 2)
        self.assertEqual(self.objects(), sorted(self.parts[:2]))

    def test_visible_rows_keep_complete_audio_and_event_membership_once(self):
        result = self.probe(1, 1, 2, 3, 4)
        self.assertEqual(self.objects(), sorted({self.full, self.parts[1]}))
        self.assertEqual(
            [r["retention"]["status"] for r in result], ["saved"] * 4 + ["skipped"]
        )
        self.assertIn("retainWem", resources.describe()["capabilities"]["features"])
        root = Path(paths.layout()["library"])
        (dbfile,) = root.glob("versions/*/media.sqlite3")
        with closing(sqlite3.connect(dbfile)) as db:
            rows = [
                json.loads(r[0])
                for r in db.execute("SELECT item FROM media ORDER BY number")
            ]
            self.assertEqual(
                [(r["id"], r["source"], r["skins"], r["sha256"]) for r in rows],
                [
                    (n, self.source, [14], sha256(self.parts[n - 1]).hexdigest())
                    for n in (1, 2, 3)
                ],
            )
            self.assertEqual(
                sorted(
                    (n, json.loads(e)["name"])
                    for n, e in db.execute("SELECT number,event FROM links")
                ),
                [(1, "A"), (1, "B"), (2, "A"), (3, "C")],
            )
        self.assertFalse(Path(paths.layout()["output"]).exists())

    def test_parameters_are_neither_an_original_nor_permission_to_read_again(self):
        self.probe(1, save=False)
        self.probe(2, retain_wem=False)
        self.assertEqual(self.objects(), [])
        with (
            patch.object(Reads, "_read", side_effect=AssertionError("重复读 WAD")),
            patch.object(Objects, "read", side_effect=AssertionError("为时长读库")),
        ):
            rows = self.probe(1, 2)
            self.assertEqual(
                [(r["duration"], r["retention"]["status"]) for r in rows],
                [(1.25, "skipped")] * 2,
            )
            self.assertEqual(self.objects(), [])
        self.probe(1, save=True)
        self.assertEqual(self.objects(), [self.full])
        with patch.object(
            Objects, "read", side_effect=AssertionError("命中参数不再读正文")
        ):
            self.assertEqual(self.probe(1)[0]["retention"]["status"], "skipped")
        self.assertNotIn("retention", self.probe(1, save=False)[0])

    def test_write_failure_keeps_parameters_and_playable_bytes(self):
        with patch.object(
            automatic.Originals, "flush", side_effect=sqlite3.OperationalError("full")
        ):
            first, second = self.probe(1, 2)
        self.assertEqual(first["retention"]["status"], "failed")
        self.assertEqual(first["duration"], 1.25)
        self.assertEqual(second["retention"]["status"], "failed")
        self.assertIn("error", first["retention"])
        with patch.object(
            Reads, "_read", side_effect=AssertionError("丢掉了探测的原件")
        ):
            self.assertEqual(media_reads.listen(self.item(1))[0], self.full)
            self.assertEqual(
                media_reads.retain(self.item(1), payload=self.full)[0], self.full
            )
        folder, hits = automatic.stored(
            self.args,
            [(1, self.source), (2, self.source)],
            client=self.client,
            result={"locale": "zh_CN", "versions": {"game": self.version}},
        )
        self.assertTrue(folder)
        self.assertEqual(set(hits), {(1, self.source)})

    def test_cold_library_hit_does_not_read_wad_and_mixed_miss_only_reads_gap(self):
        self.probe(1)
        with (
            patch.object(cache, "probes", cache.Recent(8)),
            patch.object(cache, "parameters", cache.Recent(8)),
        ):
            calls = []
            original = Reads._load

            def load(reader, region, number, offset, length):
                calls.append(number)
                return original(reader, region, number, offset, length)

            with (
                patch.object(Reads, "_load", load),
                patch.object(automatic, "store", wraps=automatic.store) as writes,
            ):
                self.assertEqual(media_reads.listen(self.item(1))[0], self.full)
                self.probe(1, 2)
                self.assertEqual(calls, [2])
                self.assertEqual(
                    [
                        args[1]
                        for args, _ in writes.call_args_list
                        if args[0].suffix == ".wem"
                    ],
                    [self.parts[1]],
                )
        self.assertEqual(self.objects(), sorted(self.parts[:2]))

    def test_switching_library_expires_completed_parameters_and_pending_preview(self):
        previews = audio.Previews()
        self.addCleanup(previews.close)
        key = previews.register(self.item(2))
        self.probe(1)
        self.server.cache.library_generation = object()
        with patch.object(paths, "default_root", return_value=self.home / "other"):
            with self.assertRaises(ValueError):
                previews.load(previews.get(key))
            self.assertEqual(self.objects(), [])
            self.probe(1)
            self.assertEqual(self.objects(), [self.full])

    def test_cancelled_read_never_starts_a_save(self):
        original = Reads._load

        def disconnect(*args):
            data = original(*args)
            self.server.close()
            return data

        with patch.object(Reads, "_load", disconnect), self.assertRaises(ValueError):
            self.probe(1)
        self.assertEqual(self.objects(), [])
        self.assertFalse(cache.parameters.keys())

    def test_later_version_keeps_changed_id_and_only_adds_links_for_equal_bytes(self):
        self.probe(1)
        self.version = "16.25"
        self.stamp = "new"
        self.parts[0] = self.parts[1]
        self.wad.write_bytes(b"".join(self.parts))
        self.client.track(self.wad)
        self.positions()
        self.probe(1, 3)
        versions = Path(paths.layout()["library"]) / "versions"
        editions = {}
        for folder in versions.glob("auto-*"):
            index = automatic.manifest(folder, "akali")
            editions[index["versions"]["game"]] = {
                row["id"]: row["sha256"] for row in index["items"]
            }
        old = sha256(self.full).hexdigest()
        new = sha256(self.parts[1]).hexdigest()
        self.assertEqual(editions, {"16.24": {1: old}, "16.25": {1: new, 3: old}})
        self.assertEqual(self.objects(), sorted([self.full, self.parts[1]]))

    def test_corrupt_library_is_not_a_hit_or_an_overwrite_target(self):
        self.probe(1)
        root = Path(paths.layout()["library"])
        (path,) = root.glob("objects/*/*.wem")
        path.write_bytes(self.parts[1])
        self.server.cache.library_generation = object()
        (result,) = self.probe(1)
        self.assertEqual(result["duration"], 1.25)
        self.assertEqual(result["retention"]["status"], "failed")
        self.assertEqual(path.read_bytes(), self.parts[1])
        (folder,) = (root / "versions").glob("auto-*")
        offline = Request(client=folder, offline=True, champion="Akali")
        pair = 1, self.source
        with (
            patch.object(
                Reads, "_load", side_effect=AssertionError("离线请求不能回源")
            ),
            self.assertRaises(ValueError),
            media_reads._audio(offline, {}, folder.name, [pair], save=False) as read,
        ):
            read(*pair)
        self.server.cache.library_generation = object()
        index = folder / "media.sqlite3"
        index.write_bytes(b"damaged")
        (result,) = self.probe(2)
        self.assertEqual(result["duration"], 1.25)
        self.assertEqual(result["retention"]["status"], "failed")
        self.assertEqual(index.read_bytes(), b"damaged")

    def test_partial_writes_keep_only_committed_positions(self):
        store = automatic.store

        def refuse(path, data, check):
            if data == self.parts[1]:
                raise PermissionError("denied")
            return store(path, data, check)

        with patch.object(automatic, "store", refuse):
            rows = self.probe(1, 2, 3)
        self.assertEqual(
            [r["retention"]["status"] for r in rows], ["saved", "failed", "saved"]
        )
        self.assertEqual([r["duration"] for r in rows], [1.25] * 3)
        (folder,) = Path(paths.layout()["library"]).glob("versions/auto-*")
        self.assertEqual(
            [row["id"] for row in automatic.manifest(folder, "akali")["items"]], [1, 3]
        )
        self.assertEqual(self.objects(), [self.full])

    def test_no_input_means_no_save_and_late_missing_relations_keep_duration(self):
        key = scope_key(self.args, self.stamp)
        cache.relations.discard(key)
        with patch.object(
            media_reads, "_lookup", side_effect=ValueError("event data unavailable")
        ) as find:
            (short,) = self.probe(4)
            self.assertEqual(short["retention"], {"status": "skipped"})
            find.assert_not_called()
            (row,) = self.probe(1)
            self.assertEqual(row["duration"], 1.25)
            self.assertEqual(row["retention"]["status"], "failed")
        with self.assertRaises(ValueError):
            self.probe(1, save=True, retain_wem=True)
        self.assertEqual(self.objects(), [])

    def play(self, number, *, cancel=False):
        def deliver(*args, on_pcm):
            stream = SimpleNamespace(
                play_samples=2,
                sample_rate=44100,
                channels=1,
                done=True,
                read_frames=lambda count: b"",
            )
            on_pcm(stream, b"abcd", lambda: None)

        previews = audio.Previews()
        key = previews.register(self.item(number))
        self.assertEqual(previews.status(key)["status"], "waiting")

        def begin(size):
            if cancel:
                previews.release(key)
                return None
            return 0, size

        with closing(previews), patch.object(audio, "deliver", deliver):
            previews.get(key).send(begin, lambda _: None)
        return previews.status(key)

    def test_playback_requires_a_valid_range_and_complete_non_lobby_wem(self):
        self.assertEqual(self.play(1, cancel=True)["status"], "skipped")
        self.assertEqual(self.play(4)["status"], "skipped")
        key = scope_key(self.args, self.stamp)
        cache.positions.get(key)[2, self.source][1]["lobby"] = "choose"
        self.assertEqual(self.play(2)["status"], "skipped")
        self.assertEqual(self.objects(), [])
        with patch.object(automatic, "store", side_effect=OSError("full")):
            self.assertEqual(self.play(1)["status"], "failed")
        self.assertEqual(self.play(1)["status"], "saved")
        self.assertEqual(self.objects(), [self.full])
        self.server.cache.library_generation = object()
        with patch.object(
            Objects, "read", autospec=True, side_effect=Objects.read
        ) as read:
            self.assertEqual(self.play(1)["status"], "saved")
            self.assertEqual(read.call_count, 1)

    def test_cancel_before_commit_does_not_publish_available_rows(self):
        original = automatic.store

        def interrupt(path, data, check):
            result = original(path, data, check)
            if path.suffix == ".wem":
                self.server.close()
            return result

        with patch.object(automatic, "store", interrupt), self.assertRaises(ValueError):
            self.probe(1, 2)
        (folder,) = Path(paths.layout()["library"]).glob("versions/auto-*")
        self.assertFalse(automatic.has_media(folder))

    def test_probe_and_playback_in_flight_share_one_read(self):
        reading, release, started = Event(), Event(), Event()
        original = Reads._load
        calls = []

        def load(*args):
            calls.append(1)
            reading.set()
            if not release.wait(4):
                raise TimeoutError
            return original(*args)

        def run(fn):
            with self.server.request():
                return fn()

        def listen():
            started.set()
            return media_reads.listen(self.item(1))

        with patch.object(Reads, "_load", load), ThreadPoolExecutor(2) as pool:
            first = pool.submit(run, lambda: self.probe(1))
            try:
                self.assertTrue(reading.wait(3))
                second = pool.submit(run, listen)
                self.assertTrue(started.wait(3))
            finally:
                release.set()
            self.assertEqual(second.result(timeout=4)[0], self.full)
            self.assertEqual(first.result(timeout=4)[0]["retention"]["status"], "saved")
        self.assertEqual(len(calls), 1)
