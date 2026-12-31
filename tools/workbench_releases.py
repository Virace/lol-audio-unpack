"""固定一次选出的工作台版本。仅准备发行输入时允许访问公开仓库。"""

import json
import os
import re
import subprocess
import sys
import time
import tomllib
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from workbench_package import (
    MAX_ARCHIVE,
    MAX_MANIFEST,
    REPOSITORY,
    ROOT,
    Bundle,
    Incompatible,
    asset_name,
    parse_manifest,
    read_bytes,
    require,
    unpack,
    validate_manifest,
    version_order,
)

_RELEASES = f"https://api.github.com/repos/{REPOSITORY}/releases"
_BASE = f"https://github.com/{REPOSITORY}/releases/download"


def project_version() -> str:
    return tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"][
        "version"
    ]


def server_commit() -> str | None:
    """提交只标明基点。本地未提交的更改以有效源码摘要另行核对。"""
    if not (ROOT / ".git").exists():
        return None
    head = subprocess.run(
        ["git", "rev-parse", "--verify", "HEAD"],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    require(head.returncode == 0, "无法核对当前 Server 提交")
    return head.stdout.strip()


def server_digest() -> str:
    """只核对随 Server 构建的输入，跨系统忽略检出时的换行符和已安装的页面。"""
    files = [
        ROOT / name
        for name in ("pyproject.toml", "uv.lock", ".python-version", "LICENSE")
    ]
    files.extend((ROOT / "tools" / "freeze").glob("*.py"))
    package = ROOT / "lol_audio_unpack"
    files.extend(
        p
        for p in package.rglob("*")
        if p.suffix in {".py", ".json"} and "dist" not in p.relative_to(package).parts
    )
    result = sha256()
    for path in sorted(files, key=lambda p: p.relative_to(ROOT).as_posix()):
        result.update(path.relative_to(ROOT).as_posix().encode() + b"\0")
        result.update(sha256(path.read_bytes().replace(b"\r\n", b"\n")).digest())
    return result.hexdigest()


def _record(
    manifest: dict, server: str, source: str = "local", prerelease=False
) -> dict:
    return {
        "schema": 1,
        "server": server,
        "server_commit": server_commit(),
        "server_digest": server_digest(),
        "source": source,
        "web": manifest["web"],
        "prerelease": prerelease or "-" in manifest["web"],
        "sha256": manifest["static"]["sha256"],
        "manifest": manifest,
    }


def validate_lock(
    record: dict, server_version: str | None = None, *, published: bool = False
) -> dict:
    """校验已有记录的来源及组件身份。开发安装允许沿用其他兼容 Server 的工作台。"""
    require(
        isinstance(record, dict)
        and type(record.get("schema")) is int
        and record["schema"] == 1,
        "不支持的构建记录",
    )
    manifest = record.get("manifest")
    source = record.get("source")
    validate_manifest(manifest, published=published or source != "local")
    web, static = manifest["web"], manifest["static"]
    require(
        record.get("web") == web and record.get("sha256") == static["sha256"],
        "工作台版本或摘要与构建记录不符",
    )
    require(
        source == f"{_BASE}/v{web}/{static['name']}"
        or (not published and source == "local"),
        "工作台来源与发布仓库或记录不符",
    )
    require(
        type(record.get("prerelease")) is bool
        and (record["prerelease"] or "-" not in web),
        "工作台发布渠道不符",
    )
    commit = record.get("server_commit")
    digest = record.get("server_digest")
    require(
        isinstance(record.get("server"), str)
        and record["server"]
        and "server_commit" in record
        and (
            commit is None
            or isinstance(commit, str)
            and re.fullmatch("[a-f0-9]{40}", commit)
        )
        and isinstance(digest, str)
        and re.fullmatch("[a-f0-9]{64}", digest),
        "构建记录缺少 Server 版本或来源",
    )
    if server_version is not None:
        require(record.get("server") == server_version, "Server 版本与构建记录不符")
        require(
            commit == server_commit(),
            "Server 提交与构建记录不符",
        )
        require(
            digest == server_digest(),
            "Server 源码或依赖锁与构建记录不符",
        )
    return manifest


def load_bundle(path: Path, server_version: str | None = None) -> Bundle:
    """严格离线。接受显式工作台清单或锁记录，以及旁边对应版本的静态包。"""
    record = parse_manifest(read_bytes(path, MAX_MANIFEST))
    if "manifest" in record:
        manifest = validate_lock(record, server_version)
    else:
        manifest = record
        validate_manifest(manifest)
        record = _record(manifest, server_version or project_version())
    if server_version and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", server_version):
        require(not record["prerelease"], "正式 Server 不能选预发布工作台")
    archive = read_bytes(path.with_name(manifest["static"]["name"]), MAX_ARCHIVE)
    return Bundle(record, archive, unpack(archive, manifest))


class _GitHubOnly(HTTPRedirectHandler):
    """GitHub 的附件会跳转到其静态资源域。构建记录或清单不能指定其他下载源。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        host = target.hostname or ""
        require(
            target.scheme == "https"
            and target.port in (None, 443)
            and host
            in {
                "release-assets.githubusercontent.com",
                "objects.githubusercontent.com",
            },
            "工作台附件重定向到未知来源",
        )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download_public(url: str, limit: int, *, retry=True) -> bytes:
    """只下载已核对的 GitHub 地址，限制响应大小与附件跳转域。"""
    request = Request(url, headers={"User-Agent": "lol-audio-unpack-release"})
    try:
        with build_opener(_GitHubOnly()).open(request, timeout=60) as result:
            data = result.read(limit + 1)
            require(
                result.status == 200 and 0 < len(data) <= limit,
                "公开工作台数据缺失或过大",
            )
    except HTTPError as exc:
        reset = exc.headers.get("X-RateLimit-Reset", "")
        if (
            exc.code in {403, 429}
            and exc.headers.get("X-RateLimit-Remaining") == "0"
            and reset.isdigit()
        ):
            when = datetime.fromtimestamp(int(reset), UTC)
            # 首次选版失败时还没有锁可供重跑。仅在 CI 等待一次当前配额窗口结束。
            delay = int(reset) - time.time()
            if (
                retry
                and os.environ.get("GITHUB_ACTIONS") == "true"
                and url.startswith(_RELEASES + "?")
                and 0 < delay <= 3600
            ):
                exc.close()
                print(f"公开版本列表限流，等到 {when} 后重查一次", flush=True)
                time.sleep(delay + 1)
                return download_public(url, limit, retry=False)
            raise ValueError(
                f"GitHub 公开接口限流，请在 {when:%Y-%m-%d %H:%M:%S} UTC 后重试"
            ) from exc
        raise
    return data


def _candidates(version: str | None, allow_prerelease: bool):
    releases = []
    page = 1
    while True:
        rows = json.loads(
            download_public(f"{_RELEASES}?per_page=100&page={page}", 8 * 1024 * 1024)
        )
        require(isinstance(rows, list), "GitHub Releases 没有返回版本列表")
        for row in rows:
            tag = row["tag_name"]
            if row["draft"] or not row.get("published_at") or not tag.startswith("v"):
                continue
            if version and tag != "v" + version:
                continue
            try:
                order = version_order(tag[1:])
            except ValueError as exc:
                print(f"跳过 {tag}：{exc}", file=sys.stderr)
                continue
            preview = row["prerelease"] or "-" in tag
            if preview and not allow_prerelease:
                print(f"跳过 {tag}：未启用预发布工作台", file=sys.stderr)
                continue
            releases.append((order, tag[1:], preview, row["assets"]))
        if len(rows) < 100:
            return sorted(releases, reverse=True, key=lambda item: item[0])
        page += 1


def _published_asset(web: str, assets: list, suffix: str) -> tuple[str, dict]:
    name = asset_name(web, suffix)
    matches = [
        item for item in assets if item["name"] == name and item["state"] == "uploaded"
    ]
    require(len(matches) == 1, f"公开发行缺少唯一附件 {name}")
    url = f"{_BASE}/v{web}/{name}"
    require(matches[0]["browser_download_url"] == url, f"工作台附件来源不符 {name}")
    return url, matches[0]


def _select(server: str, version: str | None, allow_prerelease: bool) -> dict:
    if version is not None:
        version_order(version)
    for _, web, preview, assets in _candidates(version, allow_prerelease):
        url, asset = _published_asset(web, assets, "manifest.json")
        data = download_public(url, MAX_MANIFEST)
        require(len(data) == asset["size"], "工作台清单大小与发行附件不符")
        if asset.get("digest"):
            require(
                asset["digest"] == "sha256:" + sha256(data).hexdigest(),
                "工作台清单与发行摘要不符",
            )
        manifest = parse_manifest(data)
        require(manifest.get("web") == web, f"工作台清单与标签 v{web} 不符")
        try:
            validate_manifest(manifest, published=True)
        except Incompatible as exc:
            print(f"跳过 v{web}：{exc}", file=sys.stderr)
            continue
        url, asset = _published_asset(web, assets, "static.zip")
        require(asset["size"] == manifest["static"]["size"], "工作台附件大小与清单不符")
        if asset.get("digest"):
            require(
                asset["digest"] == "sha256:" + manifest["static"]["sha256"],
                "工作台附件摘要与清单不符",
            )
        return _record(manifest, server, url, preview)
    raise ValueError(
        "没有符合版本、渠道和协议条件的已发布工作台。首次本地交接请指定 --manifest"
    )


def _cache(path: Path, data: bytes) -> None:
    if path.exists():
        require(read_bytes(path, len(data)) == data, f"缓存已存在且内容不同 {path}")
        return
    with path.open("xb") as output:
        output.write(data)


def pin(
    output: Path,
    server: str,
    *,
    locked: Path | None,
    manifest: Path | None,
    version: str | None,
    allow_prerelease: bool,
) -> dict:
    """只在首次选版时解析发布列表。缓存缺失时最多补取原记录中的同一份公开附件。"""
    if allow_prerelease and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", server):
        raise ValueError("正式 Server 不能选预发布工作台")
    previous = (
        parse_manifest(read_bytes(output, MAX_MANIFEST)) if output.exists() else None
    )
    local = None
    if locked is not None:
        record = parse_manifest(read_bytes(locked, MAX_MANIFEST))
    elif manifest is not None:
        local = load_bundle(manifest, server)
        record = local.record
    elif previous is not None:
        record = previous
    else:
        record = _select(server, version, allow_prerelease)
    validate_lock(record, server)
    require(not version or record["web"] == version, "指定版本与原记录不符")
    require(
        previous is None or record == previous, "输出位置已有不同构建记录，请另选新路径"
    )
    require(
        allow_prerelease or not record["prerelease"],
        "预发布工作台需显式指定 --allow-prerelease",
    )
    filename = record["manifest"]["static"]["name"]
    target = output.with_name(filename)
    require(target != output, "构建记录不能使用静态包文件名")
    if local:
        archive = local.archive
    else:
        source = locked.with_name(filename) if locked else target
        if not source.exists():
            source = target
        if source.exists():
            archive = read_bytes(source, MAX_ARCHIVE)
        else:
            require(record["source"] != "local", f"本机缓存缺少 {filename}")
            archive = download_public(record["source"], MAX_ARCHIVE)
        unpack(archive, record["manifest"])
    output.parent.mkdir(parents=True, exist_ok=True)
    _cache(target, archive)
    if previous is None:
        _cache(
            output, (json.dumps(record, ensure_ascii=False, indent=2) + "\n").encode()
        )
    return record
