# /// script
# requires-python = ">=3.15,<3.16"
# dependencies = ["cryptography==51.0.1"]
# ///
"""生成发行密钥、从公开发行快照签发本体更新清单或离线核验。"""

import argparse
import os
import sys
import warnings
from base64 import b64encode
from datetime import UTC, datetime
from getpass import GetPassWarning, getpass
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
    BestAvailableEncryption,
    Encoding,
    PrivateFormat,
    PublicFormat,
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


def password(prompt: str) -> bytes:
    """禁止在无法关闭回显的终端退回明文输入。"""
    require(sys.stdin.isatty(), "请在交互终端中输入私钥口令")
    with warnings.catch_warnings():
        warnings.simplefilter("error", GetPassWarning)
        try:
            return getpass(prompt).encode("utf-8")
        except GetPassWarning as exc:
            raise ValueError("终端无法隐藏口令，已取消") from exc


def encrypted_key(data: bytes, secret: bytes) -> Ed25519PrivateKey:
    try:
        key = load_pem_private_key(data, password=secret)
    except (ValueError, TypeError) as exc:
        raise ValueError("请核对加密私钥文件和口令") from exc
    require(isinstance(key, Ed25519PrivateKey), "需要 Ed25519 私钥")
    return key


def generate_keys(folder: Path) -> None:
    """只在新建的个人目录中写入加密私钥，回读两份文件后再交付公钥指纹。"""
    folder = folder.expanduser().resolve()
    require(
        not folder.is_relative_to(Path(__file__).resolve().parents[1]),
        "请将密钥目录放在仓库外",
    )
    require(not folder.exists(), f"目录已存在，不覆盖已有密钥 {folder}")
    secret = password("新私钥口令（建议用密码管理器生成长随机口令）：")
    require(secret.strip(), "口令不能为空")
    require(secret == password("请再次输入口令："), "两次输入的口令不一致")
    key = Ed25519PrivateKey.generate()
    private = key.private_bytes(
        Encoding.PEM, PrivateFormat.PKCS8, BestAvailableEncryption(secret)
    )
    public = key.public_key().public_bytes(
        Encoding.PEM, PublicFormat.SubjectPublicKeyInfo
    )
    folder.mkdir(mode=0o700)
    private_path = folder / "lau-update-private.pem"
    public_path = folder / "lau-update-public.pem"
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(private_path, flags, 0o600), "wb") as stream:
        stream.write(private)
    with public_path.open("xb") as stream:
        stream.write(public)
    loaded = encrypted_key(read_bytes(private_path, 16384), secret)
    fingerprint = key_id(key.public_key())
    require(
        key_id(loaded.public_key()) == fingerprint
        and fingerprint in trusted([public_path]),
        "密钥回读不一致，请勿使用",
    )
    print(f"私钥（加密保管，勿分享） {private_path}")
    print(f"公钥（可以分享） {public_path}")
    print(f"公钥指纹 key_id  {fingerprint}")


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
    if args.operation == "keygen":
        generate_keys(args.directory)
        return
    keys = trusted(args.public_key)
    previous = read_bytes(args.previous, LIMIT) if args.previous else None
    if args.operation == "sign":
        payload = prepare(args)
        require(payload["channel"] == args.channel, "与所选渠道不符")
        if args.private_key:
            key = encrypted_key(
                read_bytes(args.private_key, 16384), password("私钥口令：")
            )
        else:
            require(not sys.stdin.isatty(), "请指定 --private-key 或通过管道提供私钥")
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
    generate = operations.add_parser("keygen", help="在仓库外生成加密私钥和公钥")
    generate.add_argument(
        "--directory",
        type=Path,
        default=Path.home() / ".lau-signing",
        help="新目录，默认在个人主目录下创建 .lau-signing",
    )
    create = operations.add_parser("sign", help="用加密私钥或受控管道签发清单")
    create.add_argument("--private-key", type=Path, help="加密 PEM 私钥，交互输入口令")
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
    except KeyboardInterrupt, EOFError:
        parser.error("操作已取消或输入中断")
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
    ) as exc:
        parser.error(f"清单处理失败。{exc}")


if __name__ == "__main__":
    main()
