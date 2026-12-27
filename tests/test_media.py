"""验证播放引用和原件归属。容器解析由真实清单验证，这里从已解析的声明开始。"""

import sqlite3
import unittest
from contextlib import ExitStack, closing, nullcontext
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from riotmanifest import Chunk, Part, Plan

from lol_audio_unpack.app import Request
from lol_audio_unpack.app.library import Objects
from lol_audio_unpack.lookup.events import EventIndex
from lol_audio_unpack.lookup.hero_media import HeroMedia, grouped_media
from lol_audio_unpack.lookup.media_span import MediaSpan
from lol_audio_unpack.lookup.query import select
from lol_audio_unpack.lookup.resources import Client, Clip
from lol_audio_unpack.messages import known_error_code
from lol_audio_unpack.web.cdn_cache import CdnCache, Piece
from lol_audio_unpack.web.cdn_files import _key
from lol_audio_unpack.web.cdn_index import locator
from lol_audio_unpack.web.cdn_media import MediaRanges

SFX = 16526306
VO = 46459726


def clip(path, body):
    location = {
        "wad": "Urgot.wad.client",
        "path": path,
        "source": f"Urgot.wad.client/{path}",
        "bytes": len(body),
    }
    return Clip(location, lambda: body)


def playback(*numbers):
    # 缩减初遇阿狸事件。播放图给出两个目标，原组只含配音。
    result = SimpleNamespace(
        status="complete",
        actions=[],
        missing_banks=[],
        media_ids=numbers,
        media_sources=[
            SimpleNamespace(media_id=n, bank="voice_events.bnk") for n in numbers
        ],
        bank="voice_events.bnk",
        missing_ids=[],
        empty_ids=[],
        unsupported_ids=[],
        ambiguous_banks=[],
    )
    return SimpleNamespace(
        play=result,
        resolution=result,
        nested_events=[],
        unresolved_events=[],
        control_only=False,
    )


class MediaTests(unittest.TestCase):
    def directory(self, copies):
        options = Request(
            client=Path.cwd(), champion="Urgot", skin_ids=[23], audit=True
        )
        unit = SimpleNamespace(
            category="Urgot_Base_VO",
            bank_path=["voice_events.bnk", "voice.wpk"],
            events=[
                SimpleNamespace(
                    string="Play_vo_Urgot_FirstEncounter3DAhri", hash=3146034146
                )
            ],
        )
        bank = SimpleNamespace(resolve_playback=lambda *a, **kw: playback(VO, SFX))

        def scan(client, paths, found, allowed, result):
            if "voice.wpk" in paths:
                found[VO] = [clip("voice.wpk", b"voice")]
            for name, data in copies:
                if name in paths:
                    found.setdefault(SFX, []).append(clip(name, data))

        client = Client(self.enterContext(ExitStack()))
        pool = HeroMedia(
            options,
            client,
            {},
            references={
                i: [(None, None, None, path)]
                for i, path in enumerate(["Base", "Skin09", "Skin15"])
            },
        )
        with (
            patch.object(EventIndex, "load", return_value=({}, bank)),
            patch("lol_audio_unpack.lookup.hero_media.find_media", scan),
        ):
            locations, rows = grouped_media(pool, [([23], [unit])])
            ((event, allowed),) = rows
        self.assertEqual(event["skins"], [23])
        self.assertEqual(select(locations, VO, None).read(), b"voice")
        return locations, event, allowed

    def test_shared_reference_requires_equivalent_originals(self):
        locations, event, allowed = self.directory(
            [("Skin15", b"same"), ("Base", b"same"), ("Skin09", b"same")]
        )
        self.assertNotIn("missing_media", event)
        self.assertIn("Base", allowed[SFX])
        self.assertEqual(
            select(locations, SFX, "Urgot.wad.client/Base").read(), b"same"
        )
        for sources in (
            [],
            [("Base", b"same"), ("Skin15", b"diff")],
            [("Base", b"same"), ("Skin09", b"same"), ("Skin15", b"diff")],
            [("Base", b"same"), ("Base", b"same")],
            [("Base", b"same"), ("Skin09", b"")],
        ):
            with self.subTest(sources=sources):
                locations, event, allowed = self.directory(sources)
                self.assertEqual(event.get("missing_media"), [SFX], event)
                self.assertNotIn(SFX, locations)
                self.assertFalse(allowed[SFX] & {"Base", "Skin09", "Skin15"})

    def test_explicit_source_and_duplicate(self):
        pair = [clip("Base", b"first"), clip("Skin09", b"other")]
        locations = {SFX: pair}
        chosen = "Urgot.wad.client/Skin09"
        self.assertEqual(select(locations, SFX, chosen).read(), b"other")
        for source, code in [
            (None, "media_source_required"),
            ("unknown", "media_source_unavailable"),
            (chosen, "media_source_duplicate"),
        ]:
            with self.subTest(source=source):
                if source == chosen:
                    pair.append(clip("Skin09", b"other"))
                with self.assertRaises(ValueError) as caught:
                    select(locations, SFX, source)
                self.assertEqual(known_error_code(caught.exception), code)


class VoiceTests(unittest.TestCase):
    def test_declared_and_localized_paths(self):
        declared = "ASSETS/Sounds/Wwise2016/VO/en_US/Characters/Yasuo/Skins/Base/Yasuo_Base_VO_audio.wpk"
        localized = declared.replace("en_US", "zh_CN")
        selected = Path("Yasuo.zh_CN.wad.client")
        main = Path("Yasuo.wad.client")
        client = Client(self.enterContext(ExitStack()))
        client.voice_pack = "zh_CN", selected
        entries = {selected: {localized}, main: set()}
        for file, names in entries.items():
            client.files[file] = SimpleNamespace(
                find_entries=lambda path, names=names: [path] if path in names else []
            )
        self.assertEqual(client.voice_path(declared), localized)
        for file in (selected, main):
            with self.subTest(conflict=file):
                entries[file].add(declared)
                with self.assertRaises(ValueError) as caught:
                    client.voice_path(declared)
                self.assertEqual(
                    known_error_code(caught.exception), "wad_entry_ambiguous"
                )
                entries[file].clear()
                entries[selected].add(localized)
        entries[selected].clear()
        entries[main].add(localized)
        with self.assertRaises(FileNotFoundError):
            client.unique(client.voice_path(declared))
        entries[selected].add(declared)
        self.assertEqual(client.voice_path(declared), declared)


class IndexTests(unittest.TestCase):
    body = b"RIFF\x08\0\0\0WAVEdata"

    def setUp(self):
        # 真实索引在内存 SQLite 上读写，不访问用户的缓存和媒体库。
        self.cache = CdnCache()
        db = self.enterContext(closing(sqlite3.connect(":memory:")))
        for sql in self.cache.index.schema:
            db.execute(sql)
        self.enterContext(patch.object(self.cache.index, "_database", return_value=db))
        self.enterContext(
            patch(
                "lol_audio_unpack.web.cdn_media.reading_chunks",
                return_value=nullcontext(),
            )
        )
        self.enterContext(patch.object(self.cache.chunks, "get", return_value={}))
        self.parts = (
            Part(0, 2, 8, 0, Chunk(11, 1, 0, 8, 10)),
            Part(0, 0, 8, 8, Chunk(12, 1, 8, 8, 10)),
        )
        self.cache.recent.put(
            _key(1, self.parts[0].chunk), Piece(b"--" + self.body[:8])
        )
        self.key = locator(1, self.parts, len(self.body))
        self.digest = sha256(self.body).hexdigest()

    def source(self, version, start, parts):
        file = Mock()
        file.name = "Urgot.wad.client"
        file.size = 64
        file.hash_type = 1

        def plan(ranges):
            self.assertEqual(ranges, [(start, len(self.body))])
            return Plan(1, parts)

        file.plan.side_effect = plan
        game = SimpleNamespace(
            archives=[file],
            manifest=SimpleNamespace(range_source=SimpleNamespace(cache=self.cache)),
        )
        ranges = MediaRanges(SimpleNamespace(game=game, identity=version))
        target = clip("Base", self.body)
        target.location["wad"] = f"{version}/Game/Urgot.wad.client"
        target.span = MediaSpan(start, len(self.body), 0)
        return ranges, target

    def test_backfill_requires_complete_matching_pieces(self):
        ranges, target = self.source("old", 16, self.parts)
        key = _key(1, self.parts[1].chunk)
        for data, second in [
            (self.body, None),
            (self.body, b"WAVEoops"),
            (self.body.replace(b"\x08", b"\x10"), self.body[8:]),
        ]:
            with self.subTest(data=data, second=second):
                if second is not None:
                    self.cache.recent.put(key, Piece(second + b"--"))
                ranges.backfill([(target, sha256(data).hexdigest(), data)])
                self.assertEqual(self.cache.index.lookup({(self.key, len(data))}), {})

    def test_reuse_after_move_checks_range_and_original(self):
        ranges, target = self.source("old", 16, self.parts)
        self.cache.recent.put(
            _key(1, self.parts[1].chunk), Piece(self.body[8:] + b"--")
        )
        ranges.backfill([(target, self.digest, self.body)])
        self.assertEqual(
            self.cache.index.lookup({(self.key, len(self.body))}),
            {self.key: self.digest},
        )

        # WAD 中绝对位置和包内压缩偏移改变，逻辑片和片内范围不变。
        first, last = self.parts
        moved = last._replace(chunk=last.chunk._replace(bundle_id=2, offset=40))
        original = Mock(spec=Path)
        original.stat.return_value.st_size = len(self.body)
        original.read_bytes.return_value = self.body

        def candidate(digest, *, lobby=False):
            self.assertEqual(digest, self.digest)
            self.assertFalse(lobby)
            return original

        with patch.object(Objects, "path", side_effect=candidate):

            def reuse(second):
                current, selected = self.source("new", 32, (first, second))
                return current.prepare([(0, selected)], root=Path.cwd())[0]

            current, _ = self.source("new", 32, (first, moved))
            # 旧位置未在本次来源登记，不能仅凭同名 WAD 借用。
            self.assertEqual(current.prepare([(0, target)], root=Path.cwd()), {})
            hit = reuse(moved)
            self.assertEqual((hit.digest, hit.data), (self.digest, self.body))
            for other in (
                moved._replace(chunk=moved.chunk._replace(id=13)),
                moved._replace(offset=1),
            ):
                with self.subTest(part=other):
                    miss = reuse(other)
                    self.assertEqual((miss.digest, miss.data), (None, None))
            original.read_bytes.return_value = self.body[:-1] + b"!"
            damaged = reuse(moved)
            self.assertEqual((damaged.digest, damaged.data), (None, None))
