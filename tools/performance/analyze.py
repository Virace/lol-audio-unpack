"""从一次 run.py 的原始记录生成可机读的对照，或回放 CPython 的二进制采样。"""

import argparse
import json
import re
import subprocess
import sys
from collections import defaultdict
from itertools import combinations
from pathlib import Path
from statistics import median

from evidence import dump


def stats(values):
    middle = median(values)
    return {
        "n": len(values),
        "median": middle,
        "min": min(values),
        "max": max(values),
        "mad": median(abs(v - middle) for v in values),
    }


def paired(before, after):
    if before.keys() != after.keys():
        raise ValueError("配对轮号不同")
    deltas = [before[r] - after[r] for r in sorted(before)]
    a = median(before.values())
    b = median(after.values())
    return {
        "seconds_saved": a - b,
        "percent_saved": (a - b) / a * 100,
        "paired_seconds_saved": stats(deltas),
        "paired_faster": sum(x > 0 for x in deltas),
        "paired_slower": sum(x < 0 for x in deltas),
    }


def summarize(rows, settings):
    series = defaultdict(dict)
    for row in rows:
        tag = row["name"], row["task"]
        number = row["round"]
        if number in series[tag] or row["seconds"] <= 0:
            raise ValueError(f"重复或无效的计时 {tag} {number}")
        series[tag][number] = row["seconds"]
    result = {}
    for tag, values in series.items():
        if set(values) != set(range(settings["rounds"] + 1)):
            raise ValueError(f"计时不完整 {tag}")
        warmup = values.pop(0)
        result["/".join(tag)] = dict(stats(values.values()), warmup=warmup)
    comparisons = {}
    for left, right in combinations(series, 2):
        if left[0] == right[0]:
            continue
        if left[1] == right[1] or (left[1], right[1]) == ("indexed", "wem"):
            label = f"{'/'.join(left)} -> {'/'.join(right)}"
            comparisons[label] = paired(series[left], series[right])
    return {"seconds": result, "comparisons": comparisons}


def stages(folder):
    result = {}
    for path in sorted(folder.rglob("*.stages.json")):
        data = json.loads(path.read_bytes())
        key = path.relative_to(folder).as_posix()
        main = data["stages"]["main"]
        exclusive = {name: rec["self_ns"] / 1e9 for name, rec in main.items()}
        exclusive["unattributed"] = data["unattributed_main_ns"] / 1e9
        if min(exclusive.values()) < 0:
            raise ValueError(f"阶段计时异常 {path}")
        result[key] = {
            "cli_seconds": data["cli_ns"] / 1e9,
            "main_exclusive_seconds": exclusive,
            "import_and_hooks_seconds": data["imports_and_hooks_ns"] / 1e9,
            "workers": data["stages"]["workers"],
            "decoder_processes": data.get("decoder_processes", {}),
        }
    return result


def replay(path, *, child=False):
    command = [sys.executable, "-B", "-m", "profiling.sampling", "replay"]
    html = path.with_suffix(".html")
    if not html.exists():
        subprocess.run(
            [*command, "--flamegraph", "-o", html, path],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
    text = subprocess.check_output(
        [*command, "--no-summary", "-l", "30", path],
        encoding="utf8",
        stderr=subprocess.STDOUT,
    )
    valid = re.search(r"Replaying ([\d,]+) samples", text)
    report = text.partition("Profile Stats:")[2].partition("Legend:")[0].strip()
    if not valid or not report or not html.stat().st_size:
        raise ValueError(f"无法核实采样结果 {path}")
    count = int(valid[1].replace(",", ""))
    if not count:
        raise ValueError(f"没有有效样本 {path}")
    result = {
        "recorded": count,
        "stack_report": report.splitlines(),
        "flamegraph": html.name,
    }
    if child:
        # 子采样器无标准输出，不能从有效线程栈数倒推失败率。
        return result
    output = path.with_suffix(".out").read_text("utf8")
    match = re.search(r"Captured ([\d,]+) samples", output)
    rate = re.search(r"Error rate: ([0-9.,]+)", output)
    if not match or not rate:
        raise ValueError(f"无法核实主进程采样次数或失败率 {path}")
    result.update(
        attempts=int(match[1].replace(",", "")),
        error_percent=float(rate[1].replace(",", ".")),
        children={
            item.name: replay(item, child=True)
            for item in sorted(path.parent.glob(f"{path.stem}_*.bin"))
            if item.stem.removeprefix(path.stem + "_").isdigit()
        },
    )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="+")
    args = parser.parse_args()
    for folder in args.folder:
        if not (folder / "verified.json").is_file():
            raise ValueError(f"任务尚未完整校验 {folder}")
        settings = json.loads((folder / "environment.json").read_bytes())["settings"]
        rows = [
            json.loads(s) for s in (folder / "runs.jsonl").read_bytes().splitlines()
        ]
        mode = settings["mode"]
        if mode == "time":
            answer = summarize(rows, settings)
        elif mode == "stages":
            answer = stages(folder)
        else:
            answer = {
                p.relative_to(folder).as_posix(): replay(p)
                for p in sorted(folder.rglob("*.bin"))
                if p.with_suffix(".out").exists()
            }
        if mode != "time" and len(answer) != len(rows):
            raise ValueError("诊断证据数量与任务数不一致")
        target = folder / "analysis.json"
        dump(target, answer)
        print(target)


if __name__ == "__main__":
    main()
