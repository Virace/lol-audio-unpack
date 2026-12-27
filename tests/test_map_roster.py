"""CDN 地图流量提醒所需的名单信息。"""

import unittest
from types import SimpleNamespace

from lol_audio_unpack.lookup.game_files import GameFiles
from lol_audio_unpack.web.sources import open_game


class MapRosterTests(unittest.TestCase):
    def test_map_sizes_follow_voice_without_reading_bundles(self):
        # 地图 22 取自工作台契约的 GAME 71598DE0893FA296，另加无法完整计量的对照。
        sizes = {
            "Common": 100,
            "Common.zh_CN": 200,
            "Map22": 2_752_779_717,
            "Map22.zh_CN": 165_682_656,
            "Map22.en_US": 146_579_614,
            "Map11": 2**53 - 1,
            "Map11.zh_CN": 1,
        }
        files = [
            SimpleNamespace(
                name=f"DATA/FINAL/Maps/Shipping/{name}.wad.client", id=name, size=size
            )
            for name, size in sizes.items()
        ]
        root = GameFiles("game", {}, files, None, prefetch=None).root
        locales = ["zh_CN", "en_US"]
        for locale, expected in [
            ("zh_CN", {0: None, 11: None, 22: 2_918_462_373}),
            ("en_US", {22: 2_899_359_331}),
        ]:
            with self.subTest(locale=locale):
                rows = open_game(root, locale, locales)["entries"]
                self.assertEqual([row["number"] for row in rows], list(expected))
                for row in rows:
                    size = expected[row["number"]]
                    if size is None:
                        self.assertNotIn("wad_bytes", row)
                    else:
                        self.assertEqual(row.get("wad_bytes"), size)
