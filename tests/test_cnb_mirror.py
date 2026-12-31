"""三件镜像使用受控传输，任何失败都不得把未核验的下载写进索引。"""

import json
import os
import sys
import unittest
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from unittest.mock import MagicMock, patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from lol_audio_unpack.updates import manifest

with patch.object(
    sys, "path", [str(Path(__file__).resolve().parents[1] / "tools"), *sys.path]
):
    import cnb_mirror as mirror
    import cnb_transport
    import release_update
    from sign_update import sign


class MirrorTests(unittest.TestCase):
    def setUp(self):
        self.tag = "v4.0.0-pre.2"
        self.commit = "a" * 40
        self.names = [
            "lol-audio-unpack-4.0.0-pre.2-win-amd64.zip",
            "lol-audio-unpack-4.0.0-pre.2-linux-x86_64.tar.gz",
            "lol-audio-unpack-4.0.0-pre.2-macos-arm64.tar.gz",
        ]
        self.data = {name: name.encode() for name in self.names}
        self.record = {
            "server": self.tag[1:],
            "server_commit": self.commit,
            "web": "1.4.0",
        }
        lock = "lol-audio-unpack-4.0.0-pre.2-workbench.json"
        self.data[lock] = json.dumps(self.record).encode()
        self.source = {
            "id": 9,
            "tag_name": self.tag,
            "name": "Test",
            "body": "notes",
            "published_at": "2026-01-01T00:00:00Z",
            "draft": False,
            "prerelease": True,
            "assets": [
                {
                    "name": name,
                    "browser_download_url": f"{mirror.GITHUB}/releases/download/{self.tag}/{name}",
                    "state": "uploaded",
                    "size": len(data),
                    "digest": "sha256:" + sha256(data).hexdigest(),
                }
                for name, data in self.data.items()
            ],
        }
        self.target = {
            "id": "1",
            "tag_name": self.tag,
            "tag_commitish": "refs/tags/" + self.tag,
            "prerelease": True,
            "draft": False,
            "is_latest": False,
            "assets": [],
        }
        self.client = MagicMock()
        self.client.api.side_effect = lambda path, **kw: (
            self.target
            if path
            else {"id": "2136884225387667456", "visibility_level": "Public"}
        )
        tag = self.enterContext(patch.object(mirror, "Tag")).return_value
        tag.commit = self.commit
        tag.ref = self.target["tag_commitish"]
        tag.exists.return_value = True
        self.enterContext(patch.object(mirror, "github", return_value=self.source))
        self.enterContext(
            patch.object(
                mirror,
                "download_public",
                side_effect=lambda url, limit: self.data[url.rsplit("/", 1)[1]],
            )
        )
        # 这里仅隔离工作台发布源的校验，仍必须回读同次锁并与签名中的摘要比对。
        self.enterContext(patch.object(mirror, "validate_lock"))
        self.opener = self.enterContext(
            patch.object(cnb_transport, "build_opener")
        ).return_value
        self.opener.open.side_effect = self.readback
        self.enterContext(patch("builtins.print"))

    def readback(self, url, timeout):
        result = BytesIO(self.data[url.rsplit("/", 1)[1]])
        result.status = 200
        return result

    def store(self, name):
        data = self.data[name]
        self.target["assets"].append(
            {
                "name": name,
                "size": len(data),
                "hash_algo": "sha256",
                "hash_value": sha256(data).hexdigest(),
                "browser_download_url": f"{mirror.CNB}/-/releases/download/{self.tag}/{name}",
            }
        )

    def test_pre1_is_read_only_and_keeps_all_six_original_names(self):
        historic = "v4.0.0-pre.1"
        commit = "44b2c48df7b911ae8867ff0d7e0d01e3c1fb9f2b"
        names = [
            f"lol-audio-unpack-4.0.0-pre.1-{system}-{kind}{suffix}"
            for system, suffix in (
                ("win-amd64", ".zip"),
                ("linux-x86_64", ".tar.gz"),
                ("macos-arm64", ".tar.gz"),
            )
            for kind in ("cli", "full")
        ]
        self.source.update(
            id=489937901,
            tag_name=historic,
            assets=[
                dict(
                    self.source["assets"][0],
                    name=name,
                    browser_download_url=f"{mirror.GITHUB}/releases/download/{historic}/{name}",
                )
                for name in names
            ],
        )
        mirror.Tag.return_value.commit = commit
        job = mirror.Mirror(self.client, historic)
        self.assertCountEqual([item.name for item in job.files], names)
        with self.assertRaises(ValueError):
            job.sync(True)
        self.client.api.assert_not_called()
        self.client.upload.assert_not_called()

    def test_timeout_after_upload_and_retry_write_once(self):
        for name in self.names[1:]:
            self.store(name)

        def timeout(release, name, data):
            self.assertEqual(
                (release, name, data), ("1", self.names[0], self.data[self.names[0]])
            )
            self.store(name)
            raise TimeoutError

        self.client.upload.side_effect = timeout
        for _ in range(2):
            mirror.Mirror(self.client, self.tag).sync(True)
        self.client.upload.assert_called_once()
        self.assertEqual(self.opener.open.call_count, 6)

    def test_source_and_destination_conflicts_stop_before_upload(self):
        missing = self.source["assets"].pop(0)
        with self.assertRaises(ValueError):
            mirror.Mirror(self.client, self.tag)
        self.source["assets"].append(missing)
        self.store(self.names[0])
        self.target["assets"][0]["hash_value"] = "0" * 64
        with self.assertRaises(ValueError):
            mirror.Mirror(self.client, self.tag).sync(True)
        self.client.upload.assert_not_called()

    def test_index_requires_original_lock_and_all_final_responses(self):
        for name in self.names:
            self.store(name)
        payload = json.loads(
            (
                Path(__file__).resolve().parents[1]
                / "tools/examples/update-example.json"
            ).read_text(encoding="utf8")
        )["payload"]
        payload.update(
            version=self.tag[1:],
            channel="preview",
            published_at=self.source["published_at"],
        )
        for asset, name in zip(payload["assets"], self.names, strict=True):
            asset.update(
                filename=name,
                bytes=len(self.data[name]),
                sha256=sha256(self.data[name]).hexdigest(),
            )
        payload["build"].update(commit=self.commit, web="1.4.0")
        key = Ed25519PrivateKey.generate()
        keys = {manifest.key_id(key.public_key()): key.public_key()}
        index = self.enterContext(patch.object(release_update, "Index")).return_value
        self.enterContext(
            patch.object(release_update, "check_source", return_value=self.tag)
        )
        self.enterContext(
            patch.object(release_update, "Client", return_value=self.client)
        )
        self.enterContext(patch.dict(os.environ, LAU_CNB_MIRROR_TOKEN="test"))
        index.previous = sign(payload, key)
        with self.assertRaises(ValueError):
            release_update.mirror_index(self.commit, keys)
        self.opener.open.assert_not_called()
        payload["build"]["lock_sha256"] = self.source["assets"][-1]["digest"][7:]
        index.previous = sign(payload, key)
        for status in (404, 200):
            response = BytesIO(b"x" * len(self.data[self.names[0]]))
            response.status = status
            self.opener.open.side_effect = [response]
            with self.assertRaises(ValueError):
                release_update.mirror_index(self.commit, keys)
        index.publish.assert_not_called()
        self.opener.open.side_effect = self.readback
        release_update.mirror_index(self.commit, keys)
        index.publish.assert_called_once_with(index.previous)
