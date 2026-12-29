"""在一次真实筛选中对照独有、包含与大厅，预检证据不能靠另读原件生成。"""

import os
import unittest
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from lol_audio_unpack.app import Request, collection, paths
from lol_audio_unpack.app.run import run_prepared
from lol_audio_unpack.lookup.exclusive import MediaIndex
from lol_audio_unpack.lookup.resources import Client, Clip
from lol_audio_unpack.web import batch, delivery, selection


def _unread(*_):
    raise AssertionError("已知位置与长度足以筛选，不应再读内容或查另一版大厅")


def _clip(number, **fields):
    name = f"SFX/{number}.bnk"
    return Clip(
        dict(wad="hero", path=name, source=name, bytes=number + 1, **fields), _unread
    )


def _scope(skins, *, classic=False, lobby=False, kind=None, unique=True, keys=None):
    # 原皮、A 均为 0..99，B 沿用其中 80 条，另增 20。C 有自己的 100 条。
    groups = [range(100), range(100), range(20, 120), range(120, 220)]
    ordinary = {"alias": "Akali"}
    hero = (
        {"alias": "Jade_Akali", "prime_alias": "Akali", "prime_id": 84}
        if classic
        else ordinary
    )
    catalog = SimpleNamespace(
        find=lambda alias: ordinary,
        skins=lambda _: {n: SimpleNamespace(number=n, parent=None) for n in range(4)},
        archives=SimpleNamespace(stamps={}),
    )
    locations = {}
    for number in sorted(set().union(*(groups[i] for i in skins))):
        owners = [s for s in skins if number in groups[s]]
        locations[number] = [_clip(number, skins=owners)]
    if lobby:
        # 两条共用台词，不同模式各有自己的音效。
        for number, slot in enumerate(("choose", "ban", "sfx"), 301):
            asset = 60084 if slot == "sfx" and classic else 84
            clip = _clip(
                number,
                lobby=slot,
                type="SFX" if slot == "sfx" else "VO",
                asset_id=asset,
            )
            locations[number] = [clip]

    def declared(alias, n):
        return {("hero", f"sfx/{i}.bnk", i, 0, i + 1) for i in groups[n]}

    args = Request(
        client=Path.cwd(), champion=hero["alias"], skin_ids=skins, lobby=lobby
    )
    row = {"champion": hero}
    with (
        ExitStack() as stack,
        patch.object(delivery, "query", return_value=(locations, [])) as query,
        patch.object(MediaIndex, "skin", side_effect=declared),
    ):
        client = Client(stack)
        client.lobby = SimpleNamespace(unique=_unread, bytes_read=0)
        _, _, pairs = delivery._resolve(
            args, client, row, catalog, kind, unique, keys=keys, archive=True
        )
    query.assert_called_once()
    return row, [n for n, _ in pairs]


class BatchContentTests(unittest.TestCase):
    def test_classic_selection_and_command_match_the_grouped_batch_folder(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, LAU_CONFIG_DIR=str(root / "config")))
        self.enterContext(
            patch.object(paths, "default_root", return_value=root / "out")
        )
        audio = root / "7.wem"
        audio.write_bytes(b"original")
        clip = Clip(
            dict(
                _clip(7).location,
                file=str(audio),
                sha256=sha256(b"original").hexdigest(),
            ),
            audio.read_bytes,
        )
        scope = {
            "champion": "Jade_Lux",
            "hero": {"name": "Classic Lux", "special": True},
            "prime": {"name": "Lux"},
            "skin_names": {"302": "Star"},
        }

        def locate(args, row):
            row.update(locale="en_US", scope=scope)
            return {7: [clip]}, []

        item = {
            "scope": {
                "library": "recorded",
                "champion": "Jade_Lux",
                "locale": "en_US",
                "skin_ids": [302],
            },
            "id": 7,
            "stamp": "recorded",
            "source": clip.location["source"],
        }
        options = {
            "client": root,
            "champion": "Jade_Lux",
            "locale": "en_US",
            "skin_ids": [302],
            "offline": True,
            "unified": True,
            "media": True,
        }
        payload = {
            "kind": "selection",
            "action": "export",
            "format": "wem",
            "organized": True,
            "include_version": False,
            "naming_language": "zh",
            "items": [item],
            "output": str(root / "selected"),
        }
        expected = Path("en_US/Lux/经典召唤师峡谷/Star")
        with (
            patch.object(selection, "checked_request", return_value=Request(**options)),
            patch.object(selection, "prepare", side_effect=lambda args: args),
            patch.object(delivery, "prepare", side_effect=lambda args: args),
            patch.object(delivery, "query_offline", side_effect=locate),
            patch.object(collection, "query_offline", side_effect=locate),
        ):
            for name, changes, folder in (
                ("selected", {}, expected),
                ("separate", {"separate": True}, Path("en_US/Classic Lux · 经典/Star")),
            ):
                with self.subTest(layout=name):
                    request = dict(payload, output=str(root / name), **changes)
                    (preview,) = selection.preview(dict(request, item=item))
                    self.assertEqual(Path(preview["folder"]), folder)
                    result = selection.execute(request)
                    self.assertEqual(result["status"], "ok", result)
                    (saved,) = (root / name).rglob("*.wem")
                    self.assertEqual(saved.relative_to(root / name).parent, folder)
                    self.assertEqual(saved.read_bytes(), b"original")
            for name, names, folder in (
                ("cli", None, expected),
                ("old", {"hero": "Old", "302": "Old Skin"}, Path("en_US/Old/Old Skin")),
            ):
                with self.subTest(layout=name):
                    args = Request(
                        **options,
                        export=root / name,
                        organized=True,
                        format="wem",
                        layout_names=names,
                        include_version=False,
                        naming_language="zh",
                    )
                    result = run_prepared(args, None, cli=True)
                    self.assertEqual(result["status"], "ok", result)
                    (saved,) = (root / name).rglob("*.wem")
                    self.assertEqual(saved.relative_to(root / name).parent, folder)

    def test_selection_union_before_counting_shared_positions(self):
        for skins, start, end, all_count in [
            ([2], 100, 120, 100),
            ([0, 1, 2, 3], 0, 220, 220),
            ([1], 0, 0, 100),
        ]:
            with self.subTest(skins=skins):
                row, selected = _scope(skins)
                self.assertEqual(selected, list(range(start, end)))
                self.assertEqual(
                    (row["positions"], row["shared_positions"]),
                    (end - start, all_count - (end - start)),
                )
                if not selected:
                    self.assertEqual(row["reason_code"], "batch_shared_only")
                _, full = _scope(skins, unique=False)
                self.assertEqual(len(full), all_count)
                self.assertTrue(set(selected) <= set(full))

    def test_classic_keeps_selected_lobby_even_when_all_game_audio_is_shared(self):
        for kind, wanted in [
            (None, [301, 302, 303]),
            ("VO", [301, 302]),
            ("SFX", [303]),
            ("MUS", []),
        ]:
            with self.subTest(kind=kind):
                row, selected = _scope([0], classic=True, lobby=True, kind=kind)
                self.assertEqual(selected, wanted)
                self.assertEqual(row["lobby_positions"], len(wanted))
                self.assertEqual(
                    row["shared_positions"], 100 if kind in (None, "SFX") else 0
                )
                if not wanted:
                    self.assertEqual(row["reason_code"], "batch_no_audio_match")
        self.assertEqual(_scope([0], classic=True)[1], [])
        self.assertEqual(
            _scope([0], classic=True, lobby=True, keys={(301, "SFX/301.bnk")})[1], [301]
        )

    def test_library_only_ignores_old_export_options(self):
        payload = {
            "action": "archive",
            "scope": {"client": str(Path.cwd()), "locale": "zh_CN"},
            "targets": [{"id": "Annie", "skins": [1]}],
            "filter": "VO",
            "lobby": True,
            "unique_only": True,
        }
        for request in (
            payload,
            dict(
                payload,
                output="relative",
                format="both",
                sample_format="pcm24",
                hardlink=True,
                organized=True,
                group_event=True,
            ),
        ):
            args, planned, executor = batch._plan(request, None, None)
            self.assertEqual(
                (planned, executor.kind, executor.action), (1, "VO", "archive")
            )
            self.assertIsNone(executor.products)
            self.assertFalse(args.export or args.hardlink or args.group_event)
            self.assertEqual(args.lobby_kinds, ("choose", "ban"))
            self.assertTrue(executor.unique_only)
