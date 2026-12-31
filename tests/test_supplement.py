"""从跨组三处同号缩减。仅替换输入资源，验证生成与复核均能拒绝残缺证据。"""

import io
import json
import os
import unittest
from contextlib import ExitStack
from copy import deepcopy
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, patch

from riotmanifest import Chunk, Part, Plan

from lol_audio_unpack.app import Request
from lol_audio_unpack.app.automatic import Originals
from lol_audio_unpack.lookup.events import EventIndex
from lol_audio_unpack.lookup.game_files import GameFiles
from lol_audio_unpack.lookup.hero_media import HeroMedia
from lol_audio_unpack.lookup.media_span import MediaSpan
from lol_audio_unpack.lookup.resources import Client, Clip
from lol_audio_unpack.messages import known_error_code
from lol_audio_unpack.web import browse, cache, cdn_supplement, media_reads
from lol_audio_unpack.web.cdn_media import MediaRead, PlannedMedia
from lol_audio_unpack.web.manifest_input import ManifestInput, unavailable
from lol_audio_unpack.web.manifest_sessions import ManifestStore, check_cancelled
from lol_audio_unpack.web.media_scope import input_stamp
from tools.supplement_proof import build, encode, sha, verify_bytes
from tools.supplement_scan import Inventory


class SupplementTest(unittest.TestCase):
    def setUp(self):
        self.scope = {"alias": "Example", "skin": 1, "locale": "zh_CN"}
        self.sources = ["test.wad/" + name + ".wpk" for name in ("a", "b", "c")]
        first = self.sources[0]
        self.doc = {
            "events": [{"targets": [[42, first]]}],
            "tracks": [{"id": 42, "source": first}],
        }
        self.body = b"RIFF\x08\0\0\0WAVEabcd"
        self.inventory = Inventory(
            {"id": 2, "alias": "Example"},
            [0, 1, 2, 3],
            dict(zip(self.sources, [{0}, {2}, {3}], strict=True)),
            [(42, name, 32, len(self.body)) for name in self.sources],
            {
                (42, name): (32 + 64 * i, self.body)
                for i, name in enumerate(self.sources)
            },
        )

    def generate(self):
        def unique(path):
            i = self.sources.index("test.wad/" + path)
            record = SimpleNamespace(offset=64 * i, size=64, path_hash=i, sha256=i)
            return SimpleNamespace(record=record)

        def plan(ranges):
            ((start, size),) = ranges
            return Plan(1, (Part(0, start, size, 0, Chunk(2**63 + 1, 9, 0, 100, 192)),))

        self.plan = plan
        return build(
            self.scope.copy(),
            self.inventory,
            self.doc,
            SimpleNamespace(unique=unique),
            {"test.wad": SimpleNamespace(plan=plan, hash_type=1)},
            [[42, self.sources[0], len(self.body), sha(self.body)]],
        )

    def test_late_conflict_and_preload(self):
        for data, reason in (
            (self.body[:-1] + b"z", "同号冲突"),
            (self.body[:-1], "预载"),
        ):
            with self.subTest(reason=reason):
                self.inventory.bodies[42, self.sources[-1]] = (160, data)
                with self.assertRaisesRegex(AssertionError, reason):
                    self.generate()

    def test_fixed_digest_and_independent_enumeration(self):
        reference = self.generate()
        rows = reference["media"][0]["candidates"]
        self.assertEqual([r["source"] for r in rows], self.sources)
        self.assertEqual(rows[-1]["parts"], [["8000000000000001", 192, 160, 16]])
        raw = encode(reference)
        verify_bytes(raw, sha(raw), reference)
        with self.assertRaisesRegex(AssertionError, "文件外摘要"):
            verify_bytes(raw, sha(b""), reference)
        for change in ("omit", "chunk", "conflict", "locale", "skin", "unknown"):
            with self.subTest(change=change):
                changed = deepcopy(reference)
                item = changed["media"][0]
                candidates = item["candidates"]
                if change == "omit":
                    candidates.pop()
                elif change == "chunk":
                    candidates[-1]["parts"][0][0] = "8000000000000000"
                elif change == "conflict":
                    candidates[-1]["sha256"] = sha(b"other")
                elif change == "locale":
                    changed["scope"]["locale"] = "en_US"
                elif change == "skin":
                    changed["scope"]["skin"] = 2
                else:
                    item["id"] = 43
                raw = encode(changed)
                with self.assertRaisesRegex(AssertionError, "独立完整枚举"):
                    verify_bytes(raw, sha(raw), reference)

    def test_local_pin_cannot_come_from_the_document(self):
        data = self.generate()
        data["media"][0]["candidates"].pop()
        data["sha256"] = sha(encode(data))
        raw = encode(data).ljust(8401)
        with (
            patch.dict(os.environ, {"LAU_LOCAL_SUPPLEMENT": "proof.json"}),
            patch.object(Path, "is_file", return_value=True),
            patch.object(Path, "open", return_value=io.BytesIO(raw)),
            self.assertLogs(cdn_supplement.__name__, level="WARNING"),
        ):
            self.assertIsNone(cdn_supplement.load_local())

    def test_only_opened_official_pair_and_verified_hero(self):
        data = self.generate()
        game, lcu = "A" * 16, "B" * 16
        data["scope"].update(
            game={"id": game, "sha256": "a" * 64},
            lcu={"id": lcu, "sha256": "b" * 64},
            kind="ordinary",
        )
        proof = cdn_supplement.Supplement(data)
        opened = {
            "locale": "zh_CN",
            "metadata_locale": "zh_CN",
            "entries": [{"group": "champion", "id": "Example", "number": 2}],
        }
        choice = SimpleNamespace(
            game=SimpleNamespace(manifest_id=game, digest="a" * 64),
            lcu=SimpleNamespace(manifest_id=lcu, digest="b" * 64),
        )

        def matches(request):
            return proof.matches(
                SimpleNamespace(key=request.reuse_key, choice=choice), opened
            )

        official = ManifestInput(game, lcu, None)
        self.assertTrue(matches(official))
        for request in (
            ManifestInput(game, None, None),
            ManifestInput(game, b"uploaded", None),
            ManifestInput(b"uploaded", lcu, None),
            ManifestInput(game, lcu, "custom"),
            ManifestInput(game, "C" * 16, None),
        ):
            self.assertFalse(matches(request))
        for part in (choice.game, choice.lcu):
            with patch.object(part, "digest", "c" * 64):
                self.assertFalse(matches(official))
        opened["locale"] = "en_US"
        self.assertFalse(matches(official))
        opened["locale"] = "zh_CN"
        opened["entries"][0]["number"] = 3
        self.assertFalse(matches(official))

    def pool(self, *, enabled=True, tail=None, **options):
        data = self.generate()
        data["scope"]["files"] = {
            "test.wad": {
                "role": "game",
                "path": "test.wad",
                "fileId": "0000000000000001",
                "bytes": "192",
                "hashType": 1,
            }
        }
        file = SimpleNamespace(
            name="test.wad", id=1, size=192, hash_type=1, plan=self.plan
        )
        self.reads = []
        self.prepared = []
        tree = GameFiles(
            "example",
            {},
            [file],
            None,
            prefetch=lambda f, r: self.prepared.append(sorted(r)),
            check_cancelled=check_cancelled,
        )
        if enabled:
            tree.supplement = cdn_supplement.Supplement(data)
        path = tree.root / "Game/test.wad"
        client = Client(self.enterContext(ExitStack()))
        paths = ["a.wpk", "b.wpk", "c.wpk"]

        def entries(name):
            if name in paths:
                i = paths.index(name)
                return [
                    SimpleNamespace(
                        offset=64 * i,
                        size=64,
                        compressed_size=64,
                        path_hash=i,
                        sha256=i,
                        type=0,
                        duplicate=False,
                    )
                ]
            for i in range(4):
                if name.endswith(f"/skin{i}.bin"):
                    return [SimpleNamespace(offset=8 * i + 8, compressed_size=8)]
            return []

        client.files[path] = SimpleNamespace(find_entries=entries, header_size=0)
        client.windows.append(object())

        def unit(_, name):
            self.reads.append(name)
            return {}, [SimpleNamespace(bank_path=paths)]

        def load(name):
            self.reads.append(name)
            return tail if name == "c.wpk" and tail is not None else self.body

        def scan(_, banks, found, allowed, report):
            for name in banks:
                i = paths.index(name)
                loc = {
                    "wad": str(path),
                    "path": name,
                    "source": self.sources[i],
                    "bytes": 16,
                }
                report["sources"].append(loc)
                found.setdefault(42, []).append(
                    Clip(
                        loc,
                        lambda n=name: load(n),
                        32,
                        span=MediaSpan(64 * i + 32, 16, 64 * i),
                    )
                )

        self.enterContext(patch("lol_audio_unpack.lookup.hero_media.read_units", unit))
        self.enterContext(patch("lol_audio_unpack.lookup.hero_media.find_media", scan))
        self.enterContext(patch.object(cdn_supplement, "find_media", scan))
        request = Request(
            client=tree.root,
            champion="Example",
            **({"locale": "zh_CN", "skin_ids": [1]} | options),
        )
        return HeroMedia(request, client, {"sources": []})

    def resolve(self, pool, ids=(42,)):
        return pool.supplement(
            SimpleNamespace(paths=set()), None, ids, {n: set() for n in ids}
        )

    def test_verified_selection_and_changed_payload(self):
        pool = self.pool()
        self.assertFalse(self.resolve(pool))
        self.assertEqual(self.reads, ["a.wpk", "b.wpk", "c.wpk"])
        (clip,) = pool.locations[42]
        self.assertEqual(clip.location["source"], self.sources[0])
        self.assertEqual(clip.read(), self.body)
        # 位置缓存重开后，即使收到与目标等长的旧缓冲也不能发布。
        read = MediaRead(PlannedMedia(None, clip.span, (), b""), self.body[:-1] + b"!")
        with self.assertRaises(ValueError) as caught:
            read.read(pool.client)
        self.assertEqual(known_error_code(caught.exception), "original_source_changed")
        self.assertEqual(self.resolve(pool, (43,)), [43])
        self.assertTrue(any(p.endswith(".bin") for p in self.reads))

    def test_mismatch_rechecks_all_skins(self):
        for changes in (
            {"skin_ids": [2]},
            {"skin_ids": [1, 2]},
            {"locale": "en_US"},
            {"category": "voice"},
        ):
            with self.subTest(**changes):
                pool = self.pool(**changes)
                self.assertFalse(self.resolve(pool))
                self.assertTrue(any(p.endswith(".bin") for p in self.reads))
        # 相同的声明和内容不能把普通目录变成已打开的清单来源。
        pool = self.pool()
        pool.options.client = Path.cwd()
        self.assertFalse(self.resolve(pool))
        self.assertTrue(any(p.endswith(".bin") for p in self.reads))
        pool = self.pool()
        pool.options.client.tree.files["Game/test.wad"].id = 9
        self.assertFalse(self.resolve(pool))
        self.assertTrue(any(p.endswith(".bin") for p in self.reads))
        pool = self.pool(tail=self.body[:-1] + b"!")
        self.assertEqual(self.resolve(pool), [42])
        self.assertNotIn(42, pool.locations)
        self.assertEqual(self.reads.count("c.wpk"), 2)
        self.assertTrue(any(p.endswith(".bin") for p in self.reads))

    def test_current_group_wins_and_uncovered_ids_force_full_scan(self):
        pool = self.pool()
        pool.inventory[42] = [
            Clip(
                {
                    "path": "local.wpk",
                    "wad": "test.wad",
                    "source": "test.wad/local.wpk",
                    "bytes": 16,
                },
                lambda: self.body,
            )
        ]
        allowed = {42: set()}
        pool.scanned.add("local.wpk")
        self.assertFalse(
            pool.supplement(SimpleNamespace(paths={"local.wpk"}), None, (42,), allowed)
        )
        self.assertEqual(allowed[42], {"local.wpk"})
        self.assertFalse(self.reads)
        pool = self.pool()
        self.assertEqual(self.resolve(pool, (42, 43)), [43])
        self.assertTrue(any(p.endswith(".bin") for p in self.reads))

    def test_full_scan_prepares_only_required_ranges(self):
        pool = self.pool(enabled=False)
        self.assertFalse(self.resolve(pool))
        self.assertEqual(
            self.prepared,
            [
                [(8, 8), (24, 8), (32, 8)],
                [(0, 1), (64, 1), (128, 1)],
                [(32, 16), (96, 16), (160, 16)],
            ],
        )
        self.assertEqual(len(self.reads), 6)
        self.assertFalse(self.resolve(pool))
        self.assertEqual(len(self.reads), 6)
        self.assertEqual(len(self.prepared), 3)

    def test_full_scan_protects_delivery_from_an_old_registration(self):
        for enabled in (False, True):
            with self.subTest(enabled=enabled):
                pool = self.pool(enabled=enabled, media=True)
                # 第二个编号不在证据中，必须全查。第一项仍有三份同内容原件。
                self.assertEqual(self.resolve(pool, (42, 43)), [43])
                (clip,) = pool.locations[42]
                self.assertEqual(clip.span.expected, sha(self.body))
                registration = Mock(name="example", skins=[1], full=True, inputs={})
                stale = {"bytes": len(self.body), "sha256": sha(self.body[:-1] + b"!")}
                registration.db.execute.return_value.fetchone.return_value = (
                    json.dumps(stale),
                    None,
                )
                with self.assertRaises(ValueError) as conflict:
                    Originals._prepare(registration, 42, clip, Mock(), Mock(), {})
                self.assertEqual(
                    known_error_code(conflict.exception), "original_source_changed"
                )
                with self.assertRaises(ValueError) as caught:
                    clip.span.checked(self.body[:-1] + b"!")
                self.assertEqual(
                    known_error_code(caught.exception), "original_source_changed"
                )

    def test_registered_preview_cannot_skip_full_scan_identity(self):
        pool = self.pool(enabled=False, media=True)
        self.assertFalse(self.resolve(pool))
        (clip,) = pool.locations[42]
        pair = (42, self.sources[0])
        wrong = self.body[:-1] + b"!"
        old = Clip(dict(clip.location, sha256=sha(wrong)), lambda: wrong)
        scope = media_reads.scope_key(pool.options, "same")
        for cached in (True, False):
            with (
                self.subTest(cached=cached),
                patch.object(cache, "positions", cache.Recent(2)),
                patch.object(cache, "probes", cache.Recent(2)),
                patch.object(
                    media_reads, "_registered", return_value=(None, {pair: old})
                ),
                patch.object(
                    media_reads, "_selection", return_value=({pair: clip}, {}, None)
                ),
            ):
                if cached:
                    cache.positions.put(
                        scope, {pair: (None, clip.location, clip.offset, clip.span)}
                    )
                with media_reads._audio(
                    pool.options, {"client": pool.client}, "same", [pair], save=False
                ) as read:
                    self.assertEqual(read(*pair)[0], self.body)

    def test_known_stamp_retries_failed_media_even_without_event_rows(self):
        pool = self.pool(enabled=False, media=True)
        unit = SimpleNamespace(
            category="SFX",
            bank_path=[],
            events=[SimpleNamespace(string="Play", hash=9)],
        )

        def query(args, client, result, catalog, *, event_indexes):
            index = EventIndex(client, [unit])
            event_indexes.append(index)
            if lookup.call_count == 1:
                with patch.object(index, "resolve", side_effect=unavailable()):
                    return {}, list(index.relations([unit], {}))
            return {}, [({"missing_media": [43], "unresolved_events": [7]}, {})]

        def events(*args):
            links = args[-2]
            return [row for row, _ in links], links

        for combined in (False, True):
            scope = {"locale": "zh_CN", "with_events": combined}
            with (
                self.subTest(combined=combined),
                patch.object(browse, "game_request", return_value=pool.options),
                patch.object(browse, "scope_stamp", return_value="same"),
                patch.object(browse, "name_stamps", return_value=()),
                patch.object(browse, "read_units", return_value=({}, [])),
                patch.object(browse, "_mark_origins"),
                patch.object(browse, "_events", side_effect=events),
                patch.object(browse, "query", side_effect=query) as lookup,
                patch.object(cache, "directories", cache.Recent(4)),
                patch.object(cache, "positions", cache.Recent(4)),
                patch.object(
                    cache, "relations", cache.Recent(4, weight=lambda links: 1)
                ),
            ):
                first = json.loads(browse.directory_response(scope))
                self.assertFalse(first["warnings"])
                refresh = dict(scope, known_stamp=first["stamp"])
                recovered = json.loads(browse.directory_response(refresh))
                self.assertIn("tracks", recovered)
                self.assertEqual(lookup.call_count, 2)
                self.assertEqual(
                    json.loads(browse.directory_response(refresh)),
                    {"stamp": first["stamp"]},
                )
                self.assertEqual(lookup.call_count, 2)

    def test_failed_prefetch_preserves_earlier_independent_position(self):
        def unavailable_read():
            raise unavailable()

        pool = self.pool(enabled=False)
        paths = {"a.wpk", "b.wpk", "c.wpk"}
        pool._scan(paths)
        first = pool.inventory[42][0]
        pool.inventory[41] = [Clip(first.location.copy(), lambda: self.body)]
        pool.inventory[42][-1].load = unavailable_read
        allowed = {41: set(), 42: set()}
        with (
            patch.object(
                pool.options.client.tree, "prefetch", side_effect=unavailable()
            ),
            self.assertRaises(ValueError) as caught,
        ):
            pool.supplement(SimpleNamespace(paths=paths), [1], [41, 42], allowed)
        self.assertEqual(known_error_code(caught.exception), "unavailable")
        self.assertEqual(allowed, {41: {"a.wpk"}, 42: set()})
        self.assertEqual(pool.locations[41][0].read(), self.body)
        self.assertNotIn(42, pool.locations)
        self.assertEqual(self.reads, ["a.wpk", "b.wpk"])

    def test_current_source_mismatch_invalidates_only_this_selection(self):
        pool = self.pool()
        self.assertFalse(self.resolve(pool))
        client, request = pool.client, pool.options
        previous = input_stamp(client, request)
        other = Request(
            client=request.client, champion="Example", locale="zh_CN", skin_ids=[2]
        )
        unaffected = input_stamp(client, other)
        (clip,) = pool.locations[42]
        read = MediaRead(PlannedMedia(None, clip.span, (), b""), single_read=True)
        with (
            patch.object(PlannedMedia, "resident", return_value=self.body[:-1] + b"!"),
            patch("lol_audio_unpack.lookup.query.query", return_value=({}, ())) as full,
            self.assertRaises(ValueError) as caught,
        ):
            read.read(client)
        self.assertEqual(known_error_code(caught.exception), "source_changed")
        full.assert_called_once()
        self.assertIsNone(full.call_args.args[0].client.tree.supplement)
        self.assertNotEqual(input_stamp(client, request), previous)
        self.assertEqual(input_stamp(client, other), unaffected)

    def test_failed_full_scan_is_not_replanned_for_every_event(self):
        pool = self.pool(enabled=False)
        with patch(
            "lol_audio_unpack.lookup.hero_media.read_units",
            side_effect=unavailable("GAME"),
        ) as read:
            for _ in range(3):
                with self.assertRaises(ValueError) as caught:
                    self.resolve(pool)
                self.assertEqual(known_error_code(caught.exception), "unavailable")
                self.assertEqual(caught.exception.error_params["role"], "GAME")
            self.assertEqual(read.call_count, 1)
            self.assertEqual(len(self.prepared), 1)
        self.assertFalse(self.resolve(self.pool(enabled=False)))

    def test_unavailable_candidate_is_not_prepared_again_in_same_query(self):
        pool = self.pool(enabled=False)
        pool._scan(["a.wpk", "b.wpk", "c.wpk"])
        with patch.object(
            pool.inventory[42][1], "load", side_effect=unavailable()
        ) as broken:
            for _ in range(3):
                with self.assertRaises(ValueError) as caught:
                    self.resolve(pool)
                self.assertEqual(known_error_code(caught.exception), "unavailable")
                self.assertNotIn(42, pool.locations)
            self.assertEqual(broken.call_count, 1)
            self.assertEqual(len(self.prepared), 2)
        self.assertFalse(self.resolve(self.pool(enabled=False)))

    def test_refresh_rechecks_conflict_after_original_is_restored(self):
        changed = self.pool(media=True)

        def conflict(clip):
            return (
                self.body[:-1] + b"!" if clip.location["path"] == "c.wpk" else self.body
            )

        # 只替换目录外层，保留补查、冲突判断和已知凭据的真实分支。
        def directory(*args, **kwargs):
            pool = HeroMedia(changed.options, changed.client, {"sources": []})
            self.resolve(pool)
            return {
                "stamp": "same",
                "warnings": [],
                "tracks": [{"id": n} for n in pool.locations],
            }

        with (
            patch.object(browse, "game_request", return_value=changed.options),
            patch.object(browse, "scope_stamp", return_value="same"),
            patch.object(browse, "browse", side_effect=directory) as lookup,
            patch.object(cache, "directories", cache.Recent(4)),
        ):
            with patch.object(Clip, "read", conflict):
                self.assertEqual(
                    json.loads(browse.directory_response({}))["tracks"], []
                )
            self.assertFalse(cache.directories.keys())
            refresh = {"known_stamp": "same"}
            self.assertEqual(
                json.loads(browse.directory_response(refresh))["tracks"], [{"id": 42}]
            )
            self.assertEqual(
                json.loads(browse.directory_response(refresh)), {"stamp": "same"}
            )
            self.assertEqual(lookup.call_count, 2)

    def test_full_recheck_must_return_original_position_and_content(self):
        for change in ("none", "path", "bytes", "start"):
            with self.subTest(change=change):
                pool = self.pool()
                self.assertFalse(self.resolve(pool))
                (clip,) = pool.locations[42]
                span = clip.span
                loc = clip.location.copy()
                if change == "path":
                    loc["source"] = self.sources[1]
                original = self.body if change != "bytes" else self.body[:-1] + b"!"
                plain = Clip(
                    loc,
                    lambda body=original: body,
                    clip.offset,
                    span=MediaSpan(
                        span.start + (change == "start"), span.length, span.container
                    ),
                )
                read = MediaRead(PlannedMedia(None, span, (), b""), single_read=True)
                with (
                    patch.object(
                        PlannedMedia, "resident", return_value=self.body[:-1] + b"!"
                    ),
                    patch(
                        "lol_audio_unpack.lookup.query.query",
                        return_value=({42: [plain]}, ()),
                    ) as full,
                ):
                    if change == "none":
                        self.assertEqual(read.read(pool.client), self.body)
                    else:
                        with self.assertRaises(ValueError) as caught:
                            read.read(pool.client)
                        self.assertEqual(
                            known_error_code(caught.exception), "source_changed"
                        )
                    full.assert_called_once()

    def test_cancelled_or_closed_does_not_start_fallback(self):
        pool = self.pool()
        store = ManifestStore()
        with store.request() as owner:
            owner.cancelled = Event()
            owner.cancelled.set()
            with self.assertRaises(KeyboardInterrupt):
                self.resolve(pool)
            self.assertFalse(self.reads)
            owner.cancelled.clear()
            store.close()
            with self.assertRaises(ValueError):
                self.resolve(self.pool())
        self.assertFalse(self.reads)

    def test_revoked_reader_stops_event_iteration_after_read_error(self):
        unit = SimpleNamespace(
            category="voice",
            bank_path=["voice_events.bnk"],
            events=[SimpleNamespace(string=str(i), hash=i) for i in (1, 2)],
        )
        client = self.pool().client
        index = EventIndex(client, [unit])
        store = ManifestStore()
        with (
            store.request(),
            patch.object(index, "resolve", side_effect=EOFError) as attempt,
        ):
            rows = list(index.relations([unit], {}))
            self.assertEqual([row["status"] for row, _ in rows], ["failed", "failed"])
            attempt.reset_mock()
            store.close()
            with self.assertRaises(ValueError):
                list(index.relations([unit], {}))
            self.assertEqual(attempt.call_count, 1)
