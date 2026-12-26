# /// script
# requires-python = ">=3.15,<3.16"
# dependencies = ["cryptography==51.0.1"]
# ///
"""从公开发行快照生成本体更新清单，或用独立提供的公钥离线核验。"""

import argparse
import sys
from base64 import b64encode
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from tarfile import TarError
from zipfile import BadZipFile

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.serialization import (
    load_pem_private_key,
    load_pem_public_key,
)
from release_packages import PLATFORMS, check_dependencies, filename, prefix, read_build
from workbench_package import (
    MAX_MANIFEST,
    parse_manifest,
    read_bytes,
    require,
    version_order,
)
from workbench_releases import server_digest, validate_lock

from lol_audio_unpack.updates.manifest import (
    LIMIT,
    REPOSITORY,
    encode,
    key_id,
    signed_bytes,
    validate,
    verify,
    verify_files,
)


def published_assets(release: dict, version: str) -> dict:
    tag = "v" + version
    require(
        release["html_url"] == f"https://github.com/{REPOSITORY}/releases/tag/{tag}"
        and release["tag_name"] == tag
        and release["draft"] is False
        and release["prerelease"] is ("-" in version),
        "必须是本仓对应渠道的公开发行",
    )
    assets = {}
    for item in release["assets"]:
        name = item["name"]
        require(name not in assets, f"发行附件重名 {name}")
        assets[name] = item
    return assets


def attached(assets: dict, name: str) -> tuple[int, str]:
    item = assets.get(name)
    require(
        item
        and item["state"] == "uploaded"
        and isinstance(item["digest"], str)
        and item["digest"].startswith("sha256:")
        and type(item["size"]) is int
        and item["size"] > 0,
        f"缺少已上传的附件或摘要 {name}",
    )
    return item["size"], item["digest"].removeprefix("sha256:")


def check_builds(folder: Path, version: str, assets: dict, commit: str) -> dict:
    """在同版本依赖锁下复核三个原 full。单换 Web 的追加附件不能替代原件。"""
    name = prefix(version) + "-workbench.json"
    size, digest = attached(assets, name)
    raw = read_bytes(folder / name, MAX_MANIFEST)
    require(len(raw) == size and sha256(raw).hexdigest() == digest, "构建锁摘要不符")
    lock = parse_manifest(raw)
    validate_lock(lock, published=True)
    require(
        lock["server"] == version
        and lock["server_commit"] == commit
        and lock["server_digest"] == server_digest(),
        "构建版本、提交或本地源码和依赖锁不符",
    )
    for platform in PLATFORMS:
        path = folder / filename(version, platform, "full")
        build = read_build(path)
        require(
            type(build["schema"]) is int
            and build["schema"] == 1
            and build["platform"] == platform
            and build["server"] == version
            and build["web"] == lock["web"]
            and build["workbench"] == lock
            and "previous" not in build,
            f"构建记录不符 {path.name}",
        )
        check_dependencies(build["dependencies"], platform)
    return {"commit": commit, "web": lock["web"], "lock_sha256": digest}


def prepare(args: argparse.Namespace) -> dict:
    """发行快照来自 GitHub Release API。先核对六个原包，再读取包内记录。"""
    release = parse_manifest(read_bytes(args.release, MAX_MANIFEST))
    version = release["tag_name"].removeprefix("v")
    version_order(version)
    assets = published_assets(release, version)
    files = []
    for platform in PLATFORMS:
        for package in ("cli", "full"):
            name = filename(version, platform, package)
            size, digest = attached(assets, name)
            files.append(
                {
                    "platform": platform,
                    "package": package,
                    "filename": name,
                    "bytes": size,
                    "sha256": digest,
                }
            )
    payload = {
        "schema": 1,
        "repository": REPOSITORY,
        "revision": args.revision,
        "version": version,
        "channel": "preview" if release["prerelease"] else "stable",
        "published_at": release["published_at"],
        "expires_at": args.expires_at,
        "summary": args.summary,
        "notes": release["body"] if release["body"] is not None else "",
        "assets": files,
    }
    verify_files(payload, args.packages)
    payload["build"] = check_builds(args.packages, version, assets, args.commit)
    validate(payload, datetime.now(UTC))
    return payload


def trusted(paths: list[Path]) -> dict:
    keys = {}
    for path in paths:
        key = load_pem_public_key(read_bytes(path, 4096))
        require(isinstance(key, Ed25519PublicKey), "需要 Ed25519 公钥")
        keys[key_id(key)] = key
    return keys


def sign(payload: dict, key: Ed25519PrivateKey) -> bytes:
    return (
        encode(
            {
                "payload": payload,
                "key_id": key_id(key.public_key()),
                "signature": b64encode(key.sign(signed_bytes(payload))).decode("ascii"),
            }
        )
        + b"\n"
    )


def run(args: argparse.Namespace) -> None:
    keys = trusted(args.public_key)
    previous = read_bytes(args.previous, LIMIT) if args.previous else None
    if args.operation == "sign":
        payload = prepare(args)
        require(payload["channel"] == args.channel, "与所选渠道不符")
        require(not sys.stdin.isatty(), "请通过标准输入管道提供 PKCS#8 PEM 私钥")
        key = load_pem_private_key(sys.stdin.buffer.read(16384), password=None)
        require(isinstance(key, Ed25519PrivateKey), "需要 Ed25519 私钥")
        require(key_id(key.public_key()) in keys, "私钥与预设公钥不符")
        data = sign(payload, key)
        verify(data, keys, channel=args.channel, previous=previous)
        with args.output.open("xb") as stream:
            stream.write(data)
    else:
        data = read_bytes(args.manifest, LIMIT)
        payload = verify(data, keys, channel=args.channel, previous=previous)
        if args.packages:
            verify_files(payload, args.packages)
    print(
        f"{payload['channel']} {payload['version']} r{payload['revision']} · "
        + ("清单及六件原包已核验" if args.packages else "仅清单已核验")
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    operations = parser.add_subparsers(dest="operation", required=True)
    create = operations.add_parser("sign", help="从标准输入读取私钥，写入新文件")
    check = operations.add_parser("verify", help="只读取公钥、清单及可选的六个原包")
    for command in (create, check):
        command.add_argument("--channel", choices=("stable", "preview"), required=True)
        command.add_argument("--public-key", action="append", required=True, type=Path)
        command.add_argument("--packages", type=Path, required=command is create)
        baseline = command.add_mutually_exclusive_group(required=True)
        baseline.add_argument("--previous", type=Path, help="本渠道上次通过验证的清单")
        baseline.add_argument("--first", action="store_true", help="此渠道尚无历史基线")
    check.add_argument("manifest", type=Path)
    create.add_argument("--release", required=True, type=Path)
    create.add_argument("--commit", required=True, help="发行标签指向的完整提交")
    create.add_argument("--summary", required=True)
    create.add_argument("--revision", required=True, type=int)
    create.add_argument("--expires-at", required=True, help="UTC 整秒，末尾加 Z")
    create.add_argument("--output", required=True, type=Path)
    try:
        run(parser.parse_args())
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        RecursionError,
        UnsupportedAlgorithm,
        BadZipFile,
        TarError,
        EOFError,
    ) as exc:
        parser.error(f"清单处理失败。{exc}")


if __name__ == "__main__":
    main()
