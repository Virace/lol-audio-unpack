"""相邻片共享下载，不共享单片故障。取消只停止该读者的后续准备。"""

import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock, patch

from riotmanifest import Chunk, ManifestError

from lol_audio_unpack.app import Request
from lol_audio_unpack.web import cache, cdn_media, media_reads
from lol_audio_unpack.web.cdn_ranges import RangeReaders
from lol_audio_unpack.web.manifest_input import unavailable
from lol_audio_unpack.web.manifest_sessions import ManifestStore


class ReadFailures(unittest.TestCase):
    def setUp(self):
        self.readers = RangeReaders()
        self.failures = {}
        self.manifest = SimpleNamespace(
            chunk_locations=lambda n: [Chunk(n, 9, n * 50, 50, 100)]
        )

    def waiting(self, numbers, check=lambda: None, close=lambda: None):
        return self.readers.waiting(
            self.manifest, set(numbers), check, self.failures, close
        )

    def test_failed_merged_fetch_keeps_subranges_and_bounds_retries(self):
        with self.assertRaises(ManifestError), self.waiting([1, 2, 3]):
            raise ManifestError(
                "source_error",
                "fetch",
                chunk_id=1,
                bundle_id=9,
                compressed_offset=50,
                compressed_length=100,
            )
        with self.assertRaises(ManifestError), self.waiting([1, 2]):
            self.fail("同一次读取不能重复发送已失败的合并请求")
        with self.waiting([1, 3]):
            pass
        with self.assertRaises(ManifestError), self.waiting([2]):
            raise ManifestError(
                "source_error",
                "fetch",
                chunk_id=2,
                bundle_id=9,
                compressed_offset=100,
                compressed_length=50,
            )
        with self.assertRaises(ManifestError), self.waiting([2]):
            self.fail("同一片已确认失败")
        with self.waiting([1]):
            pass
        self.failures = {}
        with self.waiting([1, 2]):
            pass

    def test_integrity_failure_and_shared_reader_disconnect(self):
        with self.assertRaises(ManifestError), self.waiting([1, 2]):
            raise ManifestError(
                "decompression_failed",
                "decompress",
                chunk_id=2,
                bundle_id=9,
                compressed_offset=50,
                compressed_length=100,
            )
        with self.assertRaises(ManifestError), self.waiting([2]):
            self.fail("坏片不应在本任务重取")
        closed = Mock()
        gone = Mock(side_effect=unavailable())
        fetch = Mock(side_effect=lambda check: (check(), b"body")[1])
        with self.waiting([1], gone, closed):
            with self.waiting([1]):
                self.assertEqual(self.readers.read(9, 50, 50, fetch), b"body")
            closed.assert_called_once()
            with self.assertRaises(InterruptedError):
                self.readers.read(9, 50, 50, fetch)
        self.assertFalse(self.readers.waiters)

    def test_probe_disconnect_stops_before_next_read_and_publication(self):
        store = ManifestStore()
        items = [{"id": n, "source": "a.wpk"} for n in (1, 2, 3)]
        data = {"scope": {}, "stamp": "probe", "items": items}
        args = Request(client=None)

        def load(n, source):
            if n == 2:
                store.close()
                raise unavailable()
            return b"one", {}, None

        read = Mock(side_effect=load)
        with (
            store.request(),
            patch.object(media_reads, "checked_request", return_value=args),
            patch.object(media_reads, "prepare", return_value=args),
            patch.object(media_reads, "_audio", return_value=nullcontext(read)),
            patch.object(media_reads, "_probe_info", return_value={"rate": 44100}),
            patch.object(media_reads, "_probe_error", return_value={"error": "lost"}),
            patch.object(cache, "parameters", cache.Recent(16)) as parameters,
        ):
            with self.assertRaises(ValueError):
                media_reads.parameters(data)
            self.assertEqual(read.call_count, 2)
            self.assertFalse(parameters.keys())

    def test_disconnected_media_prefetch_does_not_open_next_archive(self):
        store = ManifestStore()
        reads = [
            SimpleNamespace(data=None, plan=SimpleNamespace(file=name))
            for name in ("first", "first", "second", "second")
        ]

        def disconnected(*args, **kwargs):
            store.close()
            raise unavailable()

        source = SimpleNamespace(media=disconnected)
        with (
            store.request(),
            patch.object(
                cdn_media, "open_file", return_value=nullcontext(source)
            ) as opened,
            self.assertRaises(ValueError),
        ):
            cdn_media._prefetch(reads)
        opened.assert_called_once_with("first")
