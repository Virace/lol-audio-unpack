"""独立签名样例覆盖首次预览查找、跨线路防回退和自动发行的密钥交接。"""

import json
import sys
import unittest
from base64 import b64encode
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from lol_audio_unpack.updates import check, manifest, network
from lol_audio_unpack.updates.service import _fresh

TOOLS = Path(__file__).resolve().parents[1] / "tools"
with patch.object(sys, "path", [str(TOOLS), *sys.path]):
    import release_update


class UpdateReleaseTests(unittest.TestCase):
    def setUp(self):
        self.key = Ed25519PrivateKey.generate()
        self.public = self.key.public_key().public_bytes_raw()
        self.install = check.Installation("4.0.0-pre.1", "win-amd64", "full")
        with patch.object(check, "PUBLIC_KEYS", (self.public,)):
            self.checker = check.Checker(self.install)

    def sample(self, version="4.0.0-pre.2", revision=1):
        text = (TOOLS / "examples/update-example.json").read_text(encoding="utf-8")
        payload = json.loads(text.replace("4.1.0", version))["payload"]
        now = datetime.now(UTC)
        payload.update(
            channel="preview" if "-" in version else "stable",
            revision=revision,
            published_at=(now - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            expires_at=(now + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        )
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

    def test_preview_without_stable_release(self):
        state = _fresh(self.install)
        index = "https://raw.githubusercontent.com/Virace/lol-audio-unpack/refs/heads/lau-updates/preview.json"
        download = "https://github.com/Virace/lol-audio-unpack/releases/download/v4.0.0-pre.2/lol-audio-unpack-4.0.0-pre.2-win-amd64-full.zip"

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

    def test_mirror_cannot_replace_newer_preview(self):
        state = _fresh(self.install)
        current = self.sample("4.0.0-pre.3", 2)
        state["baselines"]["preview"] = current.decode()
        state["route"]["selected"] = "cnb"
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
