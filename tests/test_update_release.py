"""独立签名样例覆盖首次预览查找、跨线路防回退和自动发行的密钥交接。"""

import errno
import json
import os
import sys
import unittest
from base64 import b64encode
from contextlib import nullcontext
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from lol_audio_unpack.updates import check, manifest, network, service
from lol_audio_unpack.updates.service import _fresh

TOOLS = Path(__file__).resolve().parents[1] / "tools"
with patch.object(sys, "path", [str(TOOLS), *sys.path]):
    import release_plan
    import release_update
    import workbench_releases as web


class UpdateReleaseTests(unittest.TestCase):
    def test_ci_waits_once_for_public_release_list_before_locking(self):
        url = "https://api.github.com/repos/Virace/lol-audio-unpack-workbench/releases?per_page=100&page=1"
        headers = {"X-RateLimit-Reset": "1100", "X-RateLimit-Remaining": "0"}
        limited = HTTPError(url, 403, "Forbidden", headers, None)
        with (
            patch.dict(os.environ, GITHUB_ACTIONS="true"),
            patch("time.time", return_value=1000),
            patch("time.sleep") as sleep,
            patch.object(web, "build_opener") as build,
        ):
            opening = build.return_value.open
            response = MagicMock(status=200)
            response.read.return_value = b"[]"
            opening.side_effect = [limited, nullcontext(response)]
            self.assertEqual(web.download_public(url, 32), b"[]")
            sleep.assert_called_once()
            self.assertGreater(sleep.call_args.args[0], 100)
            self.assertEqual(
                [c.args[0].full_url for c in opening.call_args_list], [url, url]
            )
            opening.side_effect = [limited, limited]
            with self.assertRaisesRegex(ValueError, "限流"):
                web.download_public(url, 32)
            sleep.reset_mock()
            opening.side_effect = limited
            with self.assertRaisesRegex(ValueError, "限流"):
                web.download_public("https://github.com/example.zip", 32)
            with (
                patch.dict(os.environ, GITHUB_ACTIONS="false"),
                self.assertRaisesRegex(ValueError, "限流"),
            ):
                web.download_public(url, 32)
            sleep.assert_not_called()

    def setUp(self):
        self.key = Ed25519PrivateKey.generate()
        self.public = self.key.public_key().public_bytes_raw()
        self.install = check.Installation("4.0.0-pre.1", "win-amd64")
        with patch.object(check, "PUBLIC_KEYS", (self.public,)):
            self.checker = check.Checker(self.install)

    def sample(self, version="4.0.0-pre.2", revision=1):
        text = (TOOLS / "examples/update-example.json").read_text(encoding="utf-8")
        payload = json.loads(text.replace("4.1.0", version))["payload"]
        payload.update(
            channel="preview" if "-" in version else "stable",
            revision=revision,
            published_at="2026-01-01T00:00:00Z",
        )
        return self.signed(payload)

    def signed(self, payload):
        content = json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        signature = self.key.sign(b"lol-audio-unpack/update/v1\0" + content.encode())
        return json.dumps(
            {
                "payload": payload,
                "key_id": sha256(self.public).hexdigest(),
                "signature": b64encode(signature).decode(),
            }
        ).encode()

    def test_one_archive_per_platform(self):
        names = [
            "lol-audio-unpack-4.0.0-pre.2-win-amd64.zip",
            "lol-audio-unpack-4.0.0-pre.2-linux-x86_64.tar.gz",
            "lol-audio-unpack-4.0.0-pre.2-macos-arm64.tar.gz",
        ]
        plan = release_plan.Plan("v4.0.0-pre.2", "", Path("input"))
        self.assertCountEqual(plan.files, names)
        payload = json.loads(self.sample())["payload"]
        self.assertCountEqual([a["filename"] for a in payload["assets"]], names)
        self.assertTrue(all(a["package"] == "full" for a in payload["assets"]))
        for index, name in enumerate(names):
            for suffix in ("-full", "-cli"):
                wrong = name.replace(".zip", suffix + ".zip").replace(
                    ".tar.gz", suffix + ".tar.gz"
                )
                with self.subTest(file=wrong), self.assertRaises(ValueError):
                    release_plan.check_names(plan.server, [*names, wrong])
            for update in (
                {"filename": names[(index + 1) % 3]},
                {"filename": wrong},
                {"platform": "win-arm64"},
                {"package": "cli"},
            ):
                assets = payload["assets"].copy()
                assets[index] = dict(assets[index], **update)
                with self.subTest(change=update), self.assertRaises(ValueError):
                    manifest.verify(
                        self.signed(dict(payload, assets=assets)),
                        self.checker.keys,
                        channel="preview",
                        previous=None,
                    )

    def test_web_trial_and_pre1_cannot_publish(self):
        trial = release_plan.Plan("v4.0.0-pre.2", "1.5.0", Path("input"))
        with patch.object(release_plan, "gh") as gh:
            with self.assertRaises(ValueError):
                release_plan.publish(trial, Path("dist"))
            with self.assertRaises(ValueError):
                release_plan.Plan("v4.0.0-pre.1", "", Path("input"))
            gh.assert_not_called()

    def test_publish_stops_before_uploading_on_conflict(self):
        plan = release_plan.Plan("v4.0.0-pre.2", "", Path("input"))
        info = {"assets": {plan.files[-1]: "sha256:" + "0" * 64}}
        with (
            patch.object(release_plan, "check_packages", return_value={"web": "1.5.0"}),
            patch.object(release_plan, "release", return_value=info),
            patch.object(release_plan, "_attached_lock", return_value=None),
            patch.object(release_plan, "checksum", return_value="1" * 64),
            patch.object(release_plan, "gh") as gh,
            self.assertRaises(ValueError),
        ):
            release_plan.publish(plan, Path("dist"))
        gh.assert_not_called()

    def test_preview_without_stable_release(self):
        state = _fresh(self.install)
        index = "https://raw.githubusercontent.com/Virace/lol-audio-unpack/refs/heads/lau-updates/preview.json"
        download = "https://github.com/Virace/lol-audio-unpack/releases/download/v4.0.0-pre.2/lol-audio-unpack-4.0.0-pre.2-win-amd64.zip"

        def fetch(url, *, size=None):
            if url == index and size is None:
                return self.sample()
            if url == download and size == 1000002:
                return None
            raise manifest.Missing(url)

        with patch.object(network, "fetch", side_effect=fetch) as request:
            result = self.checker.inspect(state, online=True)
            self.assertEqual(result[0], "available")
            self.assertEqual(result[2]["download_url"], download)
            self.assertEqual(self.checker.inspect(state, online=False), result)
            self.assertEqual(request.call_count, 2)

    def test_two_launchers_share_platform_download_and_history(self):
        data = self.sample("4.0.0-pre.3")
        for system, suffix, index in (
            ("win-amd64", ".zip", 2),
            ("linux-x86_64", ".tar.gz", 4),
            ("macos-arm64", ".tar.gz", 6),
        ):
            constants = SimpleNamespace(
                LAU_SERVER_VERSION="4.0.0-pre.2",
                LAU_PLATFORM=system,
                LAU_PACKAGE="full",
            )
            name = f"lol-audio-unpack-4.0.0-pre.3-{system}{suffix}"
            url = (
                "https://github.com/Virace/lol-audio-unpack/releases/download/v4.0.0-pre.3/"
                + name
            )
            with (
                self.subTest(system=system),
                patch.object(sys, "frozen", True, create=True),
                patch.dict(sys.modules, BUILD_CONSTANTS=constants),
                patch.object(check, "PUBLIC_KEYS", (self.public,)),
                patch.object(network, "fetch", side_effect=[data, None]) as fetch,
                patch.object(sys, "executable", "lau"),
            ):
                cli = check.installed()
                state = _fresh(cli)
                check.Checker(cli).inspect(state, online=True)
                fetch.assert_called_with(url, size=1000000 + index)
                with patch.object(sys, "executable", "lau-web"):
                    web = check.installed()
                    self.assertEqual(web.identity, cli.identity)
                    status = service.Updates(web)._snapshot(state)[0]
                self.assertEqual(status["package"], "full")
                self.assertEqual(
                    status["asset"],
                    {
                        "filename": name,
                        "bytes": 1000000 + index,
                        "sha256": str(index) * 64,
                        "download_url": url,
                    },
                )
                self.assertEqual(fetch.call_count, 2)
                constants.LAU_PACKAGE = "cli"
                self.assertIsNone(check.installed())

    def test_same_server_and_older_release_do_not_offer_downloads(self):
        install = check.Installation("4.0.0-pre.3", "win-amd64")
        self.checker.install = install
        with patch.object(
            network, "fetch", side_effect=[self.sample(), self.sample(install.version)]
        ) as fetch:
            with self.assertRaises(manifest.Rollback):
                self.checker.inspect(_fresh(install), online=True)
            status = self.checker.inspect(_fresh(install), online=True)
            self.assertEqual(status[:3], ("up_to_date", None, None))
            self.assertEqual(fetch.call_count, 2)

    def test_long_gap_keeps_manifest_but_requires_daily_recheck(self):
        for current, version in (("4.0.0", "4.1.0"), ("4.0.0-pre.1", "4.0.0-pre.2")):
            install = check.Installation(current, "win-amd64")
            data = self.sample(version, 3)
            self.assertNotIn("expires_at", json.loads(data)["payload"])
            state = _fresh(install)
            with (
                self.subTest(version=version),
                patch.object(check, "PUBLIC_KEYS", (self.public,)),
                patch.object(manifest, "datetime", wraps=datetime) as clock,
                patch.object(check, "time") as checked,
                patch.object(service, "time") as local,
                patch.object(network, "fetch", return_value=data) as fetch,
            ):
                updates = service.Updates(install)
                start = datetime(2026, 1, 2, tzinfo=UTC)
                clock.now.return_value = start
                checked.return_value = start.timestamp()
                initial = updates.checker.inspect(state, online=True)
                self.assertEqual(initial[0], "available")
                self.assertEqual(
                    initial[2]["filename"],
                    f"lol-audio-unpack-{version}-win-amd64.zip",
                )
                local.return_value = start.timestamp() + 86399
                self.assertEqual(updates._snapshot(state)[0]["asset"], initial[2])
                local.return_value += 1
                stale = updates._snapshot(state)[0]
                self.assertTrue(stale["stale"])
                self.assertIsNone(stale["asset"])
                later = datetime(2031, 1, 1, tzinfo=UTC)
                clock.now.return_value = later
                checked.return_value = local.return_value = later.timestamp()
                for target in (state, _fresh(install)):
                    self.assertEqual(
                        updates.checker.inspect(target, online=True), initial
                    )
                    self.assertEqual(updates._snapshot(target)[0]["asset"], initial[2])
                self.assertEqual(fetch.call_count, 6)
                fetch.side_effect = OSError(errno.ENETUNREACH, "offline")
                state["pending"] = "retry"
                with patch.object(
                    service, "_transaction", return_value=nullcontext(state)
                ):
                    updates._run(state.copy(), "retry", None)
                status = updates._snapshot(state)[0]
                self.assertEqual(status["result"], "offline")
                self.assertIsNone(status["asset"])
                self.assertEqual(state["baselines"][install.channel], data.decode())

    def test_signed_history_rejects_conflicts_and_bad_packages(self):
        previous = self.sample(revision=3)
        payload = json.loads(previous)["payload"]
        invalid = [
            (previous.replace(b'"revision": 3', b'"revision": 4'), ValueError),
            (self.sample(revision=2), manifest.Rollback),
            (self.sample("4.0.0-pre.1", 4), manifest.Rollback),
            (self.signed(dict(payload, notes="changed")), manifest.Rollback),
            (
                self.signed(dict(payload, assets=payload["assets"][:-1])),
                manifest.Missing,
            ),
        ]
        for field, value in (
            ("filename", "wrong.zip"),
            ("bytes", 0),
            ("sha256", "f" * 64),
        ):
            assets = [
                dict(payload["assets"][0], **{field: value}),
                *payload["assets"][1:],
            ]
            invalid.append(
                (
                    self.signed(dict(payload, assets=assets, revision=4)),
                    manifest.Rollback if field == "sha256" else ValueError,
                )
            )
        for data, exc in invalid:
            with self.subTest(error=exc), self.assertRaises(exc):
                manifest.verify(
                    data, self.checker.keys, channel="preview", previous=previous
                )

    def test_reissue_keeps_identical_signed_bytes(self):
        previous = self.sample(revision=7)
        payload = json.loads(previous)["payload"]
        folder = MagicMock()
        with (
            patch.object(
                release_update, "project_version", return_value=payload["version"]
            ),
            patch.object(release_update, "read_bytes", return_value=previous),
            patch.object(
                release_update, "prepare", return_value=dict(payload, revision=8)
            ) as prepare,
            patch.object(release_update, "sign") as sign,
        ):
            release_update.issue(
                folder, payload["build"]["commit"], self.checker.keys, self.key
            )
            self.assertFalse(hasattr(prepare.call_args.args[0], "expires_at"))
            sign.assert_not_called()
            (folder / "lau-update.json").write_bytes.assert_called_once_with(previous)

    def test_mirror_cannot_replace_newer_preview(self):
        state = _fresh(self.install)
        current = self.sample("4.0.0-pre.3", 2)
        state["baselines"]["preview"] = current.decode()
        state.update(success=100, expires=86500, checked={"preview": "preview"})
        service._settings(state, {}, ("cnb", None))
        self.assertFalse(state["checked"])
        self.assertFalse(state["success"])
        with (
            patch.object(network, "CNB_READY", True),
            patch.object(network, "fetch", return_value=self.sample()) as request,
        ):
            with self.assertRaises(manifest.Rollback):
                self.checker.inspect(state, online=True)
            request.assert_called_once_with(
                "https://cnb.cool/Virace-OpenSource/lol-audio-unpack/-/git/raw/lau-updates/preview.json"
            )
        self.assertEqual(state["baselines"]["preview"], current.decode())
        self.assertFalse(state["success"])

    def test_missing_download_does_not_advance_history(self):
        state = _fresh(self.install)
        previous = self.sample()
        state["baselines"]["preview"] = previous.decode()
        newer = self.sample("4.0.0-pre.3", 2)
        with (
            patch.object(
                network, "fetch", side_effect=[newer, manifest.Missing("404")]
            ),
            self.assertRaises(manifest.Missing),
        ):
            self.checker.inspect(state, online=True)
        self.assertEqual(state["baselines"]["preview"], previous.decode())
        self.assertFalse(state["success"])

    def test_outdated_build_cannot_advance_index(self):
        prior = self.sample("4.0.0-pre.10", 8)
        with self.assertRaises(ValueError):
            release_update.revision(prior, self.checker.keys, "preview", "4.0.0-pre.9")
        with self.assertRaises(ValueError):
            release_update.revision(prior, self.checker.keys, "stable", "4.0.0")
        self.assertEqual(
            release_update.revision(
                prior, self.checker.keys, "preview", "4.0.0-pre.11"
            ),
            9,
        )

    def test_release_key_matches_client_and_excludes_example(self):
        keys = release_update.public_keys()
        self.assertTrue(keys)
        with self.assertRaises(ValueError):
            manifest.verify(
                (TOOLS / "examples/update-example.json").read_bytes(),
                keys,
                channel="stable",
                previous=None,
            )
