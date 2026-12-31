"""把已公开的 GitHub 便携包按原标签补到 CNB。默认只检查。"""

import argparse
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from hashlib import sha256

from cnb_transport import (
    CNB,
    GITHUB,
    NETWORK_ERRORS,
    RELEASES,
    Client,
    Tag,
    github,
    verify_download,
)
from release_packages import (
    PLATFORMS,
    check_names,
    expected_files,
    prefix,
    server_version,
)
from workbench_package import MAX_MANIFEST, parse_manifest, require, version_order
from workbench_releases import download_public, validate_lock

PRE1 = "v4.0.0-pre.1"


@dataclass(frozen=True)
class Asset:
    name: str
    size: int
    digest: str
    source: str
    destination: str

    def download(self, limit: int = 128 * 1024 * 1024) -> bytes:
        require(self.size <= limit, f"{self.name} 过大")
        data = download_public(self.source, self.size)
        require(
            len(data) == self.size and sha256(data).hexdigest() == self.digest,
            f"GitHub 原件不符 {self.name}",
        )
        return data

    def check(self, item: dict) -> None:
        require(
            item["size"] == self.size
            and item["hash_algo"] == "sha256"
            and item["hash_value"] == self.digest
            and item["browser_download_url"] == self.destination
            and not item.get("expired_at"),
            f"CNB 同名附件内容、下载路径或保留期不符 {self.name}",
        )


def asset(info: dict, name: str) -> Asset:
    found = [a for a in info["assets"] if a["name"] == name]
    require(len(found) == 1, f"GitHub 缺件或重名 {name}")
    item = found[0]
    suffix = f"/releases/download/{info['tag_name']}/{name}"
    require(
        item["state"] == "uploaded"
        and item["size"] > 0
        and re.fullmatch("sha256:[0-9a-f]{64}", item["digest"] or "")
        and item["browser_download_url"] == GITHUB + suffix,
        f"GitHub 附件未就绪 {name}",
    )
    return Asset(
        name, item["size"], item["digest"][7:], GITHUB + suffix, CNB + "/-" + suffix
    )


def published(tag: str) -> dict:
    info = github("releases/tags/" + tag)
    require(
        info["draft"] is False and info["published_at"] and info["tag_name"] == tag,
        "只同步指定标签已发布的 Release",
    )
    require(info["prerelease"] is ("-" in tag), "GitHub 发布渠道与标签不一致")
    # 下载计数、作者资料等展示字段会随时变化。只固定同步所依据的字段。
    return {
        key: info[key]
        for key in ("id", "tag_name", "name", "body", "prerelease", "assets")
    }


def packages(info: dict, commit: str) -> tuple[list[Asset], str | None]:
    """首个预览只供历史核对。新发行固定三件与同次构建记录。"""
    server = server_version(info["tag_name"])
    if info["tag_name"] == PRE1:
        require(
            info["id"] == 489937901
            and commit == "44b2c48df7b911ae8867ff0d7e0d01e3c1fb9f2b",
            "pre.1 历史发行身份不符",
        )
        originals = [
            f"{prefix(server)}-{platform}-{kind}"
            + (".zip" if platform == "win-amd64" else ".tar.gz")
            for platform in PLATFORMS
            for kind in ("cli", "full")
        ]
        return [asset(info, name) for name in originals], None
    check_names(server, (item["name"] for item in info["assets"]))
    files = [asset(info, name) for name in expected_files(server)]
    lock = asset(info, prefix(server) + "-workbench.json")
    record = parse_manifest(lock.download(MAX_MANIFEST))
    # 维护分支的 HEAD 不能替代原始标签提交。
    validate_lock(record, published=True)
    require(
        record["server"] == server
        and record["server_commit"] == commit
        and (info["prerelease"] or not record["prerelease"]),
        "GitHub 构建记录与版本、渠道或标签提交不符",
    )
    return files, lock.digest


class Mirror:
    def __init__(self, client: Client, tag: str):
        server = server_version(tag)
        require(tag == "v" + server, "需要原始 Server 标签")
        version_order(server)
        self.client = client
        self.tag = tag
        self.info = published(tag)
        self.reference = Tag(tag)
        self.files, self.lock_digest = packages(self.info, self.reference.commit)
        self.release_id = ""

    def current(self) -> dict | None:
        result = self.client.api(f"{RELEASES}/tags/{self.tag}", missing=True)
        if result is None:
            require(not self.release_id, "CNB 发行在同步中消失")
            return None
        require(
            re.fullmatch(r"[0-9]+", result["id"])
            and (not self.release_id or result["id"] == self.release_id)
            and result["tag_name"] == self.tag
            and result["tag_commitish"] == self.reference.ref
            and result["prerelease"] is self.info["prerelease"]
            and type(result["draft"]) is bool
            and type(result["is_latest"]) is bool
            and not (result["prerelease"] and result["is_latest"]),
            "CNB 发行身份、标签或渠道不符",
        )
        if result["draft"]:
            require(
                result["name"] == (self.info["name"] or self.tag)
                and result["body"] == self.source_link,
                "已有草稿的标题或说明不符，请手动复核",
            )
        self.release_id = result["id"]
        return result

    def missing(self, release: dict | None) -> list[Asset]:
        items = (release or {}).get("assets") or []
        index = {a["name"]: a for a in items}
        require(len(items) == len(index), "CNB 附件重名")
        if self.tag != PRE1:
            check_names(server_version(self.tag), index)
        if release and release["draft"]:
            require(
                index.keys() <= {f.name for f in self.files},
                "草稿有计划外附件，停止发布",
            )
        missing = []
        for file in self.files:
            if file.name in index:
                file.check(index[file.name])
            else:
                missing.append(file)
        return missing

    def create(self) -> dict:
        try:
            self.client.api(
                RELEASES,
                "POST",
                {
                    "tag_name": self.tag,
                    "target_commitish": self.reference.commit,
                    "name": self.info["name"] or self.tag,
                    "body": self.source_link,
                    "draft": True,
                    "prerelease": self.info["prerelease"],
                    "make_latest": "false",
                },
            )
        except NETWORK_ERRORS:
            if not self.current():
                raise
        release = self.current()
        require(release, "未找到新建的 CNB 草稿")
        return release

    @property
    def source_link(self) -> str:
        return f"[GitHub Release]({GITHUB}/releases/tag/{self.tag})"

    def transfer(self, file: Asset) -> None:
        data = file.download()
        for attempt in range(2):
            if file not in self.missing(self.current()):
                return
            try:
                self.client.upload(self.release_id, file.name, data)
            except NETWORK_ERRORS:
                if file not in self.missing(self.current()):
                    return
                if attempt:
                    raise
            else:
                require(
                    file not in self.missing(self.current()),
                    f"未确认 {file.name}，请重新检查",
                )
                return

    def finish(self) -> None:
        release = self.current()
        require(not self.missing(release), "CNB 附件发生变化")
        latest = False
        if not self.info["prerelease"]:
            latest = github("releases/latest")["id"] == self.info["id"]
        if release["draft"]:
            body = self.info["body"] or ""
            for file in self.files:
                body = body.replace(file.source, file.destination)
            patch = {
                "draft": False,
                "prerelease": self.info["prerelease"],
                "body": f"{body.rstrip()}\n\n{self.source_link}",
                "make_latest": "true" if latest else "false",
            }
            try:
                self.client.api(f"{RELEASES}/{self.release_id}", "PATCH", patch)
            except NETWORK_ERRORS:
                if self.current()["draft"]:
                    raise
        final = self.current()
        if release["draft"]:
            require(final["body"] == patch["body"], "CNB 发行说明回读不符")
        require(
            not final["draft"]
            and not self.missing(final)
            and final["is_latest"] == latest,
            "请核对 CNB 发布状态与稳定版顺序",
        )

    def sync(self, apply: bool) -> None:
        require(not apply or self.tag != PRE1, "pre.1 历史发行只允许只读核对")
        repo = self.client.api("")
        require(
            repo["id"] == "2136884225387667456"
            and repo["visibility_level"] == "Public",
            "目标不是指定的公开仓库",
        )
        exists = self.reference.exists()
        release = self.current()
        require(not release or exists, "CNB 已有发行但缺少对应标签")
        missing = self.missing(release)
        print(
            f"{self.tag} {self.reference.commit} · 已匹配 {len(self.files) - len(missing)} · 缺件 {len(missing)}"
        )
        for file in missing:
            print(f"  {file.name} {file.size} SHA-256 {file.digest}")
        if apply:
            if not exists:
                self.reference.publish(self.client.token)
            if not release:
                release = self.create()
                missing = self.missing(release)
            for file in missing:
                self.transfer(file)
            release = self.current()
            missing = self.missing(release)
            require(not missing, "CNB 仍有缺件")
        for file in self.files:
            if file not in missing:
                verify_download(file.destination, file.size, file.digest)
        if not apply:
            print(
                f"只读预览 · 标签存在 {exists} · 发行存在 {bool(release)} · 草稿 {bool(release and release['draft'])}"
            )
            return
        require(self.reference.exists(), "CNB 标签丢失")
        fresh = published(self.tag)
        require(
            all(fresh[k] == self.info[k] for k in self.info if k != "assets")
            and packages(fresh, self.reference.commit)
            == (self.files, self.lock_digest),
            "GitHub 发行已变化，请重新核对",
        )
        self.finish()
        print(f"已匿名校验 {len(self.files)} 件")
        for file in self.files:
            print(file.destination)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag", help="GitHub 已公开的 Server 标签，带 v")
    parser.add_argument(
        "--apply", action="store_true", help="写入缺失的标签、发行和附件"
    )
    args = parser.parse_args()
    try:
        client = Client(os.environ.pop("LAU_CNB_MIRROR_TOKEN", ""))
        Mirror(client, args.tag).sync(args.apply)
    except ValueError as exc:
        print(f"停止同步。{exc}", file=sys.stderr)
        return 1
    except (*NETWORK_ERRORS, KeyError, TypeError, subprocess.SubprocessError) as exc:
        # 网络异常可能包含预签名地址或确认参数。
        print(f"同步中断（{type(exc).__name__}），请只读重查同一版本", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
