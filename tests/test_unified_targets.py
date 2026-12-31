"""统一入口的目标合并、预检和停止边界。名单取自 16.24 的缩减场景。"""

import errno
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from lol_audio_unpack.app import tasks
from lol_audio_unpack.app.request import Request, prepare
from lol_audio_unpack.lookup.catalog import Catalog
from lol_audio_unpack.lookup.game_files import GameFiles
from lol_audio_unpack.lookup.resources import Client
from lol_audio_unpack.messages import error


def source(annie=1):
    def file(name, size=1):
        return SimpleNamespace(name=name, id=name, size=size)

    files = [
        file(f"DATA/FINAL/Champions/{name}.wad.client", size)
        for name, size in (
            ("Annie", annie),
            ("Annie.zh_CN", 1),
            ("Yasuo", 1),
            ("Yasuo.zh_CN", 1),
        )
        if size is not None
    ]
    files.extend(
        file(f"DATA/FINAL/Maps/Shipping/{name}.wad.client")
        for name in ("Common", "Common.zh_CN", "Map11", "Map11.zh_CN", "Map22.zh_CN")
    )
    return GameFiles(
        "game", {}, files, None, prefetch=None, assets=[file("zh_CN-assets.wad")]
    ).root


class UnifiedTargets(unittest.TestCase):
    def setUp(self):
        self.calls = {}
        self.client = source()
        self.read = []
        heroes = [
            {"alias": alias, "id": number, "contentId": alias, "name": alias}
            for alias, number in (("Annie", 1), ("Jade_Annie", 60001), ("Yasuo", 157))
        ]
        details = {
            f"champions/{hero['id']}": dict(
                hero,
                skins=[
                    {"id": hero["id"] * 1000 + n, "name": str(n)} for n in (0, 1, 2)
                ],
            )
            for hero in heroes
        }
        details["champions/60001"].update(
            relatedPrimeItemId=1, relatedPrimeContentId="Annie"
        )

        def read(key):
            self.read.append(key)
            return heroes if key == "champion-summary" else details[key]

        # 此处仅提供名单 JSON 和清单声明的文件属性。预检不能打开对局音频包。
        def mount(path):
            self.assertEqual(path.name, "zh_CN-assets.wad")

        self.enterContext(patch.object(Client, "add", side_effect=mount))
        self.enterContext(patch.object(Catalog, "read", side_effect=read))

    def execute(self, deliver=None, **kwargs):
        def dispatch(task, row, *_):
            self.calls[row["target"]] = task
            if deliver:
                deliver(task, row)

        self.calls.clear()
        self.read.clear()
        options = prepare(
            Request(client=self.client, unified=True, locale="zh_CN", **kwargs)
        )
        result = {"status": "ok"}
        tasks.run_targets(
            options,
            result,
            lambda: 0,
            dispatch,
            None,
            family_order=options.web_selection,
        )
        totals = result["totals"]
        self.assertEqual(
            totals["planned"], totals["unstarted"] + sum(totals["statuses"].values())
        )
        return result

    def test_whole_and_subset_keep_lobby_and_explicit_invalid_numbers_separate(self):
        names = ["Annie", "1:999", "Yasuo:2", "yasuo:02", "Unknown:0", "map:11"]
        with patch.object(tasks, "begin_version") as begin:
            for order in (names, list(reversed(names))):
                result = self.execute(target=order, collect=Path("unused"))
                plan = begin.call_args.args[2]
                self.assertEqual(plan["lobby_targets"], ["Annie"])
                self.assertEqual(plan["invalid_skins"], {"Annie": [999]})
                self.assertEqual(plan["unresolved_targets"], ["Unknown:0"])
                self.assertEqual(result["status"], "partial")
                self.assertFalse(result["baseline_complete"])
                self.assertEqual(
                    result["totals"]["statuses"], {"partial": 1, "ok": 2, "failed": 1}
                )
                rows = {row["target"]: row for row in result["targets"]}
                self.assertEqual(
                    rows["Annie"]["issues"][0]["error_params"]["skins"], [999]
                )
                self.assertEqual(rows["Unknown:0"]["error_code"], "champion_not_found")
                self.assertTrue(self.calls["Annie"].all_skins)
                self.assertTrue(self.calls["Annie"].lobby)
                self.assertFalse(self.calls["Yasuo"].lobby)
                self.assertEqual(self.calls["Yasuo"].skin_ids, [2])
                self.assertFalse(self.calls["map-11"].lobby)

    def test_lobby_union_and_web_explicit_scope(self):
        self.execute(target=["Annie:1", "Yasuo"], category="Lobby")
        self.assertTrue(self.calls["Annie"].lobby)
        self.assertIsNone(self.calls["Annie"].category)
        self.assertEqual(self.calls["Annie"].skin_ids, [1])
        self.assertEqual(self.calls["Yasuo"].category, "Lobby")
        self.assertFalse(self.calls["Yasuo"].all_skins)
        self.execute(target=["Annie:*"], web_selection=True)
        self.assertTrue(self.calls["Annie"].all_skins)
        self.assertFalse(self.calls["Annie"].lobby)
        self.execute(
            target=["Annie:1"], web_selection=True, category="Lobby", lobby=True
        )
        self.assertEqual(self.calls["Annie"].category, "Lobby")
        self.assertNotIn("champions/1", self.read)

    def test_web_failure_keeps_the_submitted_id_for_retry(self):
        unknown = ["Jade_Unknown:0", "Jade_Unknown:1"]
        result = self.execute(target=["Annie:1", *unknown], web_selection=True)
        self.assertEqual(list(self.calls), ["Annie"])
        self.assertEqual(result["totals"]["planned"], 2)
        failed = result["targets"][1]
        self.assertEqual(failed["target"], "Jade_Unknown")
        self.assertEqual(failed["inputs"], unknown)
        self.assertEqual(failed["error_code"], "champion_not_found")

    def test_known_missing_packages_remain_in_plan(self):
        for size, code in [(None, "game_archive_missing"), (0, "game_archive_empty")]:
            with self.subTest(size=size):
                self.client = source(size)
                result = self.execute(
                    all_champions=True, all_maps=True, web_selection=True
                )
                self.assertEqual(result["status"], "partial")
                self.assertEqual(result["totals"]["planned"], 6)
                self.assertEqual(set(self.calls), {"map-0", "map-11", "Yasuo"})
                rows = {row["target"]: row for row in result["targets"]}
                self.assertEqual(rows["Annie"]["error_code"], code)
                self.assertEqual(rows["Jade_Annie"]["shared_with"], "Annie")
                self.assertEqual(
                    rows["map-22"]["error_params"]["archive"], "Map22.wad.client"
                )

    def test_invalid_header_is_local_to_the_same_archive(self):
        def fail_first(task, row):
            if task.champion == "Annie":
                raise error("game_archive_invalid", archive="Annie.wad.client")

        result = self.execute(fail_first, target=["Annie:0", "Jade_Annie:0", "Yasuo:0"])
        self.assertEqual(result["status"], "partial")
        self.assertEqual(list(self.calls), ["Annie", "Yasuo"])
        self.assertEqual(result["targets"][1]["shared_with"], "Annie")

    def test_game_only_has_no_lobby_fallback_for_a_missing_voice_archive(self):
        files = [
            SimpleNamespace(
                name=f"DATA/FINAL/Champions/{name}.wad.client", id=name, size=1
            )
            for name in ("Annie", "Yasuo", "Yasuo.zh_CN")
        ]
        self.client = GameFiles("game", {}, files, None, prefetch=None).root
        with patch.object(tasks, "begin_version"):
            result = self.execute(all_champions=True, collect=Path("unused"))
        self.assertEqual(list(self.calls), ["Yasuo"])
        self.assertEqual(result["totals"]["statuses"], {"ok": 1, "failed": 1})
        failed = result["targets"][0]
        self.assertEqual(failed["stage"], "preflight")
        self.assertEqual(failed["error_params"]["archive"], "Annie.zh_CN.wad.client")

    def test_invalid_common_archive_is_not_reopened_by_each_map(self):
        def fail_common(task, row):
            if task.map == 0:
                raise error("game_archive_invalid", archive="Common.wad.client")

        result = self.execute(fail_common, target=["map:0", "map:11", "Yasuo:0"])
        self.assertEqual(list(self.calls), ["Yasuo", "map-0"])
        self.assertEqual(result["targets"][2]["shared_with"], "map-0")
        self.assertEqual(result["totals"]["statuses"], {"ok": 1, "failed": 2})

    def test_all_keeps_the_available_side_of_a_reduced_installation(self):
        previous = {"plan": {"targets": {"Annie": None, "map-11": []}}}
        for path, target, missing in (
            ("Champions/Annie", "Annie", "map_archives_missing"),
            ("Maps/Shipping/Map11", "map-11", "champion_archives_missing"),
        ):
            files = [
                SimpleNamespace(
                    name=f"DATA/FINAL/{path}{suffix}.wad.client", id=suffix, size=1
                )
                for suffix in ("", ".zh_CN")
            ]
            self.client = GameFiles("game", {}, files, None, prefetch=None).root
            with (
                self.subTest(path=path),
                patch.object(
                    tasks, "resolve_version", return_value=(Path("unused"), previous)
                ),
            ):
                result = self.execute(
                    all_champions=True, all_maps=True, compare=Path("unused")
                )
                self.assertEqual(list(self.calls), [target])
                self.assertEqual(result["status"], "partial")
                self.assertEqual(result["issues"][0]["error_code"], missing)
                self.assertNotIn("target_changes", result)

    def test_compare_does_not_count_an_unlisted_baseline_scope_as_added(self):
        previous = {
            "plan": {
                "targets": {"map-11": [], "map-0": []},
                "unresolved_targets": ["--all-champions"],
            }
        }
        with patch.object(
            tasks, "resolve_version", return_value=(Path("unused"), previous)
        ):
            result = self.execute(
                all_champions=True, all_maps=True, compare=Path("unused")
            )
        self.assertEqual(list(self.calls), ["map-0", "map-11"])
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["target_changes"]["current_only"], ["map-22"])
        self.assertEqual(result["issues"][0]["target"], "--all-champions")
        self.assertEqual(result["totals"]["statuses"], {"skipped": 4, "ok": 2})

    def test_stop_only_for_confirmed_shared_failure(self):
        names = ["Annie:1", "Yasuo:2", "map:11"]

        def fail(task, row):
            raise OSError(errno.ENOSPC, "full")

        def wrapped(task, row):
            row["batch"] = {"completed": 1, "reused": 1}
            raise error("io_error") from OSError(errno.ENOSPC, "full")

        def changed(task, row):
            raise error("source_changed", RuntimeError)

        def disconnected(task, row):
            row["batch"] = {"completed": 0, "merged": 1}
            raise OSError(errno.ENODEV, "disconnected")

        def service_outage(task, row):
            raise error("cdn_service_unavailable")

        def local(task, row):
            if task.champion == "Annie":
                raise OSError(errno.EIO, "unreadable")

        for dispatch, status, reason in (
            (fail, "failed", "storage_full"),
            (wrapped, "partial", "storage_full"),
            (changed, "failed", "source_changed"),
            (disconnected, "partial", "storage_disconnected"),
            (service_outage, "failed", "cdn_service_unavailable"),
        ):
            with self.subTest(dispatch=dispatch.__name__):
                result = self.execute(dispatch, target=names)
                self.assertEqual(result["status"], status)
                self.assertEqual(result["stopped"], reason)
                self.assertEqual(result["totals"]["unstarted"], 2)
                self.assertEqual(list(self.calls), ["Annie"])
        result = self.execute(local, target=names)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["totals"]["unstarted"], 0)
        self.assertEqual(list(self.calls), ["Annie", "Yasuo", "map-11"])

    def test_storage_stop_keeps_the_checked_path_not_raw_io_details(self):
        def full(task, row):
            raise error("originals_not_writable", OSError, path="archive") from OSError(
                errno.ENOSPC, "private details"
            )

        result = self.execute(full, target=["Annie:0", "Yasuo:0"])
        row = result["targets"][0]
        self.assertEqual(result["stopped"], "storage_full")
        self.assertEqual(row["error_params"]["path"], "archive")
        self.assertIn("archive", row["error"])
        self.assertNotIn("private details", row["error"])
