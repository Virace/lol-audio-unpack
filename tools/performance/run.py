"""两代 CLI 或多份 V4 依赖的交错实测。不同计量模式必须使用独立的新目录。"""

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path
from time import perf_counter

from environment import Build
from evidence import (
    HEROES,
    KNOWN_BUILDS,
    comparison,
    dump,
    fixed_check,
    input_check,
    visible,
)

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
LOCALE = "zh_CN"
WORKBENCH = {"web", "web-wav", "web-large"}


def execute(build, folder, task, args, mode):
    prefix = [str(build.python), "-B"]
    entry = ["-m", "lol_audio_unpack"]
    env = build.environment(folder)
    if mode == "stages":
        env["PERF_STAGES"] = str(folder / f"{task}.stages.json")
        entry = [str(HERE / "stages.py"), "3" if build.old else "4"]
    elif mode in {"sample", "threads"}:
        prefix += [
            "-m",
            "profiling.sampling",
            "run",
            "--mode",
            "wall",
            *(["--all-threads"] if mode == "threads" else []),
            *(
                ["--subprocesses"]
                if mode == "threads"
                and task in {"wav", "large_online", "large_offline"}
                else []
            ),
            "-r",
            "500",
            "--binary",
            "-o",
            str(folder / f"{task}.bin"),
        ]
    command = prefix + entry + list(map(str, args))
    stdout = folder / f"{task}.out"
    stderr = folder / f"{task}.err"
    with stdout.open("xb") as out, stderr.open("xb") as err:
        start = perf_counter()
        proc = subprocess.run(
            command, cwd=folder, env=env, stdout=out, stderr=err, check=False
        )
        seconds = perf_counter() - start
    row = {
        "name": build.name,
        "task": task,
        "command": command,
        "seconds": seconds,
        "code": proc.returncode,
    }
    dump(folder / f"{task}.json", row)
    print(folder.name, task, proc.returncode, round(seconds, 3), flush=True)
    if proc.returncode not in ((0,) if build.old else (0, 3)):
        raise RuntimeError(f"命令失败，检查 {stderr} 和 {stdout}")
    if not build.old:
        # 采样器在目标输出之后追加自己的统计。普通计时要求整份输出是单个 JSON。
        if mode in {"sample", "threads"}:
            result, _ = json.JSONDecoder().raw_decode(stdout.read_text("utf8").lstrip())
        else:
            result = json.loads(stdout.read_bytes())
        rows = result.get("targets", [result])
        if result["status"] not in ("ok", "partial") or any(
            r.get("error") or r.get("status") not in ("ok", "partial") for r in rows
        ):
            raise RuntimeError(f"目标未完成 {stdout}")
        totals = result.get("totals", result)
        batch = totals["batch"]
        if (
            batch["unavailable"]
            or not batch["completed"]
            or batch["total"] != batch["completed"]
            or totals.get("unstarted")
            or any(r.get("export_errors") for r in rows)
        ):
            raise RuntimeError(f"存在未完成输出 {stdout}")
        row.update(
            internal_ms=result["total_ms"],
            status=result["status"],
            batch=batch,
            wad_bytes=result["wad_bytes"],
            relations=totals.get("relations"),
        )
        if task == "repeat" and batch["written"]:
            raise ValueError("重复建库出现新增原件")
        if task in {"compare", "recheck"}:
            if totals["content_counts"] != {"same": batch["total"]}:
                raise ValueError(f"同版对照失败 {totals}")
            row["event_counts"] = totals["event_counts"]
            row["relation_counts"] = totals["relation_counts"]
            if task == "recheck":
                row["output"] = comparison(result, stdout)
    return row


def arguments(client, folder):
    v3 = [
        "--game-path",
        client,
        "--game-region",
        LOCALE,
        "--output-path",
        folder,
        "--no-lobby-audio",
        "--exclude-type",
        "",
    ]
    v4 = [client, "--locale", LOCALE, "--summary"]
    for alias in HEROES:
        v4.extend(["--target", alias + ":*"])
    return v3, v4


def fresh_folder(folder):
    folder.mkdir()
    config = folder / "config"
    config.mkdir()
    dump(config / "v4-output.json", {"root": str(folder / "storage")})


def extraction(build, folder, args, indexed):
    v3, v4 = arguments(args.client, folder)
    if build.old:
        flags = ["--champions", ",".join(HEROES), *v3, "--skip-events"]
        command = ["extract", *flags] if indexed else ["update", "extract", *flags]
    else:
        command = [*v4, "--export", folder / "wem", "--format", "wem"]
    task = "indexed" if indexed else "wem"
    row = execute(build, folder, task, command, args.mode)
    row["output"] = visible(folder, 3 if build.old else 4, "wem", args.build)
    return row


def trial(build, folder, args):
    fresh_folder(folder)
    v3, v4 = arguments(args.client, folder)
    rows = []
    if "recheck" in args.tasks:
        scope = [f"--target={name}" for name in args.reference_targets]
        command = [
            args.client / "Game",
            "--locale",
            LOCALE,
            *(scope or ["--all-champions", "--all-maps"]),
            "--compare",
            args.reference / "library",
            "--jobs",
            "1",
            "--summary",
            "--progress",
        ]
        row = execute(build, folder, "recheck", command, args.mode)
        if row["output"] != args.expected_comparison:
            raise ValueError(f"同库复核的请求、逐目标结果或工作量变化 {folder}")
        rows.append(row)
    if "export" in args.tasks:
        first = extraction(build, folder, args, False)
        rows.append(first)
        if build.old:
            command = ["wav", "--champions", "Annie", *v3, "--wav-format", "pcm16"]
        else:
            edition = input_check(folder, first["output"]["sha256"])
            (folder / "wav").mkdir()
            command = [
                edition,
                "Annie",
                "--offline",
                "--export",
                folder / "wav/Annie",
                "--format",
                "wav",
                "--sample-format",
                "pcm16",
                "--summary",
            ]
        wav = execute(build, folder, "wav", command, args.mode)
        wav["output"] = visible(folder, 3 if build.old else 4, "wav", args.build)
        rows.append(wav)
        if build.old and "indexed" in args.tasks:
            existing = folder / "indexed"
            fresh_folder(existing)
            shutil.copytree(folder / "manifest", existing / "manifest")
            rows.append(extraction(build, existing, args, True))
    if "library" in args.tasks and not build.old:
        for step in ("first", "repeat", "compare"):
            flag = "--compare" if step == "compare" else "--collect"
            row = execute(
                build,
                folder,
                step,
                [*v4, flag, folder / "fixed", "--jobs", "1"],
                args.mode,
            )
            rows.append(row)
        rows[-1]["fixed"] = fixed_check(folder, args.build)
    if "large-wav" in args.tasks and not build.old:
        from large_wav import measure

        large = folder / "large-wav"
        fresh_folder(large)
        rows.extend(measure(build, large, args, execute))
    if WORKBENCH.intersection(args.tasks):
        from workbench import workbench

        actions = ["archive", "export"] if "web" in args.tasks else []
        if "web-wav" in args.tasks:
            actions.append("wav")
        if "web-large" in args.tasks:
            actions.append("wav_large")
        rows.extend(workbench(build, folder, args.client, actions))
    return rows


def builds(args):
    result = []
    if args.baseline:
        result.append(
            Build("v4-base", Path(sys.executable), args.baseline.resolve(strict=True))
        )
    if args.v3_src:
        if (
            args.mode not in {"time", "stages"}
            or not args.v3_python
            or "export" not in args.tasks
        ):
            raise ValueError(
                "V3 对照需要提供解释器、选择 export 并使用 time 或 stages 模式"
            )
        result.append(
            Build("v3", args.v3_python.absolute(), args.v3_src.resolve(strict=True))
        )
    if args.packages:
        for index, package in enumerate(args.packages):
            result.append(
                Build(
                    f"v4-{index}",
                    Path(sys.executable),
                    ROOT,
                    package.resolve(strict=True),
                )
            )
    else:
        result.append(Build("v4", Path(sys.executable), ROOT))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("client", type=Path, help="含 Game 的客户端根目录，国服 zh_CN")
    parser.add_argument("folder", type=Path, help="尚不存在的输出目录")
    parser.add_argument("--rounds", type=int, default=4)
    parser.add_argument(
        "--mode", choices=["time", "stages", "sample", "threads"], default="time"
    )
    parser.add_argument(
        "--tasks",
        choices=[
            "export",
            "indexed",
            "library",
            "web",
            "web-wav",
            "web-large",
            "large-wav",
            "recheck",
        ],
        nargs="+",
        default=["export", "library"],
    )
    cases = parser.add_mutually_exclusive_group()
    parser.add_argument("--reference", type=Path, help="full.py 已完成核对的整库目录")
    cases.add_argument("--v3-src", type=Path)
    cases.add_argument("--baseline", type=Path, help="同一环境下待对照的 V4 项目根目录")
    parser.add_argument("--v3-python", type=Path)
    cases.add_argument(
        "--packages", type=Path, nargs="+", help="各 V4 格式包独立安装目录"
    )
    args = parser.parse_args()
    if ("recheck" in args.tasks) != bool(args.reference):
        parser.error("recheck 与 --reference 需要同时指定")
    if args.reference:
        if args.v3_src:
            parser.error("同库复核需要 V4 的固定库")
        args.reference = args.reference.resolve(strict=True)
        args.reference_targets = json.loads(
            (args.reference / "compare.json").read_bytes()
        ).get("targets", [])
        reference = args.reference / "compare.stdout"
        args.expected_comparison = comparison(
            json.loads(reference.read_bytes()), reference
        )
    if WORKBENCH.intersection(args.tasks) and (args.v3_src or args.mode != "time"):
        parser.error("工作台批量仅适用于 V4 的 time 模式")
    if args.rounds < 1 or (
        "indexed" in args.tasks and not (args.v3_src and "export" in args.tasks)
    ):
        parser.error("轮数至少为 1，indexed 需要同时运行 V3 export")
    args.client = args.client.resolve(strict=True)
    metadata = args.client / "Game/content-metadata.json"
    args.build = json.loads(metadata.read_bytes())["version"].split("+")[0]
    args.folder = args.folder.resolve()
    order = builds(args)
    args.folder.mkdir(parents=True)
    env = {b.name: b.inspect(args.folder) for b in order}
    dump(
        args.folder / "environment.json",
        {"builds": env, "settings": vars_as_text(args)},
    )
    first = 0 if args.mode == "time" else 1
    last = args.rounds if args.mode == "time" else 1
    expected = {}
    for number in range(first, last + 1):
        for build in order:
            folder = args.folder / f"{number}-{build.name}"
            for row in trial(build, folder, args):
                if "output" in row:
                    key = "wem" if row["task"] == "indexed" else row["task"]
                    # 只有两代各自核过完整 PCM 摘要时，才能按不同规则对照同一批帧。
                    if key == "wav" and args.v3_src and args.build in KNOWN_BUILDS:
                        layout = row["output"]["layout"]
                        if expected.setdefault("wav_layout", layout) != layout:
                            raise ValueError(
                                f"两代 WAV 的编号、重数或音频参数不同 {folder}"
                            )
                        if build.old:
                            key = "wav_v3"
                    if expected.setdefault(key, row["output"]) != row["output"]:
                        raise ValueError(f"产物差异 {folder} {key}")
                if "fixed" in row:
                    if expected.setdefault("fixed", row["fixed"]) != row["fixed"]:
                        raise ValueError(f"固定库清单或内容差异 {folder}")
                    if (
                        "wem" in expected
                        and row["fixed"]["wem"] != expected["wem"]["sha256"]
                    ):
                        raise ValueError(f"固定库与导出内容差异 {folder}")
                if "batch" in row:
                    facts = [
                        row.get(k)
                        for k in (
                            "batch",
                            "relations",
                            "status",
                            "event_counts",
                            "relation_counts",
                        )
                    ]
                    if expected.setdefault("batch_" + row["task"], facts) != facts:
                        raise ValueError(f"工作量差异 {folder}")
                row["round"] = number
                with (args.folder / "runs.jsonl").open("a", encoding="utf8") as out:
                    print(json.dumps(row, ensure_ascii=False), file=out)
        if number:
            order = order[1:] + order[:1]
    dump(args.folder / "verified.json", expected)


def vars_as_text(args):
    return json.loads(json.dumps(vars(args), default=str))


if __name__ == "__main__":
    main()
