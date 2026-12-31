"""为 GitHub Actions 固定一次输入、核对三平台成品并按明确的清单补齐原件。"""

import argparse
import json
import os
import re
import subprocess
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from release_packages import (
    PLATFORMS,
    check_dependencies,
    check_names,
    checksum,
    expected_files,
    filename,
    prefix,
    read_build,
    server_version,
    system_name,
)
from workbench_package import parse_manifest, require, version_order
from workbench_releases import download_public, load_bundle, pin, validate_lock


@dataclass(frozen=True)
class Plan:
    tag: str
    update: str
    folder: Path

    def __post_init__(self):
        if self.tag:
            require(self.tag != "v4.0.0-pre.1", "保留 pre.1 原发行，不重新构建或补传")
            require(self.tag == "v" + self.server, "请选择原 Server 标签")
        if self.update:
            version_order(self.update)
            require(self.tag, "只试换工作台时请在原 Server 标签上运行")

    @property
    def server(self) -> str:
        return server_version(self.tag)

    @property
    def files(self) -> list[str]:
        return expected_files(self.server)

    @property
    def lock(self) -> Path:
        return self.folder / f"{prefix(self.server)}-workbench.json"

    def record(self) -> dict:
        record = load_bundle(self.lock, self.server).record
        validate_lock(record, self.server, published=True)
        require(not self.update or record["web"] == self.update, "Web 版本与记录不符")
        return record


def gh(*args: str) -> bytes:
    return subprocess.check_output(["gh", *args])


def release(tag: str) -> dict | None:
    """查不到标签和查询出错必须区分。构建准备阶段只用认证读取本仓附件。"""
    if not tag:
        return None
    response = gh(
        "api",
        "--paginate",
        f"repos/{os.environ['GH_REPO']}/releases?per_page=100",
        "--jq",
        f'.[] | select(.tag_name == "{tag}") | {{name,assets}}',
    )
    if not response.strip():
        return None
    info = json.loads(response)
    check_names(server_version(tag), (item["name"] for item in info["assets"]))
    info["assets"] = {
        item["name"]: item["digest"]
        for item in info["assets"]
        if item["state"] == "uploaded" and item["size"] > 0
    }
    return info


def _attached_lock(plan: Plan, assets: dict) -> bytes | None:
    name = plan.lock.name
    if name not in assets:
        require(
            not set(plan.files).intersection(assets),
            f"已有附件却缺少原构建记录 {name}，不能重选工作台",
        )
        return None
    data = gh("release", "download", plan.tag, "--pattern", name, "--output", "-")
    require("sha256:" + sha256(data).hexdigest() == assets[name], f"{name} 摘要不符")
    record = parse_manifest(data)
    validate_lock(record, plan.server, published=True)
    return data


def _baseline(plan: Plan, assets: dict) -> dict:
    original = Plan(plan.tag, "", plan.folder)
    attached = _attached_lock(original, assets)
    require(
        attached and set(original.files) <= assets.keys(),
        "原 Server 发布缺少构建记录或便携包",
    )
    lock = parse_manifest(attached)
    require(plan.update != lock["web"], "原发布已包含这个 Web 版本")
    return {
        "workbench": lock,
        "digests": {name: assets[name] for name in original.files},
    }


def prepare(plan: Plan, *, replay: bool, allow_prerelease: bool) -> bool:
    """仅首次选版可以查询最新。重跑、补平台和部分发布只能复用已有记录。"""
    plan.folder.mkdir(parents=True, exist_ok=True)
    info = release(plan.tag)
    assets = info["assets"] if info else {}
    previous = None if plan.update else _attached_lock(plan, assets)
    if previous and set(plan.files) <= assets.keys():
        print("所有预期便携包和工作台构建记录均已存在，跳过本次构建。")
        return False
    if replay:
        require(plan.lock.is_file(), "缺少本次运行的原构建记录，禁止重选")
    if previous:
        if plan.lock.exists():
            require(plan.lock.read_bytes() == previous, "运行记录与已发布记录不符")
        else:
            with plan.lock.open("xb") as dest:
                dest.write(previous)
    if plan.update:
        baseline = _baseline(plan, assets)
        path = plan.folder / "baseline.json"
        if replay:
            require(json.loads(path.read_bytes()) == baseline, "原 Server 附件已变化")
        else:
            with path.open("x", encoding="utf-8") as stream:
                json.dump(baseline, stream)
    pin(
        plan.lock,
        plan.server,
        locked=plan.lock if replay or previous else None,
        manifest=None,
        version=plan.update or None,
        allow_prerelease=allow_prerelease
        and not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", plan.server),
    )
    record = plan.record()
    print(
        f"Server {plan.server} · Web {record['web']} · {record['source']} · SHA-256 {record['sha256']}"
    )
    return True


def download_base(plan: Plan, *, public: bool = False) -> Path:
    """每个矩阵任务只取本平台原包，摘要以准备阶段的同一份 GitHub 记录为准。"""
    require(plan.update, "未选择仅更新工作台")
    baseline = json.loads((plan.folder / "baseline.json").read_bytes())
    name = filename(plan.server, system_name())
    target = plan.folder / name
    if public:
        # 外部机器只读公开的原版成品，不授予读取草稿或写入发布的权限。
        url = f"https://github.com/Virace/lol-audio-unpack/releases/download/{plan.tag}/{name}"
        data = download_public(url, 128 * 1024 * 1024)
        with target.open("xb") as stream:
            stream.write(data)
    else:
        gh("release", "download", plan.tag, "--pattern", name, "--output", str(target))
    require(
        "sha256:" + checksum(target) == baseline["digests"][name],
        f"原包摘要不符 {name}",
    )
    require(
        read_build(target, allow_legacy=True)["workbench"] == baseline["workbench"],
        "原包工作台与初次发布不符",
    )
    return target


def check_packages(plan: Plan, folder: Path) -> dict:
    """核对名称、数量及每个内置锁。仅换页面还必须对应原平台的那一份成品。"""
    record = plan.record()
    actual = {p.name for p in folder.iterdir()}
    require(
        actual == set(plan.files)
        and all(
            (folder / name).is_file()
            and (folder / name).stat().st_size
            and not (folder / name).is_symlink()
            for name in actual
        ),
        f"便携包列表有差异 {sorted(actual ^ set(plan.files))}",
    )
    baseline = (
        json.loads((plan.folder / "baseline.json").read_bytes())
        if plan.update
        else None
    )
    for system in PLATFORMS:
        path = folder / filename(plan.server, system)
        build = read_build(path, allow_legacy=bool(plan.update))
        check_dependencies(build.get("dependencies"), system)
        require(
            build.get("workbench") == record
            and build.get("web") == record["web"]
            and build.get("server") == plan.server
            and build.get("platform") == system
            and bool(build.get("previous")) == bool(plan.update),
            f"{path.name} 的构建记录与本次输入不符",
        )
        if baseline is not None:
            original = filename(plan.server, system)
            require(
                build["previous"]["file"] == original
                and "sha256:" + build["previous"]["sha256"]
                == baseline["digests"][original],
                f"{path.name} 没有复用指定的原便携包",
            )
    return record


def publish(plan: Plan, folder: Path) -> None:
    """已有文件只核对，不覆盖。先上传锁记录，便于部分失败后补齐同一版本。"""
    require(
        plan.tag and not plan.update, "仅允许按 Server 标签发布原包，工作台试包不能发布"
    )
    record = check_packages(plan, folder)
    title = f"Server {plan.server} · Web {record['web']}"
    info = release(plan.tag)
    assets = info["assets"] if info else {}
    previous = _attached_lock(plan, assets)
    expected = {name: "sha256:" + checksum(folder / name) for name in plan.files}
    for name, digest in expected.items():
        require(
            name not in assets or assets[name] == digest, f"同名发行附件内容不符 {name}"
        )
    if previous:
        require(previous == plan.lock.read_bytes(), "已有构建记录与本次输入不符")
    elif info:
        gh("release", "upload", plan.tag, str(plan.lock))
    else:
        flags = ["--draft", "--verify-tag", "--title", title, "--generate-notes"]
        if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", plan.tag):
            flags.append("--prerelease")
        gh("release", "create", plan.tag, *flags, str(plan.lock))
    expected[plan.lock.name] = "sha256:" + checksum(plan.lock)
    for name in plan.files:
        if name not in assets:
            gh("release", "upload", plan.tag, str(folder / name))
    final = release(plan.tag)
    require(
        final and expected.items() <= final["assets"].items(),
        "发布附件回读不完整或摘要有变化",
    )
    name = final["name"] or ""
    generated = re.fullmatch(rf"Server {re.escape(plan.server)} · Web [\w.-]+", name)
    if name != title and (name in ("", plan.tag) or generated):
        gh("release", "edit", plan.tag, "--title", title)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "base", "check", "publish"))
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--dist", type=Path, default=Path("dist"))
    args = parser.parse_args()
    tag = (
        os.environ["GITHUB_REF_NAME"] if os.environ["GITHUB_REF_TYPE"] == "tag" else ""
    )
    try:
        plan = Plan(tag, os.environ.get("WEB_VERSION", ""), args.input)
        if args.action == "prepare":
            build = prepare(
                plan,
                replay=int(os.environ["GITHUB_RUN_ATTEMPT"]) > 1,
                allow_prerelease=os.environ.get("ALLOW_PRERELEASE") == "true",
            )
            with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as out:
                print(f"build={'true' if build else 'false'}", file=out)
                print(f"tag={tag}", file=out)
                print(f"lock={plan.lock.name}", file=out)
        elif args.action == "base":
            with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as out:
                print(f"archive={download_base(plan)}", file=out)
        elif args.action == "check":
            check_packages(plan, args.dist)
            print("三平台已核对 " + " ".join(plan.files))
        else:
            publish(plan, args.dist)
    except (OSError, ValueError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
