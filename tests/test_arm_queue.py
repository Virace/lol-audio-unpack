"""派发成功后，GitHub 的运行详情可能短暂返回 404。"""

import io
import json
import os
import runpy
import subprocess
import unittest
from pathlib import Path
from unittest.mock import Mock, patch


class ArmQueueTests(unittest.TestCase):
    def test_m2_invalid_json_retries_only_reads(self):
        script = (
            Path(__file__).resolve().parents[1] / ".github/scripts/codemagic_arm.py"
        )
        api = runpy.run_path(str(script))["api"]
        opener = Mock()

        def response(data):
            stream = io.BytesIO(data)
            stream.status = 200
            return stream

        with (
            patch.dict(os.environ, CODEMAGIC_API_TOKEN="test"),
            patch.dict(api.__globals__, build_opener=Mock(return_value=opener)),
            patch("time.sleep"),
        ):
            opener.open.side_effect = [
                response(b""),
                response(b'{"data":{"status":"finished"}}'),
            ]
            self.assertEqual(api("builds/123"), {"status": "finished"})
            for call in opener.open.call_args_list:
                request = call.args[0]
                self.assertEqual(request.get_method(), "GET")
                self.assertEqual(
                    request.full_url, "https://codemagic.io/api/v3/builds/123"
                )
            for body, count in [(None, 3), ({}, 1)]:
                opener.reset_mock()
                opener.open.side_effect = [response(b"<html>") for _ in range(4)]
                with self.assertRaises(json.JSONDecodeError):
                    api("builds/123", body)
                self.assertEqual(opener.open.call_count, count)

    def test_dispatched_run_visibility(self):
        script = Path(__file__).resolve().parents[1] / ".github/scripts/arm_queue.py"
        wait = runpy.run_path(str(script))["wait_for_arm"]
        run = {
            "head_sha": "abc",
            "run_attempt": 1,
            "event": "workflow_dispatch",
            "path": ".github/workflows/macos-arm.yml",
            "status": "completed",
            "conclusion": "success",
        }
        artifact = {
            "name": "macos-arm64",
            "expired": False,
            "expires_at": "2099-01-01T00:00:00Z",
        }

        def response(data):
            return subprocess.CompletedProcess([], 0, stdout=json.dumps(data))

        def failure(status):
            return subprocess.CalledProcessError(
                1, ["gh"], stderr=f"gh: error (HTTP {status})"
            )

        with (
            patch.dict(os.environ, GITHUB_REPOSITORY="owner/repo", GITHUB_SHA="abc"),
            patch("time.sleep"),
            patch("subprocess.run") as gh,
        ):
            gh.side_effect = [
                failure(404),
                response(run),
                response({"total_count": 1, "artifacts": [artifact]}),
            ]
            self.assertTrue(wait("123", 300))
            path = "repos/owner/repo/actions/runs/123"
            self.assertEqual(
                [call.args[0][-1] for call in gh.call_args_list],
                [path, path, path + "/artifacts"],
            )
            gh.side_effect = [failure(404), response(dict(run, head_sha="other"))]
            with self.assertRaisesRegex(RuntimeError, "Unexpected workflow"):
                wait("123", 300)
            for status in (404, 403):
                gh.reset_mock()
                gh.side_effect = [failure(status) for _ in range(10)]
                with self.assertRaises(subprocess.CalledProcessError):
                    wait("123", 300)
                if status == 403:
                    self.assertEqual(gh.call_count, 1)
