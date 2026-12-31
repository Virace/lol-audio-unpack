"""终端和工作台预选共用的 CDN 边界。只替换远端响应，不访问用户缓存和安装。"""

import io
import json
import os
import sys
import unittest
from contextlib import chdir
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from riotmanifest import Chunk
from urllib3 import HTTPResponse
from urllib3.exceptions import HTTPError, NewConnectionError

from lol_audio_unpack import cli_actions, cli_cdn
from lol_audio_unpack.app import Request, paths
from lol_audio_unpack.app.tasks import targets
from lol_audio_unpack.lookup.game_files import GameFiles
from lol_audio_unpack.messages import error_fields
from lol_audio_unpack.web import cdn_http, manifest_versions, riot_transport
from lol_audio_unpack.web.cdn_cache import CdnCache
from lol_audio_unpack.web.manifest_input import resolve_source
from lol_audio_unpack.web.manifest_sessions import check_cancelled, fork_readers
from lol_audio_unpack.web.riot_cdn import GameManifest, _packages

GAME = "71598DE0893FA296"
LCU = "02E01938AE89B069"
BUNDLES = "https://lol.secure.dyn.riotcdn.net/channels/public/bundles/"


def response(body, status=200):
    return HTTPResponse(
        status=status,
        headers={"Content-Length": str(len(body))},
        body=io.BytesIO(body),
        preload_content=False,
    )


class ManifestInputs(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(
            patch.dict(os.environ, LAU_CONFIG_DIR=str(self.root / "config"))
        )
        self.enterContext(
            patch.object(paths, "default_root", return_value=self.root / "output")
        )
        self.get = self.enterContext(patch.object(cdn_http.HTTP, "request"))

    def test_file_or_id_and_whole_input_checked_before_download(self):
        with chdir(self.root):
            Path(GAME).write_bytes(b"from file")
            Path("empty").touch()
            alone = resolve_source(game_manifest=GAME.lower())
            self.assertEqual(alone.reuse_key, (GAME, None))
            for left, right, expected in [
                ("./" + GAME, LCU, (b"from file", LCU)),
                (LCU, "./" + GAME, (LCU, b"from file")),
            ]:
                pair = resolve_source(game_manifest=left, lcu_manifest=right)
                self.assertEqual((pair.game, pair.lcu), expected)
                self.assertIsNone(pair.reuse_key)
            explicit = resolve_source(
                game_manifest=GAME, lcu_manifest=LCU, bundle_url=BUNDLES
            )
            self.assertIsNone(explicit.reuse_key)
            for options, role in [
                ({"game_manifest": GAME, "lcu_manifest": "empty"}, "LCU"),
                ({"game_manifest": "missing", "lcu_manifest": LCU}, "GAME"),
                ({"game_manifest": GAME, "lcu_manifest": GAME.lower()}, "GAME + LCU"),
                ({"cdn": "16.24", "bundle_url": BUNDLES + "../releases"}, "Bundle URL"),
            ]:
                with self.subTest(options=options):
                    with (
                        self.assertRaises(ValueError) as issue,
                        cli_cdn.open_source(**options),
                    ):
                        self.fail("不得打开错误来源")
                    self.assertEqual(
                        error_fields(issue.exception)["error_params"]["role"], role
                    )
        self.get.assert_not_called()

    def test_selection_matches_exact_patch_and_drops_stale_pbe(self):
        table = {
            "live": [{"patch": "16.24", "gameId": GAME, "lcuId": LCU}],
            "pbe": {"patch": "16.24", "gameId": "0" * 16, "lcuId": "1" * 16},
        }
        raw = json.dumps(table).encode()
        self.get.return_value = response(raw)
        with patch.object(manifest_versions, "time", return_value=10):
            events = []
            self.assertEqual(
                cli_cdn.versions(on_progress=events.append)["network_bytes"], len(raw)
            )
            self.assertEqual(events[-1]["network_bytes"], len(raw))
            self.assertEqual(resolve_source(cdn="16.24").reuse_key, (GAME, LCU))
            self.assertEqual(resolve_source(cdn="pbe").reuse_key, ("0" * 16, "1" * 16))
            with self.assertRaises(ValueError) as miss:
                resolve_source(cdn="16.23")
            self.assertEqual(
                error_fields(miss.exception)["error_code"], "cdn_version_not_found"
            )
            self.get.assert_called_once()
        self.get.side_effect = OSError("offline")
        stale = cli_cdn.versions()
        self.assertTrue(stale["stale"])
        self.assertEqual([p["channel"] for p in stale["pairs"]], ["live"])
        selected = resolve_source(cdn="16.24")
        self.assertTrue(selected.stale)
        self.assertEqual(selected.versions["pairs"], stale["pairs"])
        for patch_name in ("pbe", "16.23"):
            with self.assertRaises(ValueError) as miss:
                resolve_source(cdn=patch_name)
            self.assertEqual(
                error_fields(miss.exception)["error_code"], "cdn_versions_unavailable"
            )

    def test_failed_refresh_and_valid_empty_table_have_different_results(self):
        self.get.side_effect = [OSError("offline"), response(b'{"live":[],"pbe":null}')]
        with self.assertRaises(ValueError) as issue:
            cli_cdn.versions()
        self.assertEqual(
            error_fields(issue.exception)["error_code"], "cdn_versions_unavailable"
        )
        listing = cli_cdn.versions()
        self.assertEqual(
            (listing["status"], listing["pairs"], listing["stale"]), ("ok", [], False)
        )

    def test_progress_counts_actual_bytes_including_a_retried_short_read(self):
        self.get.side_effect = [response(b"abc"), response(b"abcdefg")]
        sizes = []

        def read(reply, remaining):
            data = reply.read()
            if len(data) < 7:
                raise cdn_http.ShortRead
            return data

        with patch.object(cdn_http, "_backoff"):
            result = cdn_http.fetch(
                cdn_http.HTTP,
                BUNDLES,
                {},
                check_cancelled,
                read,
                self.fail,
                on_transfer=sizes.append,
            )
        self.assertEqual(result, b"abcdefg")
        self.assertEqual(sizes, [3, 7])

    def test_real_build_must_match_the_selected_patch(self):
        choice = GameManifest(
            SimpleNamespace(version="16.24.8469498"),
            {},
            ["zh_CN"],
            SimpleNamespace(version="16.24.848.5056"),
        )
        choice.check_patch("16.24")
        with self.assertRaises(ValueError) as issue:
            choice.check_patch("16.23")
        params = error_fields(issue.exception)["error_params"]
        self.assertEqual(params["requested"], "16.23")
        self.assertEqual(params["game_version"], "16.24.8469498")
        self.assertEqual(params["lcu_version"], "16.24.848.5056")

    def test_unwritable_cache_stops_writes_for_this_read_only(self):
        cache = CdnCache()
        with patch.object(
            cache.chunks, "_connect", side_effect=PermissionError
        ) as connect:
            with fork_readers():
                cache.chunks.put({"a": b"first"})
                cache.chunks.put({"b": b"second"})
                self.assertEqual(connect.call_count, 1)
                cache.manifests.put({GAME: b"another cache"})
                self.assertEqual(cache.manifests.get([GAME]), {GAME: b"another cache"})
            with fork_readers():
                cache.chunks.put({"a": b"retry"})
            self.assertEqual(connect.call_count, 2)


class CdnExecution(unittest.TestCase):
    def test_empty_wads_are_reported_without_enabling_their_locales(self):
        # 只验证清单声明到名单和预检的边界，不把受控空包当作真实游戏版本。
        sizes = {
            "Map11": 100,
            "Map11.zh_CN": 90,
            "Map11.en_US": 0,
            "Map22": 0,
            "Map22.zh_CN": 0,
            "Map33": 80,
            "Map33.zh_CN": 0,
            "Map44": 0,
            "Map44.ja_JP": 70,
        }
        files = {}
        for stem, size in sizes.items():
            name = f"DATA/FINAL/Maps/Shipping/{stem}.wad.client"
            files[name] = SimpleNamespace(
                name=name, size=size, chunk_count=int(size > 0), link=False
            )
        archives, locales = _packages(SimpleNamespace(files=files))
        self.assertEqual(locales, ["zh_CN"])
        root = GameFiles("game", {}, archives, self.fail, prefetch=self.fail).root
        result = cli_actions._list_maps(root, "zh_CN")
        self.assertEqual([row["number"] for row in result["maps"]], [11])
        self.assertEqual(
            [(row["map"], row["error_code"]) for row in result["issues"]],
            [(n, "game_archive_empty") for n in (22, 33, 44)],
        )
        request = Request(client=root, unified=True, all_maps=True, locale="zh_CN")
        self.assertEqual(
            set(targets(request, None)), {"map-11", "map-22", "map-33", "map-44"}
        )

    def test_map_confirmation_only_reads_selected_voice_declarations(self):
        # 22 取自 16.24 简中 GAME。其余覆盖 Common 和 2 GiB 边界，不是游戏样本。
        sizes = {
            "Map22": 2_752_779_717,
            "Map22.zh_CN": 165_682_656,
            "Map11": 2**31 - 2,
            "Map11.zh_CN": 1,
            "Map11.en_US": 2,
            "Common": 2**31,
            "Common.zh_CN": 1,
        }
        files = [
            SimpleNamespace(
                name=f"DATA/FINAL/Maps/Shipping/{name}.wad.client", size=size
            )
            for name, size in sizes.items()
        ]
        root = GameFiles("game", {}, files, self.fail, prefetch=self.fail).root
        source = cli_cdn.Source(root, None, "zh_CN", False, None)
        for target in (
            {"map": 22},
            {"target": ["Urgot:23", "map:22"]},
            {"all_maps": True},
            {"all_maps": True, "all_champions": True},
        ):
            request = Request(client=root, **target)
            with self.subTest(target=target):
                with self.assertRaises(ValueError) as issue:
                    source.confirm(request)
                self.assertEqual(
                    error_fields(issue.exception)["error_params"],
                    {"maps": [22], "wad_bytes": 2_918_462_373},
                )
                source.confirm(request, allow_large_download=True)
        source.confirm(Request(client=root, map=0))
        source.confirm(Request(client=root, map=11))
        source.locale = "en_US"
        request = Request(client=root, map=11)
        with (
            patch.object(sys, "stdin", io.StringIO("n\ny\n")),
            patch.object(sys, "stderr", io.StringIO()),
        ):
            with self.assertRaises(KeyboardInterrupt):
                source.confirm(request, interactive=True)
            source.confirm(request, interactive=True)

    def test_a_failed_chunk_is_not_a_service_failure(self):
        source = riot_transport.BundleSource(cache=CdnCache())
        manifest = SimpleNamespace(
            chunk_locations=lambda n: [Chunk(n, b, n * 50, 50, 100) for b in (9, 10)]
        )

        def failed(n, exc, length=50, bundle=9):
            def fetch(base, resource, check, **kwargs):
                check()
                raise exc

            with (
                source.waiting(manifest, {n}, self.fail),
                patch.object(riot_transport, "_fetch", fetch),
                self.assertRaises(HTTPError),
            ):
                source(bundle, n * 50, length)

        with fork_readers():
            failed(1, NewConnectionError(None, "offline"), length=100)
            failed(1, NewConnectionError(None, "retry"))
            check_cancelled()
            failed(1, NewConnectionError(None, "second replica"), bundle=10)
            check_cancelled()
            failed(2, HTTPError("range"))
            failed(3, NewConnectionError(None, "offline"))
            check_cancelled()
            failed(4, NewConnectionError(None, "offline"))
            with self.assertRaises(ValueError) as issue:
                check_cancelled()
            self.assertEqual(
                error_fields(issue.exception)["error_code"], "cdn_service_unavailable"
            )
        with fork_readers():
            check_cancelled()
