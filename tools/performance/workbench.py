"""真实工作台批量入口。每个子进程内依次测首次和再次请求，不计浏览器、HTTP 及结果复核。"""

import json
import subprocess
import sys
from collections import Counter
from hashlib import sha256
from inspect import signature
from pathlib import Path
from time import perf_counter

from evidence import HEROES, KNOWN, digest, dump, saved_contents
from evidence import payload as read_audio
from large_wav import inputs, verify


def workbench(build, folder, client, actions):
    results = []
    for action in actions:
        path = folder / ("web_" + action if action.startswith("wav") else action)
        path.mkdir()
        config = path / "config"
        config.mkdir()
        dump(config / "v4-output.json", {"root": str(path / "storage")})
        command = [sys.executable, "-B", __file__, str(client), action]
        subprocess.run(command, cwd=path, env=build.environment(path), check=True)
        rows = json.loads((path / "result.json").read_bytes())
        for row in rows:
            row.update(name=build.name, command=command)
            print(folder.name, row["task"], round(row["seconds"], 3), flush=True)
        results.extend(rows)
    return results


def request(payload, task):
    from lol_audio_unpack.web import batch

    # 旧工作副本没有此参数。新版本与受保护的工作台服务使用同一启动方式。
    kwargs = {}
    if "allow_processes" in signature(batch.execute).parameters:
        kwargs["allow_processes"] = True
    start = perf_counter()
    result = batch.execute(batch.bind_source(payload), None, **kwargs)
    seconds = perf_counter() - start
    stats = result["totals"]["batch"]
    if (
        result["status"] not in ("ok", "partial")
        or result.get("error")
        or any(row.get("error") for row in result["targets"])
        or result["totals"]["unstarted"]
        or stats["unavailable"]
        or stats["total"] != stats["completed"]
        or not stats["total"]
        or (task.endswith("_hit") and stats["written"])
    ):
        raise ValueError(f"工作台交付不完整 {result.get('error')} {stats}")
    row = {
        "task": task,
        "seconds": seconds,
        "internal_ms": result["total_ms"],
        "batch": stats,
        "status": result["status"],
        "wad_bytes": result["wad_bytes"],
        "relations": result["totals"].get("relations"),
    }
    if task.startswith("web_wav"):
        row["files"] = result["targets"][0]["files"]
    return row


def confirm_wav(folder, rows, build, hero):
    """按每个位置还原被合并的文件引用，再对照 CLI 与 V3 共用的完整 PCM 证据。"""
    if hero == "Yasuo":
        _, numbers, wem = inputs(folder)
    else:
        _, wem, _ = saved_contents(folder, [hero])
    root = folder / "output"
    facts = {}
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix != ".wav":
            raise ValueError(f"导出目录中出现其他文件 {path}")
        props, data = read_audio(path)
        facts[path.relative_to(root).as_posix()] = (
            props,
            sha256(data).hexdigest(),
            sha256(path.read_bytes()).hexdigest(),
        )
    if not facts or len(facts) != len(set(facts.values())):
        raise ValueError("WAV 成品为空或存在未合并的内容")
    for row in rows:
        files = row.pop("files")
        if {f["file"] for f in files} != facts.keys() or row["batch"][
            "completed"
        ] != len(facts):
            raise ValueError("工作台 WAV 明细与实际文件不同")
        if hero == "Yasuo":
            if len(files) != len(numbers):
                raise ValueError("亚索导出明细与本次媒体数量不同")
            by_id = {f["id"]: facts[f["file"]] for f in files}
            checksum = verify(by_id, numbers, wem, build)
        else:
            counts = Counter(
                (HEROES[hero], f["id"], *facts[f["file"]][:2]) for f in files
            )
            checksum = digest(sorted(counts.items()))
            if build in {"16.24.8458005", "16.24.8476386"} and checksum != KNOWN["wav"]:
                raise ValueError("合并后的 WAV 未还原出相同的 PCM")
        row["output"] = {
            "files": digest(facts),
            "details": digest(files),
            "wav": checksum,
            "wem": wem,
        }


def confirm(folder, action, build):
    _, checksum, raw = saved_contents(folder)
    if build in {"16.24.8458005", "16.24.8476386"} and checksum != KNOWN["wem"]:
        raise ValueError("工作台保存的完整原件与历史归档不同")
    if action == "export":
        visible = {
            p.relative_to(folder / "output").as_posix(): (
                sha256(p.read_bytes()).hexdigest(),
                p.stat().st_size,
            )
            for p in (folder / "output").rglob("*.wem")
        }
        if set(visible.values()) != raw or len(visible) != len(raw):
            raise ValueError("工作台交付与原件的内容集合或合并数量不符")
        return {"wem": checksum, "files": digest(visible)}
    return {"wem": checksum}


def main():
    client, action = sys.argv[1:]
    folder = Path.cwd()
    hero = {"wav": "Annie", "wav_large": "Yasuo"}.get(action)
    payload = {
        "scope": {"client": client, "locale": "zh_CN"},
        "targets": [{"id": name} for name in ([hero] if hero else HEROES)],
        "action": "export" if hero else action,
        "format": "wav" if hero else "wem",
        "output": str(folder / "output"),
    }
    if hero:
        payload["sample_format"] = "pcm16"
    if payload["action"] == "export":
        Path(payload["output"]).mkdir()
    task = "web_" + action
    rows = [request(payload, task), request(payload, task + "_hit")]
    metadata = Path(client) / "Game/content-metadata.json"
    build = json.loads(metadata.read_bytes())["version"].split("+")[0]
    if hero:
        confirm_wav(folder, rows, build, hero)
    else:
        rows[-1]["output"] = confirm(folder, action, build)
    dump(folder / "result.json", rows)


if __name__ == "__main__":
    main()
