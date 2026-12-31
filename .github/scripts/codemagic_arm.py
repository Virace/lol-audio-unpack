"""GitHub 等不到 Apple Silicon 时，取回同一发布提交的 Codemagic M2 产物。"""

from __future__ import annotations

import base64
import json
import os
import re
import time
import zlib
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen

WORKFLOW = "macos-arm-release"
MAX_BYTES = 128 * 1024 * 1024


class NoRedirect(HTTPRedirectHandler):
    """带个人令牌的 API 请求只发往指定服务。"""

    def redirect_request(self, *args, **kwargs):
        """阻止将请求令牌转发到其他地址。"""
        return


def api(path: str, body: dict | None = None) -> dict:
    """查询或创建当前应用的构建。"""
    request = Request(
        f"https://codemagic.io/api/v3/{path}",
        headers={
            "x-auth-token": os.environ["CODEMAGIC_API_TOKEN"],
            "Content-Type": "application/json",
        },
        data=json.dumps(body).encode() if body is not None else None,
    )
    # 只重试读取，避免网络中断时重复创建或取消构建。
    attempt = 0
    while True:
        try:
            with build_opener(NoRedirect).open(request, timeout=30) as response:
                if response.status == 204:
                    return {}
                return json.load(response)["data"]
        except (OSError, json.JSONDecodeError) as exc:
            if body is not None or attempt == 2:
                raise
            if isinstance(exc, HTTPError) and exc.code not in {429, 500, 502, 503, 504}:
                raise
            attempt += 1
            time.sleep(5 * attempt)


def release_input() -> str:
    """只传递已选定的公开工作台清单与原包摘要，构建机无发布凭据。"""
    folder = Path("release-input")
    (lock,) = folder.glob("*-workbench.json")
    if lock.name != os.environ["RELEASE_VERSION"]:
        raise ValueError("Unexpected workbench lock")
    data = {"lock": json.loads(lock.read_bytes())}
    base = folder / "baseline.json"
    if base.is_file():
        data["base"] = json.loads(base.read_bytes())
    return base64.b64encode(zlib.compress(json.dumps(data).encode())).decode()


def start(app: str) -> str | None:
    """按本次发布工作流的分支或标签派发一次 M2 构建。"""
    env = os.environ
    payload = {
        "workflow_id": WORKFLOW,
        env["GITHUB_REF_TYPE"]: env["GITHUB_REF_NAME"],
        "instance_type": "mac_mini_m2",
        "environment": {
            "variables": {
                "LAU_BUILD_INPUT": release_input(),
                "RELEASE_VERSION": env["RELEASE_VERSION"],
                "RELEASE_SHA": env["RELEASE_SHA"],
                "WORKFLOW_SHA": env["GITHUB_SHA"],
            }
        },
    }
    try:
        build_id = api(f"apps/{app}/builds", payload)["id"]
    except HTTPError as exc:
        if exc.code != 402:
            raise
        print(
            "::warning::No Codemagic build minutes available. Keeping GitHub retries."
        )
        return None
    if not re.fullmatch("[a-f0-9]{24}", build_id):
        raise RuntimeError("Unexpected Codemagic build ID")
    print(f"Codemagic: https://codemagic.io/app/{app}/build/{build_id}", flush=True)
    return build_id


def wait(app: str, build_id: str) -> dict | None:
    """只接收本次创建且提交与机型相符的成功构建。"""
    path = f"builds/{build_id}"
    started = time.monotonic()
    last_status = None
    queue_overdue = False
    while True:
        elapsed = time.monotonic() - started
        try:
            build = api(path)
        except HTTPError as exc:
            # 创建接口返回 202 后，查询端可能还看不到这次构建。
            if exc.code != 404 or elapsed > 60 or last_status is not None:
                raise
            time.sleep(5)
            continue
        if (
            build["id"] != build_id
            or build["app_id"] != app
            or build["workflow"]["id"] != WORKFLOW
            or build["workflow"]["source"] != "file"
        ):
            raise RuntimeError("Unexpected Codemagic build source")
        status = build["status"]
        if status != last_status:
            print(f"Codemagic status: {status}", flush=True)
            last_status = status
        if status == "finished":
            if (build.get("commit") or {}).get("hash") != os.environ[
                "GITHUB_SHA"
            ] or build["instance_type"] != "mac_mini_m2":
                raise RuntimeError("Unexpected Codemagic revision or machine")
            return build
        if status in {"failed", "timeout", "skipped", "canceled"}:
            raise RuntimeError(f"Codemagic build {build_id} ended with {status}")
        if elapsed >= 55 * 60:
            raise RuntimeError("Codemagic status did not settle")
        # 个人账户只有一个并发名额，排在其他仓库后面的构建也要有机会启动。
        if (
            status in {"queued", "waiting"}
            and not build.get("started_at")
            and elapsed >= 30 * 60
        ):
            if not queue_overdue:
                queue_overdue = True
                continue
            try:
                api(f"{path}/cancel", {})
            except HTTPError as exc:
                if exc.code != 409:
                    raise
                # 刚好完成时由下一轮读取最终状态。
                time.sleep(5)
                continue
            print("::warning::M2 queue timeout. Keeping GitHub retries.")
            return None
        time.sleep(12)


def download(build: dict) -> bytes:
    """通过短期地址下载单一归档，下载时不携带令牌。"""
    archives = [a for a in build["artifacts"] if a["name"] == WORKFLOW + ".zip"]
    if len(archives) != 1 or not 0 < archives[0]["size_in_bytes"] <= MAX_BYTES:
        raise RuntimeError("Expected one Codemagic release archive")
    artifact = archives[0]
    url = artifact["short_lived_download_url"]
    if urlsplit(url).scheme != "https":
        raise RuntimeError("Invalid artifact URL")
    # 临时下载地址不需要 API 令牌，也不能写入日志。
    try:
        with urlopen(url, timeout=90) as response:
            data = response.read(MAX_BYTES + 1)
    except OSError:
        raise RuntimeError("Codemagic archive download failed") from None
    if len(data) != artifact["size_in_bytes"]:
        raise RuntimeError("Incomplete Codemagic archive")
    return data


def main() -> None:
    """额度不足保留 GitHub 重试，其他错误保留失败信息。"""
    if not os.environ.get("CODEMAGIC_API_TOKEN"):
        print("::warning::No Codemagic token. Keeping GitHub retries.")
        return
    app = os.environ["CODEMAGIC_APP_ID"]
    if not re.fullmatch("[a-f0-9]{24}", app):
        raise RuntimeError("Invalid Codemagic app ID")
    build_id = start(app)
    if not build_id:
        return
    build = wait(app, build_id)
    if build is not None:
        Path("macos-arm-release.zip").write_bytes(download(build))
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as stream:
            print("received=true", file=stream)


if __name__ == "__main__":
    main()
