"""仅在诊断子进程内记录阶段。按线程扣除嵌套时间，工作线程总耗时不能加到墙钟时间。"""

import json
import os
import sys
from collections import Counter
from functools import wraps
from importlib import import_module
from multiprocessing.util import Finalize
from pathlib import Path
from threading import Lock, current_thread, local, main_thread
from time import perf_counter_ns

state = local()
lock = Lock()
totals = {"main": {}, "workers": {}}


def watch(owner, name, label):
    original = getattr(owner, name)

    @wraps(original)
    def timed(*args, **kwargs):
        if not hasattr(state, "stack"):
            state.stack = []
            state.group = "main" if current_thread() is main_thread() else "workers"
        stack = state.stack
        stack.append(0)
        start = perf_counter_ns()
        try:
            return original(*args, **kwargs)
        finally:
            ns = perf_counter_ns() - start
            child = stack.pop()
            if stack:
                stack[-1] += ns
            with lock:
                entry = totals[state.group].setdefault(label, Counter())
                entry["calls"] += 1
                entry["inclusive_ns"] += ns
                entry["self_ns"] += ns - child

    setattr(owner, name, timed)


def old_cli():
    from lol_audio_unpack.cli import cli
    from lol_audio_unpack.runtime.library.store import Library

    for name in ("run_update", "run_extract", "run_wav"):
        watch(cli, name, name)
    for name in ("publish", "materialize", "merge"):
        watch(Library, name, name)
    return cli.main


def current_cli():
    from concurrent.futures import Future

    from lol_audio_unpack import __main__ as cli
    from lol_audio_unpack.app import automatic, collection, delivery, export, library
    from lol_audio_unpack.lookup import ownership
    from lol_audio_unpack.lookup.resources import Client, Clip

    app = import_module("lol_audio_unpack.app.run")
    query = import_module("lol_audio_unpack.lookup.query")
    # 早期 V4 将两种对照都放在 collection，改动前的源码也要能插桩。
    comparison = sys.modules[collection.compare.__module__]
    for owner, routes in (
        (app, {"query": "catalog", "execute": "request_other"}),
        (
            query,
            {
                "discover": "discover",
                "inspect_skins": "skin_declarations",
                "read_units": "map_declarations",
                "describe_owners": "owners",
                "grouped_media": "groups",
                "find_media": "media_lookup",
            },
        ),
        (ownership, {"find_media": "media_lookup"}),
        # 关系按需迭代。只包装生成器的构造会漏掉消费它时的实际解析。
        (query.EventIndex, {"resolve": "resolve_event"}),
        (Future, {"result": "await_result"}),
        (Client, {"check": "source_check"}),
        (Clip, {"read": "clip_read"}),
        (
            collection,
            {
                "batch": "batch_other",
                "read_manifest": "manifest",
                "query_offline": "offline_lookup",
                "compare": "compare_other",
                "link_events": "events",
                "store": "fixed_store",
                "fingerprint": "source_sha",
                "record_of": "record",
            },
        ),
        (comparison, {"compare_events": "compare_events"}),
        (library.Objects, {"path": "object_path", "read": "stored_read"}),
        (library, {"fingerprint": "stored_sha", "directory": "object_directory"}),
        (
            automatic,
            {
                "store": "auto_store",
                "fingerprint": "source_sha",
                "link_events": "events",
                "labels_for": "labels",
            },
        ),
        (automatic.portraits, {"cache": "icons"}),
        (
            automatic.Originals,
            {"__init__": "auto_init", "read": "auto_read", "flush": "auto_commit"},
        ),
        (
            export,
            {
                "export_files": "export_other",
                "store": "wem_store",
                "destinations": "names",
                "checked_path": "output_path",
                "deliver": "decoder_open",
            },
        ),
        (
            delivery,
            {
                "publish": "publish",
                "_read_first_block": "first_pcm",
                "_write_wav": "wav_body",
            },
        ),
        (delivery.tempfile, {"NamedTemporaryFile": "temp_create"}),
    ):
        for name, label in routes.items():
            watch(owner, name, label)
    for owner, name, label in (
        (collection, "_register", "fixed_dispatch"),
        (collection, "_schedule", "fixed_schedule"),
        (automatic.Originals, "prepare", "auto_prepare"),
        (automatic.Originals, "_register", "auto_register"),
        (export._Writer, "schedule", "export_schedule"),
        (export, "check_sources", "worker_source_check"),
        (export, "_decode", "decoder_job"),
    ):
        if hasattr(owner, name):
            watch(owner, name, label)
    return cli.main


def decoder_stats():
    """由 spawn 启动的子进程在退出时单独记录，不能给父进程重复加时间。"""
    target = Path(os.environ["PERF_STAGES"])
    path = target.with_name(f"{target.name}.{os.getpid()}.child")
    with path.open("x", encoding="utf8") as out:
        json.dump(totals["main"], out)


def main():
    generation = sys.argv.pop(1)
    start = perf_counter_ns()
    cli = old_cli() if generation == "3" else current_cli()
    imported = perf_counter_ns()
    status = cli()
    elapsed = perf_counter_ns() - imported
    measured = sum(row["self_ns"] for row in totals["main"].values())
    target = Path(os.environ["PERF_STAGES"])
    result = {
        "stages": totals,
        "decoder_processes": {
            path.name: json.loads(path.read_bytes())
            for path in sorted(target.parent.glob(f"{target.name}.*.child"))
        },
        "imports_and_hooks_ns": imported - start,
        "cli_ns": elapsed,
        "unattributed_main_ns": elapsed - measured,
        "code": status,
    }
    with target.open("x", encoding="utf8") as output:
        json.dump(result, output, indent=2)
    return status


if __name__ == "__main__":
    sys.exit(main())
elif __name__ == "__mp_main__" and os.environ.get("PERF_STAGES"):
    current_cli()
    Finalize(None, decoder_stats, exitpriority=1)
