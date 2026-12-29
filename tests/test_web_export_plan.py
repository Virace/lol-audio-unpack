"""工作台目录导出按原件选择格式，历史记录与失败重试保留当时的范围。"""

import errno
import os
import sqlite3
import unittest
import zlib
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

from lol_audio_unpack.app import Request, export, paths
from lol_audio_unpack.app.export_cache import ExportCache
from lol_audio_unpack.app.layout import destinations
from lol_audio_unpack.app.library import encode
from lol_audio_unpack.lookup.resources import Clip
from lol_audio_unpack.web import (
    batch,
    delivery,
    exports_history,
    jobs,
    positions,
    profile,
    selection,
)
from lol_audio_unpack.web.positions import group_key
from lol_audio_unpack.web.progress import Progress

_SOURCE = "default-assets2.wad/plugins/rcp-be-lol-game-data/global/default/v1/champion-sfx-audios/1.ogg"
_BANK = "ASSETS/Sounds/Wwise2016/VO/en_US/Characters/Annie/Skins/Base/Annie_Base_VO_audio.wpk"


def _unread():
    raise AssertionError("预览与规划不应读取音频正文")


def _scope():
    return {"library": "recorded", "champion": "Annie", "locale": "zh_CN"}


def _item():
    return {"scope": _scope(), "stamp": "recorded", "source": _SOURCE, "id": 1}


def _lobby(read=_unread):
    return Clip({"path": _SOURCE, "source": _SOURCE, "lobby": "sfx", "bytes": 4}, read)


def _request(payload):
    return Request(
        client=Path.cwd(),
        offline=True,
        export=Path.cwd(),
        filename=payload.get("filename"),
        **delivery.export_options(payload),
    )


def _batch(output):
    return {
        "kind": "batch",
        "action": "export",
        "scope": {"client": str(Path.cwd()), "locale": "zh_CN"},
        "targets": [{"id": "Annie"}],
        "format": "both",
        "naming_language": "zh",
        "sample_format": "pcm16",
        "lobby": True,
        "output": str(output),
    }


def _target(args, result, elapsed, execute, progress, **kwargs):
    row = {"target": "Annie", "status": "ok", "inputs": args.target}
    result["targets"] = [row]
    execute(
        batch.target_request(args, "Annie", None), row, elapsed, progress, None, None
    )
    result["status"] = row["status"]


def _originals():
    # 用受控的读取替代写入个人媒体库，仍由任务本身分派和收取结果。
    return SimpleNamespace(
        remote=False,
        pending=(),
        stats={"added": 0, "reused": 0},
        flush=lambda: None,
        prepare_group=lambda pairs, submit: [submit(clip.read) for _, clip in pairs],
    )


class ExportPlanTests(unittest.TestCase):
    def test_retry_only_authorizes_the_failed_selection_group(self):
        # 第一组已经交付，清单随后关闭。失败组必须重新核实，不能被第一组阻塞。
        first, second = (dict(_scope(), champion=name) for name in ("Annie", "Akali"))
        items = [dict(_item(), scope=scope) for scope in (first, second)]
        key = group_key(second, "recorded")
        retry = [
            {
                "group": key,
                "export_errors": [{"id": 1, "source": _SOURCE, "file": "1.ogg"}],
            }
        ]
        with TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            payload = {
                "kind": "selection",
                "action": "export",
                "label": "two",
                "items": items,
                "output": str(root / "clips"),
                "format": "wem",
            }
            queue = jobs.Jobs()
            with (
                patch.dict(os.environ, LAU_CONFIG_DIR=str(root / "config")),
                patch.object(paths, "default_root", return_value=root / "out"),
                patch.object(jobs, "Thread"),
                patch.object(jobs, "manifest_root") as authorize,
            ):
                with self.assertRaises(ValueError):
                    queue.start(dict(payload, retry=retry))
                task = queue.start(payload)
                self.assertEqual(authorize.call_count, 2)
                queue.current["status"] = "partial"
                queue.failures = retry
                authorize.reset_mock()
                again = queue.control("retry-failed", task["id"])
                authorize.assert_called_once_with(second)
                self.assertEqual(
                    (again["count"], list(queue.progress.sources)), (1, [key])
                )

    def test_cancel_during_resolution_never_starts_a_file(self):
        for action in ("export", "archive"):
            with (
                self.subTest(action=action),
                TemporaryDirectory() as folder,
                jobs.fork_readers() as readers,
            ):
                readers.cancelled = Event()

                def cancel(*args):
                    readers.cancelled.set()
                    return {1: [_lobby()]}, []

                with (
                    patch.object(batch, "run_targets", _target),
                    patch.object(delivery, "query", side_effect=cancel),
                    patch.object(delivery, "Originals") as originals,
                    patch.object(delivery, "export_files") as files,
                ):
                    result = batch.execute(dict(_batch(folder), action=action), None)
                self.assertEqual(result["status"], "cancelled", result)
                files.assert_not_called()
                originals.assert_not_called()

    def test_cancellation_between_blocks_keeps_only_completed_files(self):
        for action in ("export", "archive"):
            with (
                self.subTest(action=action),
                TemporaryDirectory() as folder,
                jobs.fork_readers() as readers,
            ):
                readers.cancelled = Event()

                def read():
                    readers.cancelled.set()
                    return b"RIFF"

                def single_blocks(items, weight):
                    for item in items:
                        yield [item]

                locations = {
                    n: [Clip({"path": _BANK, "source": _BANK, "bytes": 4}, callback)]
                    for n, callback in enumerate((read, _unread), 1)
                }
                with (
                    patch.object(batch, "run_targets", _target),
                    patch.object(delivery, "query", return_value=(locations, [])),
                    patch.object(delivery, "Originals", return_value=_originals()),
                    patch.object(export, "Originals", return_value=_originals()),
                    patch.object(export.file_jobs, "blocks", single_blocks),
                    patch.object(ExportCache, "load", return_value={}),
                    patch.object(export.Reuse, "loaded", return_value=None),
                ):
                    result = batch.execute(
                        dict(_batch(folder), action=action, format="wem"), None
                    )
                self.assertEqual(result["status"], "cancelled", result)
                stats = result["targets"][0]["batch"]
                self.assertEqual((stats["completed"], stats["unstarted"]), (1, 1))
                files = [p.read_bytes() for p in Path(folder).rglob("*") if p.is_file()]
                self.assertEqual(files, [b"RIFF"] if action == "export" else [])

    def test_selection_groups_once_and_counts_only_pending_selected_wem(self):
        # 选 512 条、重复勾第一条、附一条 OGG。目录内另有未勾选 WEM。
        items = [dict(_item(), source=_BANK, id=n) for n in range(2, 514)]
        items[0]["preferred"] = "A"
        items += [dict(items[0], preferred="B"), _item()]
        locations = {
            n: [Clip({"path": _BANK, "source": _BANK}, _unread)] for n in range(2, 515)
        }
        locations[1] = [_lobby()]
        with TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            payload = {
                "kind": "selection",
                "action": "export",
                "label": "Annie",
                "items": items,
                "output": str(root / "clips"),
                "format": "both",
                "sample_format": "pcm16",
            }
            queue = jobs.Jobs(allow_processes=True)
            with (
                patch.dict(os.environ, LAU_CONFIG_DIR=str(root / "config")),
                patch.object(paths, "default_root", return_value=root / "out"),
                patch.object(jobs, "Thread") as thread,
                patch.object(jobs, "manifest_root", return_value=None) as authorize,
                patch.object(
                    positions, "media_position", wraps=positions.media_position
                ) as checked,
                patch.object(
                    selection,
                    "checked_request",
                    return_value=Request(
                        client=root,
                        champion="Annie",
                        locale="zh_CN",
                        offline=True,
                    ),
                ),
                patch.object(delivery, "prepare", side_effect=lambda args: args),
                patch.object(delivery, "query_offline", return_value=(locations, [])),
                patch.object(ExportCache, "load", return_value={}),
                patch.object(
                    batch.Decoders, "for_target", side_effect=KeyboardInterrupt
                ) as pool,
            ):
                task = queue.start(payload)
                thread.return_value.start.assert_called_once()
                self.assertEqual(task["count"], 513)
                result = queue._deliver()
                self.assertEqual(result["status"], "cancelled", result)
                self.assertEqual(result["targets"][0]["batch"]["total"], 1025)
                pool.assert_called_once_with(512)
                saved, omitted = exports_history._selection(
                    queue.payload, [], replay=False
                )
                self.assertEqual(
                    (len(saved), omitted, saved[0]["preferred"]), (513, 0, "A")
                )
                self.assertNotIn(514, [item["id"] for item in saved])
                self.assertEqual(checked.call_count, len(items))
                authorize.assert_called_once_with(_scope())

    def test_local_mixed_batch_offers_only_wem_to_decoders(self):
        # 刚好达到现行并行门槛。定位后沿用同一批次的实际规划，在解码前取消。
        payload = _batch(Path.cwd())
        locations = {
            n: [Clip({"path": _BANK, "source": _BANK}, _unread)] for n in range(2, 514)
        }
        locations[1] = [_lobby()]

        with (
            patch.object(batch, "run_targets", _target),
            patch.object(delivery, "query", return_value=(locations, [])),
            patch.object(export, "Originals", return_value=_originals()),
            patch.object(ExportCache, "load", return_value={}),
            patch.object(
                batch.Decoders, "for_target", side_effect=KeyboardInterrupt
            ) as pool,
        ):
            result = batch.execute(payload, None, allow_processes=True)
        self.assertEqual(result["status"], "cancelled")
        self.assertEqual(result["targets"][0]["batch"]["total"], 1025)
        pool.assert_called_once_with(512)

    def test_failed_lobby_retry_uses_submitted_target_and_only_its_file(self):
        # 皮肤无效与大厅写入失败是两个问题。仅失败文件重试成功后只看该件。
        with TemporaryDirectory() as output:
            payload = dict(_batch(output), targets=[{"id": "1", "skins": [888]}])
            failure = {
                "target": "Annie",
                "inputs": ["1:888"],
                "status": "partial",
                "export_errors": [{"id": 1, "source": _SOURCE, "file": "选人音效.ogg"}],
            }
            payload["retry"] = jobs._failures(payload, [failure])

            def query(args, client, row, catalog):
                row["issues"] = [{"error_code": "skin_unavailable"}]
                return {
                    1: [_lobby(lambda: b"OggS")],
                    2: [Clip({"source": _BANK, "path": _BANK}, _unread)],
                }, []

            with (
                patch.object(batch, "run_targets", _target),
                patch.object(delivery, "query", query),
                patch.object(export, "Originals", return_value=_originals()),
            ):
                result = batch.execute(payload, None)
            self.assertEqual(result["status"], "ok")
            self.assertEqual(result["totals"]["positions"], 1)
            self.assertEqual((Path(output) / "选人音效.ogg").read_bytes(), b"OggS")

    def test_live_retry_keeps_available_positions_and_only_the_failed_format(self):
        # 7 的原始来源本次无法定位。8 只需补原件，其他位置和同号替代项都不能读取。
        for action in ("export", "archive"):
            with self.subTest(action=action), TemporaryDirectory() as output:
                field = action + "_errors"
                payload = dict(_batch(output), action=action)
                entries = [{"id": n, "source": _BANK} for n in (7, 8)]
                if action == "export":
                    for item in entries:
                        item["file"] = f"Annie_Base_VO - {item['id']}.wem"
                payload["retry"] = [{"target": "Annie", field: entries}]
                locations = {
                    7: [Clip({"path": _BANK, "source": "another"}, _unread)],
                    8: [
                        Clip(
                            {"path": _BANK, "source": _BANK, "bytes": 4},
                            lambda: b"test",
                        )
                    ],
                    9: [Clip({"path": _BANK, "source": _BANK}, _unread)],
                }
                with (
                    patch.object(batch, "run_targets", _target),
                    patch.object(delivery, "query", return_value=(locations, [])),
                    patch.object(delivery, "Originals", return_value=_originals()),
                    patch.object(export, "Originals", return_value=_originals()),
                ):
                    result = batch.execute(payload, None)
                self.assertEqual(result["status"], "partial")
                row = result["targets"][0]
                self.assertEqual(row["batch"]["completed"], 1)
                self.assertEqual(row["batch"]["unavailable"], 1)
                self.assertEqual(row["batch"]["total"], 2)
                self.assertEqual(
                    row[field][0]["error_code"], "media_source_unavailable"
                )
                self.assertEqual(jobs._failures(payload, [row])[0][field], entries[:1])
                if action == "export":
                    files = list(Path(output).iterdir())
                    self.assertEqual(files, [Path(output) / entries[1]["file"]])
                    self.assertEqual(files[0].read_bytes(), b"test")

    def test_retry_keeps_missing_file_count_when_storage_stops(self):
        def full():
            raise OSError(errno.ENOSPC, "full")

        row = {"target": "Annie", "status": "ok"}
        locations = {8: [Clip({"path": _BANK, "source": _BANK, "bytes": 4}, full)]}
        with (
            TemporaryDirectory() as output,
            patch.object(delivery, "query", return_value=(locations, [])),
            patch.object(export, "Originals", return_value=_originals()),
            self.assertRaises(OSError) as stopped,
        ):
            delivery.deliver(
                Request(
                    client=Path.cwd(),
                    export=Path(output),
                    format="wem",
                    web_selection=True,
                ),
                row,
                lambda: 0,
                None,
                retry_files={(7, _BANK, "7.wem"), (8, _BANK, "8.wem")},
            )
        self.assertEqual(stopped.exception.errno, errno.ENOSPC)
        self.assertEqual(row["batch"]["total"], 2)
        self.assertEqual(row["batch"]["unavailable"], 2)
        self.assertEqual(row["batch"]["unstarted"], 0)
        self.assertEqual([f["id"] for f in row["export_errors"]], [7])

    def test_merged_alias_retry_uses_submitted_skins_and_no_other_targets(self):
        payload = dict(
            _batch(Path.cwd()),
            targets=[
                {"id": "1", "skins": [0]},
                {"id": "annie", "skins": [1]},
                {"id": "Yasuo", "skins": [2]},
            ],
        )
        row = {
            "target": "Annie",
            "inputs": ["1:0", "annie:1"],
            "status": "partial",
            "export_errors": [{"id": 8, "source": _BANK, "file": "item.wem"}],
        }
        retried = dict(payload, retry=jobs._failures(payload, [row]))
        args, _, _ = batch._plan(retried, None, None)
        self.assertEqual(args.target, ["1:0", "annie:1"])
        # 重试不能从这次的正式名称反推或擅自追加另一条提交记录。
        reduced = dict(retried, targets=payload["targets"][:1])
        with self.assertRaises(ValueError) as caught:
            batch._plan(reduced, None, None)
        self.assertEqual(caught.exception.error_code, "batch_retry_target_mismatch")
        self.assertEqual(
            batch._plan(payload, None, None)[0].target, ["1:0", "annie:1", "Yasuo:2"]
        )

    def test_merged_alias_progress_and_replay_keep_one_complete_scope(self):
        for descriptor in ({}, {"object": "Annie"}):
            with self.subTest(descriptor=descriptor):
                payload = dict(
                    _batch(Path.cwd()),
                    label="Annie",
                    targets=[
                        dict(descriptor, id="1", skins=[0]),
                        dict(descriptor, id="annie", skins=[1]),
                    ],
                )
                row = {
                    "target": "Annie",
                    "inputs": ["1:0", "annie:1"],
                    "status": "ok",
                    "originals": {"version": "auto-fixed"},
                    "_picked": {_BANK: [7, 8]},
                }
                progress = Progress(payload)
                for phase in ("start", "done"):
                    progress.advance({"phase": phase, "target": "Annie"})
                overall = progress.finalize([row])
                self.assertEqual((overall["completed"], overall["total"]), (1, 1))
                task = {
                    "id": "trial",
                    "at": "today",
                    "status": "ok",
                    "result": {"targets": [row]},
                }
                _, record = exports_history._record(payload, task, finished=True)
                self.assertEqual(len(record["targets"]), 1)
                self.assertEqual(record["picked"][0][0]["skin_ids"], [0, 1])

    def test_archive_disk_full_preserves_success_and_stops_remaining_reads(self):
        def full():
            raise OSError(errno.ENOSPC, "disk full")

        locations = {
            n: [Clip({"source": str(n), "bytes": 4}, read)]
            for n, read in enumerate((lambda: b"OggS", full, _unread))
        }
        row = {"target": "Annie"}
        with (
            patch.object(delivery, "query", return_value=(locations, [])),
            patch.object(delivery, "Originals", return_value=_originals()),
            self.assertRaises(OSError) as raised,
        ):
            delivery.deliver(Request(client=Path.cwd()), row, None, None, archive=True)
        self.assertEqual(raised.exception.errno, errno.ENOSPC)
        self.assertEqual(row["batch"]["completed"], 1)
        self.assertEqual(row["batch"]["unavailable"], 1)
        self.assertEqual(row["batch"]["unstarted"], 1)
        self.assertNotIn("archive_errors", row)

    def test_uncommitted_originals_have_started_but_are_not_available(self):
        def fail_commit():
            exc = sqlite3.OperationalError("database or disk is full")
            exc.sqlite_errorname = "SQLITE_FULL"
            raise exc

        originals = _originals()
        originals.pending = [1, 2]
        originals.flush = fail_commit
        locations = {n: [_lobby(lambda: b"OggS")] for n in (1, 2)}
        row = {"target": "Annie"}
        with (
            patch.object(delivery, "query", return_value=(locations, [])),
            patch.object(delivery, "Originals", return_value=originals),
            self.assertRaises(sqlite3.OperationalError),
        ):
            delivery.deliver(Request(client=Path.cwd()), row, None, None, archive=True)
        self.assertEqual(row["batch"]["completed"], 0)
        self.assertEqual(row["batch"]["unavailable"], 2)
        self.assertEqual(row["batch"]["unstarted"], 0)

    def test_mixed_directory_and_lobby_preview_follow_actual_extension(self):
        # 安妮皮肤 1 加大厅的两个代表位置。两种原件共同参与规划，仅 WEM 转 WAV。
        wem = Clip(
            {"path": _BANK, "source": f"Annie.zh_CN.wad.client/{_BANK}"}, _unread
        )
        ogg = _lobby()
        for fmt, extensions in (
            ("wem", [".wem", ".ogg"]),
            ("wav", [".wav", ".ogg"]),
            ("both", [".wem", ".wav", ".ogg"]),
        ):
            with self.subTest(format=fmt):
                args = _request({"format": fmt, "sample_format": "pcm24"})
                paths = destinations(
                    args,
                    {3248417: [wem], 1: [ogg]},
                    [(3248417, wem), (1, ogg)],
                    [],
                    None,
                )
                self.assertEqual([path.suffix for path in paths], extensions)
                with patch.object(
                    delivery, "query_offline", return_value=({1: [ogg]}, [])
                ):
                    preview = delivery.preview_paths(args)
                self.assertEqual([item["suffix"] for item in preview], [".ogg"])

    def test_replay_and_retry_keep_the_original_format_plan(self):
        options = {
            "label": "Annie",
            "format": "both",
            "filename": "lobby",
            "naming_language": "en",
            "save_as": True,
        }
        summary = {
            "task_id": "old",
            "source_names": ["Annie"],
            "object_count": 1,
            "repeatable": True,
        }
        # 升级前的记录既没有目录格式标记，也可能省略 PCM16。
        old = {"options": options, "items": [_item()], "picked": [], "multiple_ids": {}}
        with (
            closing(sqlite3.connect(":memory:")) as db,
            patch.object(profile, "database", return_value=db),
        ):
            db.execute(
                "CREATE TABLE exports(seq INTEGER PRIMARY KEY, summary BLOB, selection BLOB)"
            )
            db.execute(
                "INSERT INTO exports VALUES(1,?,?)",
                (encode(summary), zlib.compress(encode(old))),
            )
            previous = exports_history.restore(1, str(Path.cwd()))
            current = dict(
                options,
                kind="selection",
                action="export",
                items=[_item()],
                sample_format="pcm24",
            )
            for task_id, payload, sample, expected in (
                ("again", previous, "pcm16", ["lobby.ogg", "lobby.wav"]),
                ("current", current, "pcm24", ["lobby.ogg"]),
            ):
                with self.subTest(task=task_id):
                    row = {"group": group_key(_scope(), "recorded"), "status": "ok"}
                    record = exports_history.remember(
                        payload,
                        {"targets": [row], "status": "ok"},
                        task={"id": task_id, "at": "local"},
                    )
                    restored = exports_history.restore(record, str(Path.cwd()))
                    args = _request(restored)
                    self.assertEqual(args.sample_format, sample)
                    clip = _lobby()
                    query = args, {1: [clip]}, [(1, clip)], []
                    self.assertEqual(
                        [p.name for p in destinations(*query, None)], expected
                    )
                    failed = {(1, _SOURCE, expected[-1])}
                    self.assertEqual(
                        [p.name for p in destinations(*query, failed)], [expected[-1]]
                    )
                    if task_id == "current":
                        with self.assertRaises(ValueError) as caught:
                            destinations(*query, {(1, _SOURCE, "lobby.wav")})
                        self.assertEqual(
                            caught.exception.error_code, "export_retry_mismatch"
                        )

    def test_selection_disk_full_stops_unstarted_groups(self):
        payload = {
            "kind": "selection",
            "action": "export",
            "format": "wem",
            "output": str(Path.cwd()),
            "items": [_item(), dict(_item(), scope=dict(_scope(), champion="Yasuo"))],
        }
        with (
            patch.object(
                selection,
                "checked_request",
                return_value=Request(client=Path.cwd(), offline=True),
            ),
            patch.object(delivery, "query_offline", return_value=({1: [_lobby()]}, [])),
            patch.object(
                delivery, "export_files", side_effect=OSError(errno.ENOSPC, "disk full")
            ),
        ):
            result = selection.execute(payload)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["totals"]["unstarted"], 1)
        self.assertEqual(result["stopped"], "storage_full")
        self.assertEqual(result["targets"][0]["error_code"], "storage_full")
        self.assertEqual(jobs._failures(payload, result["targets"]), [])
