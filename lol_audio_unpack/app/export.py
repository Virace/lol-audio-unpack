"""直接批量导出，沿用单条播放候选、完整解码和独占写入规则。"""

from copy import copy
from functools import partial
from hashlib import sha256

from ..failures import stop_reason
from ..lookup.resources import identity
from ..messages import error, error_fields
from . import diagnostics, file_jobs
from .automatic import Originals
from .collection import selected
from .export_names import ExportNames
from .layout import destinations, media_kind, original_format, version_folder
from .library import directory, store
from .products import PendingWave, Products, checked_path
from .report import batch_stats, delivery_status, ticker
from .reuse import Reuse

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


class _Writer:
    """一个目标的导出会话。连续交付同一位置的多种格式或事件时，只保留这一份原件。"""

    def __init__(self, reuse, client, elapsed, pool):
        self.reuse = reuse
        self.options = reuse.options
        self.originals = reuse.originals
        self.products = reuse.products
        self.version = reuse.version
        self.check = client.check
        self.pool = pool
        self.elapsed = elapsed
        self.previous = None
        self.data = self.digest = None
        self.skipped_reads = set()

    def checkpoint(self):
        # 先提交原件及关系，避免缓存承认一次未完成的库写入。
        if self.originals:
            self.originals.flush()
        self.check()
        self.reuse.flush()

    def _copy(self, path, *, clip, digest, data):
        # 已有同内容文件仍可能是上次导出的硬链接。交给原有冲突处理决定避让或报错。
        created = store(path, data, self.check)
        if not created and path.samefile(self.reuse.original_path(clip, digest)):
            raise error("copy_target_linked", FileExistsError, path=str(path))
        return created

    def _raw_writer(self, clip, row):
        if row["format"] == "wav":
            return None
        if not self.options.hardlink:
            return partial(self._copy, clip=clip, digest=self.digest, data=self.data)
        row["hardlink"] = True
        original = self.reuse.original_path(clip, self.digest)
        return partial(_link, original=original, check=self.check)

    def _hit(self, single, row, source, receipt):
        # 规划和领取之间可能有其他操作替换成品，命中不能绕过路径保护。
        path = checked_path(single.export, receipt.relative)
        if identity(path.stat()) != receipt.stamp:
            raise error("merged_file_changed", path=str(path))
        if source.path.is_symlink() or identity(source.path.stat()) != source.stamp:
            raise error("library_object_changed", path=str(source.path))
        if receipt.frames is not None:
            row.update(frames=receipt.frames, sample_format=receipt.sample_format)
        if row["format"] != "wav":
            if source.linked(path, receipt.stamp) != single.hardlink:
                code = (
                    "hardlink_target_conflict"
                    if single.hardlink
                    else "copy_target_linked"
                )
                raise error(code, FileExistsError, path=str(path))
            if single.hardlink:
                row["hardlink"] = True
        return self.products.reuse(
            single, self.version, row["format"], source.digest, receipt
        )

    def _plan(self, relative, clip, row, load, submit, scheduled):
        # WAD、索引和成品归并顺序均由本线程控制。后台任务只持有自己的请求副本和原件。
        single = copy(self.options)
        single.select_ids = (row["id"],)
        single.input_ext = original_format(clip.location)
        row["stage"] = "write"
        receipt = self.reuse.ready.get(relative)
        if isinstance(receipt, Exception):
            raise receipt
        source = self.reuse.inputs.get(id(clip))
        if receipt is None and clip is not self.previous:
            row["stage"] = "read"
            self.data = load()
            self.digest = sha256(self.data).digest()
            source = self.reuse.loaded(clip, self.digest)
            self.previous = clip
            self.skipped_reads.discard(id(clip))
            row["stage"] = "write"
        if receipt is not None and clip is not self.previous and load is None:
            self.skipped_reads.add(id(clip))
        if receipt is None and source and relative not in self.reuse.alternate:
            receipt = self.reuse.lookup(relative, source)
        if receipt is not None:
            scheduled.add((self.version, row["format"], receipt.digest))
            return partial(submit.run, self._hit, single, row, source, receipt)
        if alternate := self.reuse.alternate.get(relative):
            relative = alternate
            single.filename = relative.name
        return self.products.prepare(
            submit,
            scheduled,
            single,
            relative,
            self.version,
            self.data,
            self.digest,
            self._raw_writer(clip, row),
            self.elapsed,
            self.check,
            row,
            pool=self.pool,
        )

    def schedule(self, group, submit):
        """一个位置可连续导出多个格式或事件，原件只登记一次。"""
        if group[0][1][1] is not self.previous:
            self.previous = self.data = self.digest = None
        distinct = {}
        for relative, (number, clip, _) in group:
            if relative not in self.reuse.ready and clip is not self.previous:
                distinct.setdefault(id(clip), (number, clip))
        if not distinct:
            jobs = []
        elif self.originals:
            jobs = self.originals.prepare_group(list(distinct.values()), submit)
        else:
            # 离线位置各自打开原件，没有共用的 WAD 游标。
            jobs = [submit(clip.read) for _, clip in distinct.values()]
        loads = dict(zip(distinct, jobs, strict=True))
        work = []
        scheduled = set()
        for relative, (number, clip, event) in group:
            if submit.failure is not None:
                break
            row = {
                "id": number,
                "source": clip.location["source"],
                "file": relative.as_posix(),
                "format": relative.suffix[1:],
            }
            if event is not None:
                row["event"] = event
            save = file_jobs.defer_errors(
                submit.run,
                self._plan,
                relative,
                clip,
                row,
                loads.get(id(clip)),
                submit,
                scheduled,
            )
            work.append((relative, clip, row, save))
        for relative, clip, row, save in work:
            if isinstance(save, PendingWave):
                if submit.failure is not None:
                    save.future.cancel()
                    continue
                save = save.finish
            yield relative, clip, row, save


def _record(stats, row, relative, receipt, outcome):
    actual, length = receipt.relative, receipt.stamp[2]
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


def _failed(result, row, exc):
    diagnostics.caught("export", exc)
    result["batch"]["unavailable"] += 1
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


def _write_group(writer, group, result, dispatch):
    stats = result["batch"]
    for relative, clip, row, finish in writer.schedule(group, dispatch):
        try:
            receipt, outcome = finish()
        except file_jobs.NotStarted:
            continue
        except Exception as exc:  # noqa: BLE001  公共故障只报一次，收尾已开始的文件。
            if dispatch.stop(exc):
                continue
            writer.check()
            _failed(result, row, exc)
        else:
            row.pop("stage", None)
            _record(stats, row, relative, receipt, outcome)
            writer.reuse.remember(relative, clip, receipt, outcome)
            if not writer.options.summary:
                result["files"].append(row)
        if "decoded" in stats:
            stats["decoded"] += row.get("decodes", 0)
        else:
            row.pop("decodes", None)
    if dispatch.failure is not None:
        stats["unavailable"] += 1
        raise dispatch.failure


def _write(writer, paths, result, update, check_active):
    try:
        if check_active:
            check_active()
        with file_jobs.executor(len(paths)) as submit:
            dispatch = file_jobs.Dispatch(submit)
            for group in writer.reuse.blocks(paths):
                _write_group(writer, group, result, dispatch)
                if len(writer.reuse.pending) >= 1024:
                    writer.checkpoint()
                # 取消不能等下一次定时进度。已完成的一组仍需提交原件关系和成品凭据。
                try:
                    if check_active:
                        check_active()
                    if update:
                        update()
                except KeyboardInterrupt:
                    writer.checkpoint()
                    raise
        writer.checkpoint()
    finally:
        if writer.originals:
            writer.originals.stats["reused"] += len(writer.skipped_reads)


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
    check_active=None,
):
    # 精确勾选一个同号位置时仍按完整目录命名，避免与同号的其他来源冲突。
    if pairs is None:
        pairs = selected(options, locations, result)
    pairs.sort(key=export_order)
    root = options.export
    if (
        not options.offline
        and (options.group_event or options.descriptive)
        and relations is not None
    ):
        # 在线查询的关系迭代器还要供增量入库消费。离线清单已有完整的事件列表。
        relations = list(relations)
    names = names or ExportNames(
        options, result, for_library=True, merge=bool(products and products.merge)
    )
    paths = destinations(
        options, locations, pairs, relations, retry_files, result, names=names
    )

    # 精确重试在定位时就可能缺件。先计入，避免后续公共故障或取消丢失这部分结果。
    missing = len(result.get("export_errors", ()))
    stats = result["batch"] = batch_stats(len(paths) + missing, unavailable=missing)
    if products is not None:
        stats.update(merged=0, renamed=0, decoded=0)
    else:
        # 路径式脚本、独立 API 和明确要求分别保存的命令只接受本次规划的确切路径。
        products = Products(merge=False, automatic=False)
        if options.unified:
            stats["decoded"] = 0
    result["export"] = root
    if not options.summary:
        result["files"] = []
    update = ticker(result, on_progress)
    try:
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
        reuse = Reuse(
            options, paths, originals, products, version, retry_files is not None
        )
        pool = None
        if (
            decoders is not None
            and not (originals and originals.remote)
            and (remaining := reuse.remaining(paths))
        ):
            pool = decoders.for_target(remaining)
        writer = _Writer(reuse, client, elapsed, pool)
        _write(writer, paths, result, update, check_active)
    except (Exception, KeyboardInterrupt) as exc:
        if isinstance(exc, KeyboardInterrupt) or stop_reason(exc):
            stats["unstarted"] = (
                stats["total"] - stats["completed"] - stats["unavailable"]
            )
        raise
    result["status"] = delivery_status(result, stats)
