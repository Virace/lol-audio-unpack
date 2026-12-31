"""独立验证跨会话成品命中、局部失效和公共故障。解码替身只计工作量和比对结果。"""

import errno
import os
import sqlite3
import unittest
from contextlib import ExitStack, closing, nullcontext
from functools import partial
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from lol_audio_unpack.app import (
    Request,
    automatic,
    export,
    export_cache,
    file_jobs,
    library,
    paths,
    products,
    report,
    reuse,
)
from lol_audio_unpack.app.run import run_prepared
from lol_audio_unpack.lookup.resources import Client, Clip
from lol_audio_unpack.messages import error


class ExportReuseTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, LAU_CONFIG_DIR=str(base / "config")))
        self.enterContext(
            patch.object(paths, "default_root", return_value=base / "output")
        )
        self.root = base / "clips"
        self.wad = base / "client/Game/sample.wad"
        self.wad.parent.mkdir(parents=True)
        self.wad.write_bytes(b"source")
        self.locations = {}
        self.add_clip(7, b"first")
        self.decode = self.enterContext(
            patch.object(products, "deliver", side_effect=self.convert)
        )
        self.read = self.enterContext(
            patch.object(
                library.Objects, "read", autospec=True, side_effect=library.Objects.read
            )
        )
        self.pool = Mock()
        self.pool.for_target.return_value = None

    def add_clip(self, number, data):
        location = {
            "wad": str(self.wad),
            "path": "media.wpk",
            "source": "sample.wad/media.wpk",
            "bytes": len(data),
        }
        self.locations[number] = [Clip(location, Mock(return_value=data))]

    @staticmethod
    def convert(data, options, result, elapsed, check, *, wav_buffer):
        # 首字节模拟不影响解码结果的容器差异。
        check()
        wav_buffer.write(options.sample_format.encode() + data[1:])
        result.update(frames=len(data) - 1, pcm={"format": options.sample_format})

    def save(self, *, fmt="both", web=None, relations=(), **kwargs):
        self.read.reset_mock()
        self.decode.reset_mock()
        self.pool.reset_mock()
        options = Request(
            client=self.wad.parents[1],
            map=11,
            media=True,
            locale="zh_CN",
            unified=web is None,
            keep_ogg=True,
            export=self.root,
            format=fmt,
            **kwargs,
        )
        result = self.result = {
            "status": "ok",
            "locale": "zh_CN",
            "versions": {"code": "16.24"},
        }
        with ExitStack() as stack:
            client = Client(stack)
            client.track(self.wad)
            export.export_files(
                options,
                client,
                self.locations,
                result,
                lambda: 0,
                None,
                relations=relations,
                names=SimpleNamespace(loaded={}),
                products=web,
                decoders=self.pool,
            )
        return result

    def test_skip_before_read_and_decode_then_repair_only_missing_wave(self):
        self.add_clip(8, b"second")
        first = self.save()
        self.assertEqual(first["batch"]["written"], 4)
        self.assertEqual(self.decode.call_count, 2)
        self.pool.for_target.assert_called_once_with(2)
        with (
            patch.object(export_cache, "_initialize", side_effect=AssertionError),
            patch.object(reuse, "file_digest", side_effect=AssertionError),
        ):
            warm = self.save(sample_format="pcm16")
        self.assertEqual(warm["batch"]["reused"], 4)
        self.read.assert_not_called()
        self.decode.assert_not_called()
        self.pool.for_target.assert_not_called()
        wave = self.root / "7.wav"
        wave.rename(self.root / "saved")
        self.assertEqual(self.save()["batch"]["written"], 1)
        self.assertEqual(wave.read_bytes(), b"pcm16irst")
        self.read.assert_called_once()
        self.decode.assert_called_once()
        self.pool.for_target.assert_called_once_with(1)
        changed = self.save(sample_format="pcm24")
        self.assertEqual(changed["batch"]["reused"], 2)
        self.assertEqual(
            [e["error_code"] for e in changed["export_errors"]],
            ["wav_content_conflict"] * 2,
        )

    def test_changed_stamp_rechecks_only_that_side_and_preserves_edits(self):
        self.save()
        wave = self.root / "7.wav"
        before = wave.stat()
        os.utime(wave, ns=(before.st_atime_ns, before.st_mtime_ns + 2000000000))
        with patch.object(reuse, "file_digest", wraps=reuse.file_digest) as digest:
            self.assertEqual(self.save()["batch"]["reused"], 2)
        self.assertEqual(digest.call_count, 1)
        self.read.assert_not_called()
        self.decode.assert_not_called()
        edited = self.root / "edited"
        edited.write_bytes(b"user-edit")
        before = wave.stat()
        os.utime(edited, ns=(before.st_atime_ns, before.st_mtime_ns))
        edited.replace(wave)
        strict = self.save()
        self.assertEqual(
            strict["export_errors"][0]["error_code"], "wav_content_conflict"
        )
        self.assertEqual(strict["status"], "partial")
        self.decode.assert_not_called()
        automatic_name = self.save(web=products.Products(merge=True))
        alternate = self.root / (
            "7 - " + sha256(b"pcm16irst").hexdigest()[:12] + ".wav"
        )
        self.assertEqual(automatic_name["batch"]["renamed"], 1)
        self.assertEqual(alternate.read_bytes(), b"pcm16irst")
        self.assertEqual(
            self.save(web=products.Products(merge=True))["batch"]["reused"], 2
        )
        self.decode.assert_not_called()
        manual = self.save(web=products.Products(merge=False), filename="7")
        self.assertEqual(
            manual["export_errors"][0]["error_code"], "wav_content_conflict"
        )
        self.assertEqual(wave.read_bytes(), b"user-edit")

    def test_missing_original_and_new_source_allow_identical_bytes_only(self):
        result = self.save()
        objects = Path(result["originals"]["version"]).parents[1] / "objects"
        original = next(objects.rglob("*.wem"))
        load = self.locations[7][0].load
        original.rename(self.root / "held")
        self.assertEqual(self.save()["batch"]["reused"], 2)
        self.assertEqual(load.call_count, 2)
        self.decode.assert_not_called()
        self.wad.write_bytes(b"updated game")
        self.assertEqual(self.save()["batch"]["reused"], 2)
        self.assertEqual(load.call_count, 3)
        self.decode.assert_not_called()
        original.write_bytes(b"wrong")
        os.utime(original, (1, 1))
        damaged = self.save()
        self.assertEqual(damaged["status"], "failed")
        self.assertEqual(
            {e["error_code"] for e in damaged["export_errors"]},
            {"library_object_changed"},
        )
        self.assertEqual(original.read_bytes(), b"wrong")

    def test_event_registration_must_cover_the_current_selection(self):
        def event(name):
            return [({"name": name, "category": "VO"}, {7: ["media.wpk"]})]

        self.save(event="one", relations=event("one"))
        self.save(event="one", relations=event("one"))
        self.read.assert_not_called()
        result = self.save(event="two", relations=event("two"))
        self.read.assert_called_once()
        self.decode.assert_not_called()
        saved = automatic.manifest(Path(result["originals"]["version"]), "map-11")
        self.assertEqual({r["name"] for r in saved["events"]}, {"one", "two"})

    def test_missing_original_needs_the_registered_digest_before_delivery(self):
        first = self.save(fmt="wem")
        objects = Path(first["originals"]["version"]).parents[1] / "objects"
        next(objects.rglob("*.wem")).rename(self.root / "held")
        self.locations[7][0].load.return_value = b"other"
        self.add_clip(8, b"second")
        self.root = self.root.parent / "another"
        result = self.save(fmt="wem")
        self.assertEqual(result["status"], "partial")
        self.assertEqual(
            result["export_errors"][0]["error_code"], "original_content_conflict"
        )
        self.assertFalse((self.root / "7.wem").exists())
        self.assertEqual((self.root / "8.wem").read_bytes(), b"second")

    def test_merged_wave_keeps_both_input_proofs_and_retry_still_reads(self):
        self.add_clip(8, b"zirst")
        cold = self.save(web=products.Products(merge=True))
        self.assertEqual(cold["batch"]["written"], 3)
        self.assertEqual(cold["files"][-1]["file"], "7.wav")
        warm = self.save(web=products.Products(merge=True))
        self.assertEqual(warm["batch"]["merged"], 1)
        self.read.assert_not_called()
        self.decode.assert_not_called()
        (self.root / "7.wav").rename(self.root / "held")
        repaired = self.save(web=products.Products(merge=True))
        self.assertEqual(repaired["batch"]["written"], 1)
        self.assertEqual(repaired["batch"]["merged"], 1)
        self.pool.for_target.assert_called_once_with(1)
        self.read.assert_called_once()
        self.decode.assert_called_once()
        self.save(web=products.Products(merge=True, retry=True))
        self.assertEqual(self.read.call_count, 2)
        self.assertEqual(self.decode.call_count, 2)

    def command(self, *, unified=True, cli=True, **changes):
        def query(args, client, result, catalog):
            client.track(self.wad)
            result.update(locale="zh_CN", versions={"code": "16.24"})
            return self.locations, ()

        args = Request(
            client=self.wad.parents[1],
            map=11,
            locale="zh_CN",
            media=True,
            unified=unified,
            keep_ogg=True,
            export=self.root,
            format="both",
            **changes,
        )
        with (
            patch("lol_audio_unpack.app.target_checks.preflight", return_value=None),
            patch("lol_audio_unpack.app.run.query", side_effect=query),
            patch.object(
                export, "ExportNames", return_value=SimpleNamespace(loaded={})
            ),
        ):
            return run_prepared(args, None, cli=cli)

    def test_command_merges_equal_wave_keeps_both_originals_and_reuses_proof(self):
        # 安妮 1 的两个普攻 WEM 不同，完整 WAV 相同。后提交的来源不能抢占名字。
        self.add_clip(8, b"zirst")
        cold = self.command()
        self.assertEqual(cold["status"], "ok", cold)
        self.assertEqual(cold["positions"], 2)
        self.assertEqual(cold["batch"]["written"], 3)
        self.assertEqual(cold["batch"]["merged"], 1)
        self.assertEqual(
            {p.name: p.read_bytes() for p in self.root.iterdir()},
            {"7.wem": b"first", "8.wem": b"zirst", "7.wav": b"pcm16irst"},
        )
        self.assertEqual(cold["files"][-1]["file"], "7.wav")
        self.assertEqual(cold["originals"]["added"], 2)
        self.read.reset_mock()
        self.decode.reset_mock()
        warm = self.command()
        self.assertEqual(warm["batch"]["reused"], 3)
        self.assertEqual(warm["batch"]["merged"], 1)
        self.read.assert_not_called()
        self.decode.assert_not_called()
        (self.root / "7.wav").write_bytes(b"edited")
        failed = self.command()
        self.assertEqual(failed["status"], "partial")
        self.assertEqual((self.root / "7.wav").read_bytes(), b"edited")
        self.assertFalse(list(self.root.glob("7 - *.wav")))

    def test_event_layout_legacy_and_embedded_deliveries_keep_copies(self):
        self.add_clip(8, b"zirst")
        base = self.root
        for name, flags in (
            ("events", {"group_event": True}),
            ("path", {"unified": False}),
            ("api", {"cli": False}),
        ):
            with self.subTest(name):
                self.root = base / name
                result = self.command(**flags)
                self.assertEqual(result["status"], "ok", result)
                self.assertEqual(result["batch"]["completed"], 4)
                self.assertEqual(
                    sorted(p.name for p in self.root.rglob("*.wav")), ["7.wav", "8.wav"]
                )

    def test_cache_interruption_or_permission_error_does_not_overwrite(self):
        with (
            patch.object(
                export_cache.ExportCache, "store", side_effect=KeyboardInterrupt
            ),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.save()
        wave = self.root / "7.wav"
        stamp = wave.stat().st_mtime_ns
        with patch.object(paths, "cache_dir", side_effect=PermissionError):
            self.assertEqual(self.save()["batch"]["reused"], 2)
            self.decode.assert_called_once()
        self.assertEqual(self.save()["batch"]["reused"], 2)
        self.decode.assert_called_once()
        self.assertEqual(self.save()["batch"]["reused"], 2)
        self.decode.assert_not_called()
        self.assertEqual(wave.stat().st_mtime_ns, stamp)

    def test_both_keeps_the_original_after_decode_failure(self):
        self.decode.side_effect = error("audio_decode_failed", media_id=7)
        result = self.save()
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["export_errors"][0]["stage"], "decode")
        self.assertEqual((self.root / "7.wem").read_bytes(), b"first")
        self.assertFalse((self.root / "7.wav").exists())
        self.decode.side_effect = self.convert
        result = self.save()
        self.assertEqual(result["batch"]["written"], 1)
        self.assertEqual(result["batch"]["reused"], 1)

    def test_recovery_between_original_commit_and_wave_publication(self):
        with (
            patch.object(products, "publish", side_effect=KeyboardInterrupt),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.save(fmt="wav")
        self.assertFalse(list(self.root.iterdir()))
        folder = Path(self.result["originals"]["version"])
        before = automatic.manifest(folder, "map-11")
        self.assertEqual([i["id"] for i in before["items"]], [7])
        recovered = self.save(fmt="wav")
        self.assertEqual(recovered["batch"]["written"], 1)
        self.read.assert_called_once()
        self.assertEqual(automatic.manifest(folder, "map-11"), before)
        self.assertEqual(self.save(fmt="wav")["batch"]["reused"], 1)
        self.decode.assert_not_called()

    def test_hard_link_rejects_a_byte_identical_copy(self):
        self.save(fmt="wem", hardlink=True)
        self.assertEqual(self.save(fmt="wem", hardlink=True)["batch"]["reused"], 1)
        self.read.assert_not_called()
        linked = self.root / "7.wem"
        linked.rename(self.root / "held")
        linked.write_bytes(b"first")
        result = self.save(fmt="wem", hardlink=True)
        self.assertEqual(
            result["export_errors"][0]["error_code"], "hardlink_target_conflict"
        )
        self.assertFalse(linked.samefile(self.root / "held"))

    def test_copy_rejects_library_link_without_overwriting_either_name(self):
        first = self.command(hardlink=True)
        self.assertEqual(first["status"], "ok", first)
        linked = self.root / "7.wem"
        original = next((paths.default_root() / "library/objects").rglob("*.wem"))
        self.assertTrue(linked.samefile(original))
        # CLI 的已有凭据和手填文件名的无缓存交付，都不能把同字节的链接当成独立副本。
        for result in (
            self.command(),
            self.save(
                fmt="wem", filename="7", web=products.Products(merge=True, retry=True)
            ),
        ):
            self.assertEqual(
                result["export_errors"][0]["error_code"], "copy_target_linked"
            )
            self.assertTrue(linked.samefile(original))
            self.assertEqual(original.read_bytes(), b"first")
        self.assertEqual({p.name for p in self.root.iterdir()}, {"7.wem", "7.wav"})

    def test_web_automatic_copy_keeps_old_link_and_reuses_separate_file(self):
        for extension in ("wem", "ogg"):
            with self.subTest(extension):
                self.root = self.root.parent / extension
                if extension == "ogg":
                    self.locations[7][0].location.update(
                        source="sample.wad/lobby.ogg", path="lobby.ogg", lobby="sfx"
                    )
                first = self.save(fmt="wem", hardlink=True)
                self.assertEqual(first["status"], "ok", first)
                linked = self.root / first["files"][0]["file"]
                self.assertEqual(linked.suffix, "." + extension)
                result = self.save(fmt="wem", web=products.Products(merge=True))
                self.assertEqual(result["batch"]["renamed"], 1, result)
                copied = self.root / result["files"][0]["file"]
                self.assertFalse(copied.samefile(linked))
                self.assertEqual(copied.read_bytes(), b"first")
                again = self.save(fmt="wem", web=products.Products(merge=True))
                self.assertEqual(again["batch"]["reused"], 1)
                self.assertEqual(again["files"][0]["file"], copied.name)
                copied.write_bytes(b"edited")
                self.assertEqual(linked.read_bytes(), b"first")

    def test_missing_file_id_forces_digest_even_at_identical_size_and_time(self):
        def no_file_id(stat):
            return stat.st_dev, 0, stat.st_size, stat.st_mtime_ns

        with (
            patch.object(export, "identity", no_file_id),
            patch.object(products, "identity", no_file_id),
            patch.object(reuse, "identity", no_file_id),
        ):
            self.save(fmt="wem")
            path = self.root / "7.wem"
            before = path.stat()
            path.write_bytes(b"other")
            os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
            result = self.save(fmt="wem")
        self.assertEqual(
            result["export_errors"][0]["error_code"], "file_content_conflict"
        )
        self.assertEqual(path.read_bytes(), b"other")

    def test_cache_bounded_by_pages_forgets_oldest_paths(self):
        self.save(fmt="wem")
        database = paths.cache_dir() / "exports/products.sqlite3"
        with closing(sqlite3.connect(database)) as db:
            page = db.execute("PRAGMA page_size").fetchone()[0]
        budget = page * 32
        cache = export_cache.ExportCache(self.root, True)
        stamp = (1, 1, 4, 1)
        # 用缩小的容量走真实批量写入与回收，避免回归测试生成几百 MiB 数据。
        with patch.object(export_cache, "_BUDGET", budget):
            for group in range(6):
                recent = {}
                for number in range(page // 32):
                    name = Path(f"saved-{group}-{number}.wem")
                    digest = sha256(name.name.encode()).digest()
                    receipt = products.Receipt(name, stamp, digest)
                    recent[name] = export_cache.Product(receipt, "wem", {digest: stamp})
                cache.store(recent)
                self.assertLessEqual(database.stat().st_size, budget)
        self.assertEqual(cache.load([Path("7.wem")]), {})
        self.assertEqual(set(cache.load(recent)), set(recent))

    def test_racing_publication_checks_complete_content(self):
        publish = products.publish
        for competing in (b"pcm16irst", b"protected"):
            self.root = self.root.parent / competing.decode()

            def race(pending, path, check, competing=competing):
                path.write_bytes(competing)
                publish(pending, path, check)

            with patch.object(products, "publish", race):
                result = self.save(fmt="wav")
            if competing == b"pcm16irst":
                self.assertEqual(result["batch"]["reused"], 1)
            else:
                self.assertEqual(
                    result["export_errors"][0]["error_code"], "wav_content_conflict"
                )
            self.assertEqual((self.root / "7.wav").read_bytes(), competing)

    def test_full_cache_is_optional_unless_the_output_volume_is_full(self):
        with (
            patch.object(
                paths, "cache_dir", side_effect=OSError(errno.ENOSPC, "cache full")
            ),
            patch.object(
                export_cache, "disk_usage", return_value=SimpleNamespace(free=0)
            ),
            self.assertRaises(OSError),
        ):
            self.save()
        self.assertEqual(self.result["batch"]["unstarted"], 2)
        self.locations[7][0].load.assert_not_called()
        with patch.object(
            export_cache, "_initialize", side_effect=OSError(errno.ENOSPC, "cache full")
        ):
            with patch.object(
                export_cache, "disk_usage", return_value=SimpleNamespace(free=1024)
            ):
                self.assertEqual(self.save()["batch"]["written"], 2)
            with (
                patch.object(
                    export_cache, "disk_usage", return_value=SimpleNamespace(free=0)
                ),
                self.assertRaises(OSError) as caught,
            ):
                self.save()
        report.failure(self.result, caught.exception)
        self.assertEqual(self.result["stopped"], "storage_full")
        self.assertEqual(self.result["batch"]["unstarted"], 0)
        self.assertEqual(self.result["batch"]["completed"], 2)

    def test_disconnected_output_during_reuse_stops_before_repair(self):
        self.add_clip(8, b"second")
        self.save(fmt="wem")
        missing = self.root / "7.wem"
        missing.rename(self.root / "held")
        stat = Path.stat

        def disconnected(path, *args, **kwargs):
            if path == self.root / "8.wem":
                raise OSError(errno.ENODEV, "output disconnected")
            return stat(path, *args, **kwargs)

        # 复用核对已发现输出设备失联。缺件即使排在前面，也还没有开始补读或写入。
        with (
            patch.object(Path, "stat", disconnected),
            self.assertRaises(OSError) as caught,
        ):
            self.save(fmt="wem")
        report.failure(self.result, caught.exception)
        self.assertEqual(self.result["stopped"], "storage_disconnected")
        self.assertEqual(self.result["batch"]["unstarted"], 2)
        self.read.assert_not_called()
        self.assertFalse(missing.exists())
        repaired = self.save(fmt="wem")
        self.assertEqual(repaired["batch"]["written"], 1)
        self.assertEqual(repaired["batch"]["reused"], 1)
        self.assertEqual(missing.read_bytes(), b"first")

    def test_one_cache_failure_disables_only_the_current_batch(self):
        with (
            export_cache.cache_session(),
            patch.object(paths, "cache_dir", side_effect=PermissionError) as opened,
        ):
            self.assertEqual(self.save(fmt="wem")["status"], "ok")
            self.root = self.root.parent / "another"
            self.assertEqual(self.save(fmt="wem")["status"], "ok")
            opened.assert_called_once()
        with (
            paths.storage_session(),
            patch.object(paths, "_settings", side_effect=AssertionError),
        ):
            self.save(fmt="wem")
            self.assertEqual(self.save(fmt="wem")["batch"]["reused"], 1)
            self.read.assert_not_called()

    def test_output_volume_full_stops_current_and_later_groups(self):
        for number in range(8, 57):
            self.add_clip(number, str(number).encode())
        attempts = []

        def write(path, data, check):
            attempts.append(path.name)
            if len(attempts) > 1:
                raise OSError(errno.ENOSPC, "volume full")
            return library.store(path, data, check)

        with (
            patch.object(file_jobs, "executor", return_value=nullcontext(partial)),
            patch.object(export, "store", write),
            self.assertRaises(OSError) as caught,
        ):
            self.save(fmt="wem")
        self.assertEqual(attempts, ["7.wem", "8.wem"])
        self.assertEqual(caught.exception.errno, errno.ENOSPC)
        report.failure(self.result, caught.exception)
        self.assertEqual(self.result["stopped"], "storage_full")
        self.assertEqual(self.result["status"], "partial")
        self.assertEqual(self.result["batch"]["completed"], 1)
        self.assertEqual(self.result["batch"]["unavailable"], 1)
        self.assertEqual(self.result["batch"]["unstarted"], 48)
        self.assertNotIn("export_errors", self.result)
