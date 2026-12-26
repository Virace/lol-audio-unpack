"""整库规模的 V4 CLI 测量。每个输出目录只接受一次新建和各一次复测。"""

import argparse
import json
import subprocess
import sys
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from time import perf_counter

from evidence import dump, require_same_targets
from run import HERE, ROOT, Build
from whole import verify_export


def measure(folder, client, locale, operation, build, targets, stages):
    library = folder / "library"
    if (operation == "first") == library.exists():
        raise ValueError("首次测量必须使用新库，重跑或核对需要先完成首次测量")
    if operation != "first":
        previous = json.loads((folder / "first.json").read_bytes())
        if previous["client"] != str(client) or previous["locale"] != locale:
            raise ValueError("首次测量的客户端或语言不同")
    output = folder / f"{operation}.stdout"
    progress = folder / f"{operation}.jsonl"
    flag = "--compare" if operation == "compare" else "--collect"
    action = [flag, str(library), "--jobs", "1"]
    if operation == "export":
        if (folder / "wem").exists() or (folder / "storage").exists():
            raise ValueError("完整导出需要本次基准目录中全新的自动库和可见文件目录")
        config = folder / "config"
        config.mkdir(exist_ok=True)
        dump(config / "v4-output.json", {"root": str(folder / "storage")})
        action = ["--export", str(folder / "wem"), "--format", "wem"]
    scope = [part for name in targets for part in ("--target", name)]
    env = build.environment(folder)
    entry = ["-m", "lol_audio_unpack"]
    if stages:
        env["PERF_STAGES"] = str(folder / f"{operation}.stages.json")
        entry = [str(HERE / "stages.py"), "4"]
    cmd = [
        sys.executable,
        "-B",
        *entry,
        str(client),
        "--locale",
        locale,
        *(scope or ["--all-champions", "--all-maps"]),
        *action,
        "--summary",
        "--progress",
    ]
    backend = build.inspect(folder)
    meta = {
        "client": str(client),
        "locale": locale,
        "command": cmd,
        "targets": targets,
        "stages": stages,
        "python": sys.version,
        "packages": backend["versions"],
        "backend": backend,
        "source": {
            str(p.relative_to(build.source)): sha256(p.read_bytes()).hexdigest()
            for p in sorted((build.source / "lol_audio_unpack").rglob("*.py"))
        },
        "started": datetime.now().astimezone().isoformat(),
    }
    if operation != "first" and (
        meta["source"] != previous["source"]
        or previous.get("backend", backend) != backend
        or previous.get("targets", []) != targets
        or previous.get("stages", False) != stages
    ):
        raise ValueError("本轮源码或后端与建库时不同")
    with output.open("xb") as out, progress.open("xb") as err:
        start = perf_counter()
        status = subprocess.run(
            cmd, cwd=build.source, stdout=out, stderr=err, env=env, check=False
        )
        meta.update(seconds=perf_counter() - start, code=status.returncode)
    dump(folder / f"{operation}.json", meta)
    if status.returncode not in (0, 3):
        raise RuntimeError(f"CLI 退出码 {status.returncode}，见 {output} 和 {progress}")
    result = json.loads(output.read_bytes())
    if operation == "compare":
        require_same_targets(result, output)
    totals = result["totals"]
    batch = totals["batch"]
    print(operation, meta["seconds"], totals, flush=True)
    if (
        not totals["positions"]
        or totals["unstarted"]
        or set(totals["statuses"]) - {"ok", "partial"}
        or any(row.get("error") for row in result["targets"])
        or batch["completed"] != batch["total"]
        or batch["total"] != totals["positions"]
        or batch["unavailable"]
    ):
        raise ValueError("存在未完成的媒体，不能计作同等工作量")
    if operation == "repeat" and batch["written"]:
        raise ValueError("相同输入重跑出现新增原件")
    if operation == "compare" and totals["content_counts"] != {"same": batch["total"]}:
        raise ValueError("与本次基线的完整内容不一致")
    if operation == "export":
        verify_export(folder)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("client", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument(
        "steps",
        nargs="+",
        choices=("first", "repeat", "compare", "export", "verify-export"),
    )
    parser.add_argument("--locale", default="zh_CN")
    parser.add_argument("--package", type=Path, help="独立安装的 league-tools 目录")
    parser.add_argument("--source", type=Path, default=ROOT, help="V4 项目根目录")
    parser.add_argument(
        "--target", action="append", default=[], help="限制目标，可重复，如 map:22"
    )
    parser.add_argument("--stages", action="store_true", help="只用于归因，另目录测量")
    args = parser.parse_args()
    folder = args.folder.resolve()
    if args.steps[0] == "first":
        folder.mkdir(parents=True, exist_ok=False)
    build = Build(
        "v4",
        Path(sys.executable),
        args.source.resolve(strict=True),
        args.package.resolve(strict=True) if args.package else None,
    )
    for step in args.steps:
        if step == "verify-export":
            verify_export(folder)
            continue
        measure(
            folder,
            args.client.resolve(strict=True),
            args.locale,
            step,
            build,
            args.target,
            args.stages,
        )


if __name__ == "__main__":
    main()
