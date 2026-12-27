"""验证播放引用和原件归属。容器解析由真实清单验证，这里从已解析的声明开始。"""

import unittest
from contextlib import ExitStack, nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from lol_audio_unpack.app import Request
from lol_audio_unpack.lookup.events import EventIndex
from lol_audio_unpack.lookup.hero_media import HeroMedia, grouped_media
from lol_audio_unpack.lookup.media_span import MediaSpan
from lol_audio_unpack.lookup.query import select
from lol_audio_unpack.lookup.resources import Client, Clip
from lol_audio_unpack.messages import known_error_code
from lol_audio_unpack.web.cdn_cache import Piece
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
    def test_backfill_requires_complete_matching_pieces(self):
        # 从旧库重建原件索引时，移位片可以复用，同长冲突、缺片和预载前缀不能登记。
        body = b"RIFF\x08\0\0\0WAVEdata"
        file = Mock(name="archive")
        file.name = "Urgot.wad.client"
        file.size = 64
        file.hash_type = 1
        parts = [
            SimpleNamespace(
                request=0,
                output=i * 8,
                offset=2,
                length=8,
                chunk=SimpleNamespace(id=i, size=10),
            )
            for i in range(2)
        ]
        file.plan.return_value = SimpleNamespace(hash_type=1, parts=parts)
        cache = Mock()
        cache.recent.get.return_value = None
        cache.index.lookup.return_value = {}
        game = SimpleNamespace(
            archives=[file],
            manifest=SimpleNamespace(range_source=SimpleNamespace(cache=cache)),
        )
        ranges = MediaRanges(SimpleNamespace(game=game, identity="source"))
        target = clip("Base", body)
        target.location["wad"] = "source/Game/Urgot.wad.client"
        target.span = MediaSpan(16, len(body), 0)
        for data, second, expected in [
            (body, body[8:], True),
            (body, b"WAVEoops", False),
            (body, None, False),
            (body.replace(b"\x08", b"\x10"), body[8:], False),
        ]:
            with self.subTest(data=data, second=second):
                cache.index.publish.reset_mock()
                pieces = iter([data[:8], second])

                def get(keys, pieces=pieces, **kwargs):
                    part = next(pieces)
                    return {keys[0]: Piece(b"--" + part)} if part else {}

                cache.chunks.get.side_effect = get
                with patch(
                    "lol_audio_unpack.web.cdn_media.reading_chunks",
                    return_value=nullcontext(),
                ):
                    ranges.backfill([(target, "a" * 64, data)])
                self.assertEqual(cache.index.publish.called, expected)
