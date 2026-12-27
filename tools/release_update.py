"""受信分支上的版本核对、公开发行、独立签发及镜像回读。"""

import argparse
import os
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cnb_mirror import Mirror
from cnb_transport import CNB, GITHUB, SOURCE, Client, github
from release_packages import checksum, expected_files, prefix
from release_plan import gh
from sign_update import attached, check_builds, encrypted_key, prepare, sign, trusted
from update_index import Index
from workbench_package import ROOT, parse_manifest, read_bytes, require, version_order
from workbench_releases import project_version

from lol_audio_unpack.updates import manifest
from lol_audio_unpack.updates.check import PUBLIC_KEYS


def public_keys():
    keys = trusted([ROOT / "tools" / "lau-update-public.pem"])
    require(
        all(key.public_bytes_raw() in PUBLIC_KEYS for key in keys.values()),
        "发行公钥没有随客户端固定",
    )
    return keys


def signing_key(keys):
    # 只在密钥自检和离线签发步骤注入。先移出进程环境，不传给任何子进程。
    pem = os.environ.pop("LAU_UPDATE_PRIVATE_KEY", "").encode()
    secret = os.environ.pop("LAU_UPDATE_PASSPHRASE", "").encode()
    require(pem and secret, "缺少签名环境凭据")
    key = encrypted_key(pem, secret)
    fingerprint = manifest.key_id(key.public_key())
    require(fingerprint in keys, "签名凭据与受信公钥不匹配")
    challenge = os.urandom(32)
    keys[fingerprint].verify(key.sign(challenge), challenge)
    print(f"已核对签名公钥 {fingerprint}")
    return key


def check_source(commit):
    version = project_version()
    version_order(version)
    require(version.startswith("4."), "只处理 V4")
    tag = "v" + version
    ref = f"refs/tags/{tag}"
    actual = subprocess.check_output(
        ["git", "rev-parse", "--verify", ref + "^{commit}"], text=True
    ).strip()
    require(actual == commit, "构建提交与版本标签不一致")
    subprocess.run(["git", "merge-base", "--is-ancestor", actual, "HEAD"], check=True)
    # 防止排队期间有人移走标签。轻量和附注标签都核对最终提交。
    remote = github(f"git/ref/tags/{tag}")["object"]
    if remote["type"] == "tag":
        remote = github(f"git/tags/{remote['sha']}")["object"]
    require(remote["type"] == "commit" and remote["sha"] == commit, "远端标签已变化")
    return tag


def release_info(tag):
    raw = gh(
        "api",
        "--paginate",
        f"repos/{SOURCE}/releases?per_page=100",
        "--jq",
        f'.[] | select(.tag_name == "{tag}")',
    )
    require(raw.strip(), "未找到标签对应的发行或草稿")
    return parse_manifest(raw)


def check_assets(info, tag, commit, packages):
    version = tag[1:]
    require(
        info["tag_name"] == tag and info["prerelease"] is ("-" in version),
        "发行标签或渠道不匹配",
    )
    assets = {item["name"]: item for item in info["assets"]}
    names = {*expected_files(version), prefix(version) + "-workbench.json"}
    require(len(assets) == len(info["assets"]), "同名发行附件")
    if info["draft"]:
        require(assets.keys() == names, "草稿中有缺件或计划外附件")
    for name in names:
        path = packages / name
        require(
            path.is_file()
            and not path.is_symlink()
            and attached(assets, name) == (path.stat().st_size, checksum(path)),
            f"附件与本次构建不符 {name}",
        )
    return check_builds(packages, version, assets, commit)


def revision(previous, keys, channel, version):
    if previous is None:
        return 1
    old = manifest.baseline(previous, keys, channel)
    require(version_order(version) >= version_order(old["version"]), "不能发布较旧版本")
    return old["revision"] + 1


def publish_release(folder, commit, keys):
    tag = check_source(commit)
    channel = "preview" if "-" in tag else "stable"
    info = release_info(tag)
    build = check_assets(info, tag, commit, folder)
    index = Index(GITHUB, channel, keys)
    revision(index.previous, keys, channel, tag[1:])
    if index.previous:
        old = manifest.baseline(index.previous, keys, channel)
        if old["version"] == tag[1:]:
            require(old["build"] == build, "同版本不能更换构建输入")
            manifest.verify_files(old, folder)
        (folder / "previous.json").write_bytes(index.previous)
    if info["draft"]:
        latest = "false" if info["prerelease"] else "true"
        gh("release", "edit", tag, "--draft=false", f"--latest={latest}")
    fresh = github(f"releases/tags/{tag}")
    require(fresh["id"] == info["id"] and not fresh["draft"], "发行回读失败")
    check_assets(fresh, tag, commit, folder)
    (folder / "release.json").write_bytes(manifest.encode(fresh))
    print(f"已核对公开发行 {tag}、六件原包和构建锁")


def issue(folder, commit, keys, key):
    version = project_version()
    channel = "preview" if "-" in version else "stable"
    path = folder / "previous.json"
    previous = read_bytes(path, manifest.LIMIT) if path.exists() else None
    expires = datetime.now(UTC) + timedelta(days=180)
    payload = prepare(
        argparse.Namespace(
            release=folder / "release.json",
            packages=folder,
            commit=commit,
            summary=f"LoL Audio Unpack {version}",
            revision=revision(previous, keys, channel, version),
            expires_at=expires.strftime("%Y-%m-%dT%H:%M:%SZ"),
        )
    )
    require(payload["version"] == version, "清单目标与当前版本不符")
    data = sign(payload, key)
    manifest.verify(data, keys, channel=channel, previous=previous)
    if previous:
        old = manifest.baseline(previous, keys, channel)
        # 失败重跑时复用原文；只有临近过期或发行说明变化才续签同版。
        if (
            old["version"] == version
            and old["notes"] == payload["notes"]
            and old["published_at"] == payload["published_at"]
            and manifest.timestamp(old["expires_at"]) > expires - timedelta(days=150)
        ):
            data = previous
    (folder / "lau-update.json").write_bytes(data)
    print(f"已签验 {channel} {version}")


def publish_index(folder, commit, keys):
    tag = check_source(commit)
    channel = "preview" if "-" in tag else "stable"
    raw = read_bytes(folder / "lau-update.json", manifest.LIMIT)
    doc = manifest.verify(raw, keys, channel=channel, previous=None)
    fresh = github(f"releases/tags/{tag}")
    require(
        not fresh["draft"]
        and doc["version"] == tag[1:]
        and doc["build"]["commit"] == commit
        and doc["notes"] == (fresh["body"] or "")
        and doc["published_at"] == fresh["published_at"],
        "发行与签名清单不一致",
    )
    require(
        check_assets(fresh, tag, commit, folder) == doc["build"], "发行构建记录已变化"
    )
    manifest.verify_files(doc, folder)
    Index(GITHUB, channel, keys).publish(raw)


def mirror_index(commit, keys):
    tag = check_source(commit)
    channel = "preview" if "-" in tag else "stable"
    raw = Index(GITHUB, channel, keys).previous
    require(raw, "源站没有对应渠道的清单")
    doc = manifest.verify(raw, keys, channel=channel, previous=None)
    mirror = Mirror(Client(os.environ["LAU_CNB_MIRROR_TOKEN"]), tag, "")
    require(
        doc["version"] == tag[1:]
        and doc["build"]["commit"] == mirror.reference.commit == commit
        and {
            (item["filename"], item["bytes"], item["sha256"]) for item in doc["assets"]
        }
        == {(item.name, item.size, item.digest) for item in mirror.files},
        "镜像来源与签名清单不符",
    )
    mirror.sync(True)
    Index(CNB, channel, keys).publish(raw)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "step", choices=("keycheck", "source", "release", "sign", "index", "mirror")
    )
    step = parser.parse_args().step
    require(
        os.getenv("GITHUB_REPOSITORY") == SOURCE
        and os.getenv("GITHUB_REF") == "refs/heads/v4-pre",
        "只允许在源仓 v4-pre 发行",
    )
    keys = public_keys()
    if step == "keycheck":
        signing_key(keys)
        return
    commit = os.environ["BUILD_SHA"]
    folder = Path(os.environ["RUNNER_TEMP"]) / "release-bundle"
    if step == "source":
        tag = check_source(commit)
        with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as out:
            print(f"tag={tag}", file=out)
    elif step == "release":
        version = project_version()
        expected = {*expected_files(version), prefix(version) + "-workbench.json"}
        require(
            {item.name for item in folder.iterdir()} == expected, "构建制品文件集合不符"
        )
        publish_release(folder, commit, keys)
    elif step == "sign":
        issue(folder, commit, keys, signing_key(keys))
    elif step == "index":
        publish_index(folder, commit, keys)
    else:
        mirror_index(commit, keys)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError, subprocess.SubprocessError) as exc:
        # 远端异常可能含临时下载地址，只显示受控的失败说明。
        raise SystemExit(
            str(exc) if type(exc) is ValueError else type(exc).__name__
        ) from None
