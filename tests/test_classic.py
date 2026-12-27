"""从 16.24 的名单冲突、同版比较和迟到回报缩减。只替换资源输入。"""

import json
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from lol_audio_unpack.app import Request
from lol_audio_unpack.app.tasks import compare_targets, targets
from lol_audio_unpack.lookup.catalog import Catalog, Client
from lol_audio_unpack.lookup.game_files import GameFiles
from lol_audio_unpack.lookup.name_tables import data_path
from lol_audio_unpack.lookup.ownership import skin_path
from lol_audio_unpack.messages import known_error_code
from lol_audio_unpack.web import sources
from lol_audio_unpack.web.manifest_input import unavailable


def hero(number, alias):
    return {
        "id": number,
        "alias": alias,
        "name": alias,
        "contentId": f"content-{number}",
    }


def roster():
    annie, jade = hero(1, "Annie"), hero(60001, "Jade_Annie")
    return [annie, jade, hero(62, "MonkeyKing"), hero(60062, "Jade_Wukong")], {
        "champions/60001": dict(
            jade, relatedPrimeItemId=1, relatedPrimeContentId="content-1"
        ),
        "champions/60062": dict(
            hero(60062, "Jade_Wukong"),
            relatedPrimeItemId=62,
            relatedPrimeContentId="content-62",
        ),
    }


def manifest(omit=None):
    def file(name):
        return SimpleNamespace(name=name, id=name, size=1)

    names = ("Annie", "Annie.zh_CN", "MonkeyKing", "MonkeyKing.zh_CN")
    return GameFiles(
        "game",
        {},
        [file(f"DATA/FINAL/Champions/{n}.wad.client") for n in names if n != omit],
        None,
        prefetch=None,
        assets=[file("zh_CN-assets.wad")],
    ).root


def open_archive(rows, details, client, path):
    # 各主包只声明自己的经典皮肤。实际归属由详情决定。
    declared = {
        "Annie.wad.client": "Jade_Annie",
        "MonkeyKing.wad.client": "Jade_Wukong",
    }.get(path.name)
    if declared:
        entries = {skin_path(declared, 0): None}
    else:
        entries = {
            data_path("zh_CN", key): value
            for key, value in {"champion-summary": rows, **details}.items()
        }
    client.files[path] = SimpleNamespace(
        find_entries=lambda name: [name] if name in entries else [],
        read_entry=lambda name: json.dumps(entries[name]).encode(),
    )


class ClassicTests(unittest.TestCase):
    def setUp(self):
        self.stack = self.enterContext(ExitStack())
        self.client = Client(self.stack)
        self.rows, self.details = roster()
        self.root = manifest()

        def mount(client, path):
            open_archive(self.rows, self.details, client, path)

        self.enterContext(patch.object(Client, "add", mount))
        self.enterContext(patch.object(sources, "manifest_root", lambda _: self.root))

    def ask(self, **selection):
        scope = {"source_ref": "game", "source_stamp": "open", "locale": "zh_CN"}
        return sources.classic_champions(dict(scope=scope, **selection))

    def catalog(self):
        return Catalog.for_source(self.client, self.root, "zh_CN")

    def assert_scope(self, cat, *, annie=True, classic=True):
        # 原表独立给出正常身份。全选和目录都不能漏掉与故障无关的英雄。
        expected = {
            "MonkeyKing": (62, None, None),
            "Jade_Wukong": (60062, "MonkeyKing", 62),
        }
        if annie:
            expected["Annie"] = (1, None, None)
        if classic:
            expected["Jade_Annie"] = (60001, "Annie", 1)

        def identity(row):
            return row["id"], row.get("prime_alias"), row.get("prime_id")

        self.assertCountEqual(
            [(row["alias"], identity(row)) for row in cat.search("")],
            expected.items(),
        )
        self.assertEqual(
            targets(Request(client=self.root, all_champions=True), cat),
            dict.fromkeys(expected),
        )
        for alias, details in expected.items():
            for key in (alias, str(details[0])):
                row = cat.find(key)
                self.assertEqual((row["alias"], identity(row)), (alias, details), key)

    def test_explicit_selection_and_shared_archive(self):
        cat = self.catalog()
        self.assert_scope(cat)
        self.assertEqual(cat.find("jade_wukong")["prime_id"], 62)
        for selected, want in [
            (["Annie:11"], {"Annie": [11]}),
            (["Jade_Annie:11"], {"Jade_Annie": [11]}),
            (["Annie:11", "60001:0"], {"Annie": [11], "Jade_Annie": [0]}),
        ]:
            with self.subTest(selected=selected):
                self.assertEqual(
                    targets(Request(client=self.root, target=selected), cat), want
                )
        self.assertEqual(
            [h["id"] for h in self.ask(champion="Annie")["entries"]], ["Jade_Annie"]
        )

    def assert_rejected(self, *, installed=True, ambiguous=False):
        cat = self.catalog()
        self.assert_scope(cat, annie=installed and not ambiguous, classic=False)
        for value in ("Jade_Annie", "jade_annie", "60001"):
            with self.assertRaises((ValueError, FileNotFoundError)) as caught:
                cat.find(value)
            self.assertIn(
                known_error_code(caught.exception),
                (
                    "prime_champion_unverified",
                    "champion_details_mismatch",
                    "wad_entry_missing",
                ),
            )
        with self.assertRaises((ValueError, FileNotFoundError)):
            targets(Request(client=self.root, target=["Jade_Annie:0"]), cat)
        reply = self.ask(all=True)
        self.assertEqual([h["id"] for h in reply["entries"]], ["Jade_Wukong"])
        self.assertIn("jade_annie", {n.casefold() for n in reply["missing"]})
        if installed:
            single = self.ask(champion="Annie")
            self.assertEqual(single["entries"], [])
            self.assertEqual([n.casefold() for n in single["missing"]], ["jade_annie"])

    def test_collisions_before_archive_filter(self):
        for index, other in enumerate(("Other", "Jade_Other")):
            for change in (
                {"id": 999991},
                {"id": 999992, "alias": self.rows[index]["alias"].swapcase()},
                {"alias": other},
                {},
                {"contentId": ""},
            ):
                with self.subTest(index=index, change=change):
                    self.root = manifest()
                    self.rows, self.details = roster()
                    if "contentId" in change:
                        self.rows[index].update(change)
                    else:
                        self.rows.append(dict(self.rows[index], **change))
                    self.assert_rejected(
                        ambiguous=index == 0 and "contentId" not in change
                    )
        self.root = manifest()
        self.rows, self.details = roster()
        self.rows.append(hero(1, "Jade_Other"))
        self.assert_rejected(ambiguous=True)

    def test_details_and_missing_packages(self):
        for change in (
            {"id": 60006},
            {"alias": "Jade_Urgot"},
            {"alias": None},
            {"relatedPrimeItemId": 62},
            {"relatedPrimeItemId": True},
            {"relatedPrimeContentId": "wrong"},
            {"contentId": "wrong"},
            None,
        ):
            with self.subTest(change=change):
                self.root = manifest()
                self.rows, self.details = roster()
                if change:
                    self.details["champions/60001"].update(change)
                else:
                    del self.details["champions/60001"]
                self.assert_rejected()
        self.rows, self.details = roster()
        for missing in ("Annie", "Annie.zh_CN"):
            with self.subTest(missing=missing):
                self.root = manifest(missing)
                self.assert_rejected(installed=False)
                with self.assertRaises(ValueError) as caught:
                    self.ask(champion="Annie")
                self.assertEqual(
                    known_error_code(caught.exception), "champion_not_found"
                )

    def test_disconnect_after_last_row_does_not_publish(self):
        cancelled = False
        entry = sources.hero_entry

        def disconnect(*args):
            nonlocal cancelled
            row = entry(*args)
            cancelled = True
            return row

        def check():
            if cancelled:
                raise unavailable()

        with (
            patch.object(sources, "hero_entry", disconnect),
            patch.object(sources, "check_cancelled", check),
        ):
            with self.assertRaises(ValueError) as caught:
                self.ask(champion="Annie")
            self.assertEqual(known_error_code(caught.exception), "unavailable")
        # 同一来源重试时详情缺失，不能读到断开前的成功结果，也不能永久缓存缺项。
        detail = self.details.pop("champions/60001")
        self.assertEqual(self.ask(champion="Annie")["missing"], ["Jade_Annie"])
        self.details["champions/60001"] = detail
        self.assertEqual(self.ask(champion="Annie")["entries"][0]["prime_id"], 1)


class ComparisonTests(unittest.TestCase):
    def test_same_version_and_both_directions(self):
        names = ["Annie", "MonkeyKing", "map-11", *(f"Jade_Hero{i}" for i in range(88))]
        previous = names.copy()
        options = Request(
            client=Path.cwd(), compare=Path.cwd(), all_champions=True, all_maps=True
        )
        result = {"status": "ok"}
        compare_targets(options, dict.fromkeys(names), result, previous)
        self.assertEqual(result, {"status": "ok"})
        compare_targets(
            options, dict.fromkeys(names), result, [n.lower() for n in names]
        )
        self.assertEqual(result, {"status": "ok"})
        for old, new, removed, added in [
            (names, previous[:-1], ["Jade_Hero87"], []),
            (previous[:-1], names, [], ["Jade_Hero87"]),
        ]:
            with self.subTest(added=added):
                result = {}
                compare_targets(options, dict.fromkeys(new), result, old)
                self.assertEqual(
                    result["target_changes"],
                    {"previous_only": removed, "current_only": added},
                )
                self.assertEqual(result["status"], "partial")
        options.all_champions = options.all_maps = False
        options.target = ["Annie:0"]
        result = {}
        compare_targets(options, {"Annie": [0]}, result, previous)
        self.assertNotIn("target_changes", result)
