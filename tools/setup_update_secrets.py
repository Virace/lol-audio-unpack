"""由发行者在本机配置 LAU 签名环境。只将核对过的公钥写到项目中。"""

import argparse
import json
import os
import subprocess
from pathlib import Path

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from sign_update import encrypted_key, password, trusted
from workbench_package import read_bytes, require

from lol_audio_unpack.updates.manifest import REPOSITORY, key_id

BRANCH = "v4-pre"
ENVIRONMENT = "release"
REPO = f"repos/{REPOSITORY}"
TARGET = f"{REPO}/environments/{ENVIRONMENT}"
PRIVATE = "LAU_UPDATE_PRIVATE_KEY"
PASSPHRASE = "LAU_UPDATE_PASSPHRASE"
PUBLIC = Path(__file__).resolve().with_name("lau-update-public.pem")


def gh(*args, data=b""):
    """凭据只走标准输入。失败时不转发子进程的输出。"""
    env = dict(os.environ, GH_HOST="github.com", GH_PROMPT_DISABLED="1")
    env.pop("GH_DEBUG", None)
    result = subprocess.run(
        ["gh", *args], check=False, input=data, capture_output=True, env=env, timeout=60
    )
    if result.returncode:
        reason = next(
            (
                f"HTTP {n}"
                for n in (401, 403, 404, 422)
                if f"HTTP {n}".encode() in result.stderr
            ),
            f"退出码 {result.returncode}",
        )
        raise ValueError(f"gh {' '.join(args)} 失败（{reason}）")
    return result.stdout


def api(path, method="GET", **body):
    args = ["api", "--hostname", "github.com", path, "--method", method]
    if body:
        args.extend(["--input", "-"])
    return json.loads(gh(*args, data=json.dumps(body).encode() if body else b""))


def entries(path, field):
    page = api(f"{path}?per_page=100")
    require(len(page[field]) == page["total_count"], f"{field} 列表不完整，请先核对")
    return page[field]


def preflight():
    owner = REPOSITORY.split("/")[0]
    require(api("user")["login"] == owner, f"当前 gh 账号不是 {owner}")
    repo = api(REPO)
    require(
        repo["full_name"] == REPOSITORY and repo["permissions"]["admin"],
        "请核对目标仓库和管理员权限",
    )
    require(repo["default_branch"] == BRANCH, "默认分支已变，请重新核对发布分支")
    print(f"已核对 github.com/{REPOSITORY} · {owner} · {ENVIRONMENT} · 分支 {BRANCH}")
    return any(
        item["name"].lower() == ENVIRONMENT
        for item in entries(f"{REPO}/environments", "environments")
    )


def check_environment(created_id=None):
    policy = api(TARGET)["deployment_branch_policy"] or {}
    require(policy.get("custom_branch_policies"), "已有环境没有限定发布分支，未写入")
    policies = entries(f"{TARGET}/deployment-branch-policies", "branch_policies")
    rule = policies[0] if len(policies) == 1 else {}
    # 部分 API 响应不含 type。仅当回读的是本次明确创建的分支规则时接受缺失字段。
    branch = rule.get("type") == "branch" or (
        "type" not in rule and created_id is not None and rule.get("id") == created_id
    )
    require(
        branch and rule.get("name") == BRANCH,
        f"release 环境须只允许分支 {BRANCH}，请核对部署规则",
    )
    names = {item["name"] for item in entries(f"{TARGET}/secrets", "secrets")}
    return names & {PRIVATE, PASSPHRASE}


def create_environment():
    api(
        TARGET,
        "PUT",
        deployment_branch_policy={
            "protected_branches": False,
            "custom_branch_policies": True,
        },
    )
    rule = api(
        f"{TARGET}/deployment-branch-policies", "POST", name=BRANCH, type="branch"
    )
    return rule["id"]


def local_keys(folder):
    pem = read_bytes(folder / "lau-update-private.pem", 16384)
    require(
        pem.startswith(b"-----BEGIN ENCRYPTED PRIVATE KEY-----"),
        "需要加密的 PKCS#8 私钥",
    )
    secret = password("输入生成密钥时设置的私钥口令：")
    public = encrypted_key(pem, secret).public_key()
    fingerprint = key_id(public)
    require(fingerprint in trusted([folder / "lau-update-public.pem"]), "公私钥不匹配")
    # 只输出重新编码的公钥。绝不把输入文件中可能夹带的其他内容复制到仓库。
    exported = public.public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo)
    if PUBLIC.exists():
        require(read_bytes(PUBLIC, 4096) == exported, "项目公钥不同，已停止，未覆盖")
    else:
        with PUBLIC.open("xb") as stream:
            stream.write(exported)
    require(read_bytes(PUBLIC, 4096) == exported, "公钥写入后核对失败")
    print(f"已核对公钥 {PUBLIC}\nkey_id  {fingerprint}")
    return pem, secret


def configure(args):
    exists = preflight()
    existing = check_environment() if exists else set()
    if args.check:
        if exists:
            print(f"已核对发布分支限制。已配置 {len(existing)}/2 个签名 Secret")
        else:
            print("尚无 release 环境，正式执行时将创建。")
        return
    require(
        not existing or args.replace, "已有签名 Secret，确认要重写这两项时加 --replace"
    )
    pem, secret = local_keys(args.directory.expanduser())
    created_id = None if exists else create_environment()
    require(check_environment(created_id) == existing, "签名 Secret 列表已变化，已停止")
    # GitHub 没有原子写入两项的接口。中断后可用相同密钥重写并回读名称。
    for name, value in ((PRIVATE, pem), (PASSPHRASE, secret)):
        print(f"正在设置 {name}", flush=True)
        gh(
            "secret",
            "set",
            name,
            "--repo",
            f"github.com/{REPOSITORY}",
            "--env",
            ENVIRONMENT,
            data=value,
        )
    require(
        check_environment(created_id) == {PRIVATE, PASSPHRASE}, "未能确认两项 Secret"
    )
    print("已设置并确认 release 环境的两个签名 Secret。未触发发布。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=Path.home() / ".lau-signing")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--check", action="store_true", help="只检查 GitHub 配置，不读本机密钥"
    )
    mode.add_argument(
        "--replace", action="store_true", help="用同一对密钥重新配置这两个 Secret"
    )
    try:
        configure(parser.parse_args())
    except EOFError, KeyboardInterrupt:
        parser.error("输入或设置中断，请用 --check 核对进度")
    except (
        OSError,
        ValueError,
        KeyError,
        UnsupportedAlgorithm,
        subprocess.TimeoutExpired,
    ) as exc:
        parser.error(f"{exc}。可用 --check 核对进度")


if __name__ == "__main__":
    main()
