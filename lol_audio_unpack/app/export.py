"""直接批量导出，沿用单条播放候选、完整解码和独占写入规则。"""

from copy import copy
from functools import partial
from hashlib import sha256
from pathlib import Path
from time import perf_counter

from ..lookup.resources import check_sources
from ..messages import error, error_fields
from . import diagnostics, file_jobs
from .automatic import Originals
from .collection import selected
from .delivery import deliver
from .export_names import ExportNames
from .layout import destinations, media_kind, original_format, version_folder
from .library import directory, store
from .products import PendingWave, checked_path
from .report import batch_stats, delivery_status, ticker

__all__ = ["export_files", "export_order", "media_kind"]


def export_order(pair):
    """预览和实际写入都按来源与容器内偏移排序，确保共用成品归到同一位置。"""
    return pair[1].location["source"], pair[1].offset


def _link(path, original, check):
    if original.is_symlink() or original.stat().st_dev != path.parent.stat().st_dev:
        raise error("hardlink_volume_mismatch")
    check()
    try:
        path.hardlink_to(original)
    except FileExistsError:
        if path.is_symlink() or not path.samefile(original):
            raise error(
                "hardlink_target_conflict", FileExistsError, path=str(path)
            ) from None
        return False
    except OSError as exc:
        raise error("hardlink_creation_failed") from exc
    return True


def _save_original(root, relative, raw_write):
    path = checked_path(root, relative, create=True)
    created = raw_write(path)
    return relative, "written" if created else "reused", path.stat().st_size


def _save_wav(single, relative, data, check, elapsed):
    path = single.wav = checked_path(single.export, relative, create=True)
    detail = {}
    deliver(data, single, detail, elapsed, check, reuse=True)
    outcome = "reused" if detail["reused"] else "written"
    return (
        (relative, outcome, path.stat().st_size),
        detail["frames"],
        detail["pcm"]["format"],
    )


def _decode(single, relative, data, stamps):
    """进程间只传单项请求、原件和来源身份。WAV 在输出卷上分块写入。"""
    start = perf_counter()
    return _save_wav(
        single,
        relative,
        data,
        partial(check_sources, stamps),
        lambda: (perf_counter() - start) * 1000,
    )


class _Writer:
    """一个目标的导出会话。连续交付同一位置的多种格式或事件时，只保留这一份原件。"""

    def __init__(self, options, originals, products, version, client, elapsed, pool):
        self.options = options
        self.originals = originals
        self.products = products
        self.version = version
        self.check = client.check
        self.stamps = client.stamps
        self.pool = pool
        self.elapsed = elapsed
        self.previous = None
        self.data = self.digest = None

    def _raw_writer(self, clip, row):
        if row["format"] == "wav":
            return None
        if not self.options.hardlink:
            return partial(store, data=self.data, check=self.check)
        row["hardlink"] = True
        original = (
            self.originals.objects.path(
                self.digest.hex(), lobby=bool(clip.location.get("lobby"))
            )
            if self.originals
            else Path(clip.location["file"])
        )
        return partial(_link, original=original, check=self.check)

    def _plan(self, relative, clip, row, load, submit, scheduled):
        # WAD、索引和成品归并顺序均由本线程控制。后台任务只持有自己的请求副本和原件。
        number = row["id"]
        if clip is not self.previous:
            row["stage"] = "read"
            self.data = load()
            if self.products is not None or self.options.hardlink:
                self.digest = sha256(self.data).digest()
            self.previous = clip

        row["stage"] = "write"
        single = copy(self.options)
        single.select_ids = (number,)
        single.input_ext = original_format(clip.location)
        raw_write = self._raw_writer(clip, row)
        if self.products is not None:
            return self.products.prepare(
                submit,
                scheduled,
                single,
                relative,
                self.version,
                self.data,
                self.digest,
                raw_write,
                self.elapsed,
                self.check,
                row,
                pool=self.pool,
            )
        if raw_write is not None:
            return submit(_save_original, single.export, relative, raw_write)
        if self.pool is None:
            finish = submit(
                _save_wav, single, relative, self.data, self.check, self.elapsed
            )
        else:
            finish = self.pool.submit(
                _decode, single, relative, self.data, dict(self.stamps)
            ).result

        def commit():
            outcome, frames, sample_format = finish()
            row.update(frames=frames, sample_format=sample_format)
            return outcome

        return commit

    def schedule(self, group, submit):
        """一个位置可连续导出多个格式或事件，原件只登记一次。"""
        if group[0][1][1] is not self.previous:
            self.previous = self.data = self.digest = None
        distinct = {}
        for _, (number, clip, _) in group:
            if clip is not self.previous:
                distinct.setdefault(id(clip), (number, clip))
        if self.originals:
            jobs = self.originals.prepare_group(list(distinct.values()), submit)
        else:
            # 离线位置各自打开原件，没有共用的 WAD 游标。
            jobs = [submit(clip.read) for _, clip in distinct.values()]
        loads = dict(zip(distinct, jobs, strict=True))
        work = []
        scheduled = set()
        for relative, (number, clip, event) in group:
            row = {
                "id": number,
                "source": clip.location["source"],
                "file": relative.as_posix(),
                "format": relative.suffix[1:],
            }
            if event is not None:
                row["event"] = event
            save = file_jobs.defer_errors(
                self._plan,
                relative,
                clip,
                row,
                loads.get(id(clip)),
                submit,
                scheduled,
            )
            work.append((relative, row, save))
        if self.products is not None and self.pool is not None:
            for index, (relative, row, job) in enumerate(work):
                if isinstance(job, PendingWave):
                    save = file_jobs.defer_errors(
                        job.dispatch, scheduled, self.products.records
                    )
                    work[index] = relative, row, save
        return work


def _record(stats, row, relative, actual, outcome, length):
    row["file"] = actual.as_posix()
    if outcome == "merged":
        stats["merged"] += 1
        stats["total"] -= 1
        row["merged"] = True
        return
    if actual != relative:
        stats["renamed"] += 1
        row["renamed"] = True
    stats["completed"] += 1
    stats[outcome] += 1
    stats["bytes"] += length
    if outcome == "written":
        stats["written_bytes"] += length
    row.update(bytes=length, reused=outcome == "reused")


def export_files(
    options,
    client,
    locations,
    result,
    elapsed,
    on_progress,
    *,
    pairs=None,
    relations=None,
    retry_files=None,
    products=None,
    names=None,
    decoders=None,
):
    # 精确勾选一个同号位置时仍按完整目录命名，避免与同号的其他来源冲突。
    if pairs is None:
        pairs = selected(options, locations)
    pairs.sort(key=export_order)
    root = options.export
    if (
        not options.offline
        and (options.group_event or options.descriptive)
        and relations is not None
    ):
        # 在线查询的关系迭代器还要供增量入库消费。离线清单已有完整的事件列表。
        relations = list(relations)
    names = names or ExportNames(options, result, for_library=True)
    paths = destinations(
        options, locations, pairs, relations, retry_files, result, names=names
    )

    client.check()
    originals = (
        None
        if options.offline
        else Originals(
            options, client, result, pairs, relations or (), labels=names.loaded
        )
    )
    directory(root, create=True)
    version = version_folder(options, result)
    stats = result["batch"] = batch_stats(len(paths))
    if products is not None:
        stats.update(merged=0, renamed=0, decoded=0)
    result["export"] = root
    if not options.summary:
        result["files"] = []
    update = ticker(result, on_progress)
    pool = None
    if decoders is not None:
        pool = decoders.for_target(sum(path.suffix == ".wav" for path in paths))
    writer = _Writer(options, originals, products, version, client, elapsed, pool)
    with file_jobs.executor(len(paths)) as submit:
        for group in file_jobs.blocks(
            paths.items(), lambda item: item[1][1].location.get("bytes", 0)
        ):
            for relative, row, finish in writer.schedule(group, submit):
                try:
                    actual, outcome, length = finish()
                except Exception as exc:  # noqa: BLE001  逐项保留解码和交付失败，来源变化必须停止。
                    diagnostics.caught("export", exc)
                    client.check()
                    stats["unavailable"] += 1
                    fields = error_fields(exc)
                    if fields["error_code"] in {
                        "audio_decode_failed",
                        "audio_payload_empty",
                        "decoder_format_mismatch",
                        "decode_sample_format_invalid",
                        "pcm_first_block_invalid",
                        "wav_stream_failed",
                    }:
                        row["stage"] = "decode"
                    result.setdefault("export_errors", []).append(dict(row, **fields))
                else:
                    row.pop("stage", None)
                    _record(stats, row, relative, actual, outcome, length)
                    if not options.summary:
                        result["files"].append(row)
                if products is not None:
                    stats["decoded"] += row.get("decodes", 0)
            if update:
                update()
    if originals:
        originals.flush()
    client.check()
    result["status"] = delivery_status(result, stats)
