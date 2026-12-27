"""固定仓库的 Git 引用、CNB OpenAPI 和匿名附件传输。"""

import base64
import json
import os
import re
import subprocess
import tempfile
from hashlib import sha256
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, unquote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from workbench_package import ROOT, parse_manifest, require

SOURCE = "Virace/lol-audio-unpack"
TARGET = "Virace-OpenSource/lol-audio-unpack"
GITHUB = f"https://github.com/{SOURCE}"
CNB = f"https://cnb.cool/{TARGET}"
API = f"https://api.cnb.cool/{TARGET}"
RELEASES = "/-/releases"
NETWORK_ERRORS = (OSError, HTTPException)


def github(path: str) -> dict:
    result = subprocess.run(
        ["gh", "api", "--hostname", "github.com", f"repos/{SOURCE}/{path}"],
        capture_output=True,
        check=False,
        timeout=60,
        env={
            key: value
            for key, value in os.environ.items()
            if key not in {"LAU_CNB_MIRROR_TOKEN", "CNB_TOKEN"}
        },
    )
    require(result.returncode == 0, "无法查询 GitHub 公开发行，请核对标签和读取权限")
    return parse_manifest(result.stdout)


def git(folder: Path, *args: str, token: str = "", github_token: str = "") -> str:
    # 只在推送这一个进程中传入固定主机的认证头。隔离系统、全局及当前工作树的 Git 配置。
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(
            ("GIT_", "GH_", "GITHUB_", "CNB_", "LAU_CNB_", "LAU_UPDATE_")
        )
    }
    env.update(
        GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0"
    )
    command = ["git", "-c", "http.followRedirects=false"]
    if github_token:
        require(not token and GITHUB + ".git" in args, "仅允许推送到 GitHub 源仓")
        env["UPDATE_AUTH"] = (
            "Authorization: Basic "
            + base64.b64encode(f"x-access-token:{github_token}".encode()).decode()
        )
        command.append("--config-env=http.https://github.com/.extraHeader=UPDATE_AUTH")
    if token:
        env["MIRROR_AUTH"] = (
            "Authorization: Basic " + base64.b64encode(f"cnb:{token}".encode()).decode()
        )
        command.append("--config-env=http.https://cnb.cool/.extraHeader=MIRROR_AUTH")
    result = subprocess.run(
        [*command, *args],
        cwd=folder,
        capture_output=True,
        check=False,
        env=env,
        timeout=240,
    )
    if result.returncode:
        raise OSError(f"Git {args[0]} 失败，请检查仓库访问和网络")
    return result.stdout.decode("utf-8").strip()


def references(folder: Path, repo: str, ref: str) -> dict:
    lines = git(folder, "ls-remote", repo, ref, ref + "^{}").splitlines()
    return {name: oid for oid, name in (line.split() for line in lines)}


class Tag:
    """用裸仓固定唯一的源标签，附注标签同时比较对象和最终提交。"""

    def __init__(self, tag: str):
        parent = ROOT / ".temp" / "cnb-mirror"
        parent.mkdir(parents=True, exist_ok=True)
        self.folder = Path(tempfile.mkdtemp(dir=parent))
        self.ref = f"refs/tags/{tag}"
        self.spec = f"{self.ref}:{self.ref}"
        git(self.folder, "init", "--bare")
        git(self.folder, "fetch", "--no-tags", GITHUB + ".git", self.spec)
        self.commit = git(self.folder, "rev-parse", self.ref + "^{commit}")
        oid = git(self.folder, "rev-parse", self.ref)
        self.expected = {self.ref: oid}
        if oid != self.commit:
            self.expected[self.ref + "^{}"] = self.commit
        require(
            not git(
                self.folder,
                "ls-tree",
                "--name-only",
                self.commit,
                "--",
                ".cnb.yml",
                ".cnb.yaml",
                ".cnb",
            ),
            "目标提交含 CNB 流水线配置，须先复核触发范围",
        )

    def exists(self) -> bool:
        require(
            references(self.folder, GITHUB + ".git", self.ref) == self.expected,
            "GitHub 标签已变化",
        )
        actual = references(self.folder, CNB, self.ref)
        require(not actual or actual == self.expected, "CNB 同名标签冲突，停止同步")
        return bool(actual)

    def publish(self, token: str) -> None:
        if self.exists():
            return
        try:
            git(self.folder, "push", CNB, self.spec, token=token)
        except OSError, subprocess.TimeoutExpired:
            # 推送超时也可能已经落库。只读确认，不强制重推。
            if not self.exists():
                raise
        require(self.exists(), "无法确认 CNB 标签")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("拒绝转发凭据或预签名请求")


class AssetRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        require(
            urlsplit(newurl)[:2] == ("https", "asset.cnb.cool"),
            "CNB 下载跳转到未知来源",
        )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def verify_download(url: str, size: int, digest: str) -> None:
    """不能把草稿可见、首跳 302 或元数据中的摘要当成镜像可用。"""
    with build_opener(AssetRedirect()).open(url, timeout=120) as response:
        require(response.status == 200, "CNB 匿名下载未返回完整文件")
        total = 0
        checksum = sha256()
        while block := response.read(256 * 1024):
            total += len(block)
            require(total <= size, "CNB 匿名下载超出预期长度")
            checksum.update(block)
        require(
            total == size and checksum.hexdigest() == digest,
            "CNB 匿名下载长度或摘要不符",
        )


class Client:
    def __init__(self, token: str):
        require(
            token and not re.search(r"\s", token),
            "需要专用于目标仓的 LAU_CNB_MIRROR_TOKEN",
        )
        self.token = token
        self.opener = build_opener(NoRedirect())

    def api(self, path: str, method="GET", body=None, *, missing=False) -> dict | None:
        data = json.dumps(body).encode() if body is not None else None
        request = Request(
            API + path,
            data=data,
            method=method,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
        )
        try:
            with self.opener.open(request, timeout=60) as response:
                raw = response.read(8 * 1024 * 1024)
        except HTTPError as exc:
            if exc.code == 404 and missing:
                return None
            raise OSError(f"CNB {method} 返回 HTTP {exc.code}") from None
        if method == "GET" or path.endswith("/asset-upload-url"):
            return parse_manifest(raw)
        return None

    def upload(self, release_id: str, name: str, data: bytes) -> None:
        prefix = f"{RELEASES}/{release_id}"
        ticket = self.api(
            prefix + "/asset-upload-url",
            "POST",
            {
                "asset_name": name,
                "size": len(data),
                "ttl": 0,
            },
        )
        try:
            self._put(prefix, ticket, data)
        except ValueError:
            # 地址格式和 HTTP 头解析错误可能回显临时票据。
            raise ValueError("上传或确认请求无效，请重新检查票据与保留期") from None

    def _put(self, prefix: str, ticket: dict, data: bytes) -> None:
        url = urlsplit(ticket["upload_url"])
        require(
            url.scheme == "https"
            and url.hostname
            and url.username is None
            and url.port in (None, 443),
            "无效的上传地址",
        )
        # 只取确认参数。即使临时地址被替换，账号令牌也只会传给固定 API。
        verify = urlsplit(ticket["verify_url"])
        marker = f"{prefix}/asset-upload-confirmation/"
        tail = verify.path.partition(marker)[2]
        require(
            re.fullmatch(r"[^/]+/[^/]+", tail)
            and all(segment not in (".", "..") for segment in unquote(tail).split("/"))
            and parse_qs(verify.query) == {"ttl": ["0"]},
            "上传确认参数或保留期限不符",
        )
        put = Request(
            ticket["upload_url"],
            data=data,
            method="PUT",
            headers={"Content-Type": "application/octet-stream"},
        )
        with self.opener.open(put, timeout=180) as response:
            require(response.status in (200, 201, 204), "CNB 存储没有确认 PUT")
        self.api(marker + tail + "?ttl=0", "POST")
