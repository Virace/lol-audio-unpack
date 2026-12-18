"""直接批量导出，沿用单条播放候选、完整解码和独占写入规则。"""

from copy import copy
from functools import partial
from hashlib import sha256
from pathlib import Path

from . import diagnostics
from .automatic import Originals
from .collection import selected
from .delivery import deliver
from .layout import destinations, media_kind, original_format, version_folder
from .library import directory, store
from .products import checked_path
from .report import batch_stats, delivery_status, ticker

__all__ = ["export_files", "media_kind"]


def _link(path, original, check):
    if original.is_symlink() or original.stat().st_dev != path.parent.stat().st_dev:
        raise ValueError("硬链接需要和原件在同一卷，请关闭硬链接后导出")
    check()
    try:
        path.hardlink_to(original)
    except FileExistsError:
        if path.is_symlink() or not path.samefile(original):
            raise FileExistsError(
                f"已有文件不是该原件的硬链接，未覆盖 {path}"
            ) from None
        return False
    except OSError as exc:
        raise ValueError("无法创建硬链接，请关闭硬链接后导出") from exc
    return True


class _Writer:
    """一个目标的导出会话。连续交付同一位置的多种格式或事件时，只保留这一份原件。"""

    def __init__(self, options, originals, products, version, check, elapsed):
        self.single = copy(options)
        self.originals = originals
        self.products = products
        self.version = version
        self.check = check
        self.elapsed = elapsed
        self.previous = None
        self.data = self.digest = None

    def _raw_writer(self, clip, row):
        if row["format"] == "wav":
            return None
        if not self.single.hardlink:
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

    def save(self, relative, clip, row):
        # 合并成品前仍要为每个游戏位置登记原件和事件。离线只读当时入库的文件。
        number = row["id"]
        if clip is not self.previous:
            self.data = (
                self.originals.read(number, clip) if self.originals else clip.read()
            )
            if self.products is not None or self.single.hardlink:
                self.digest = sha256(self.data).digest()
            self.previous = clip

        self.single.select_ids = (number,)
        self.single.input_ext = original_format(clip.location)
        raw_write = self._raw_writer(clip, row)
        if self.products is not None:
            return self.products.save(
                self.single,
                relative,
                self.version,
                self.data,
                self.digest,
                raw_write,
                self.elapsed,
                self.check,
                row,
            )

        path = checked_path(self.single.export, relative, create=True)
        if raw_write is None:
            self.single.wav = path
            detail = {}
            deliver(
                self.data, self.single, detail, self.elapsed, self.check, reuse=True
            )
            created = not detail["reused"]
            row.update(frames=detail["frames"], sample_format=detail["pcm"]["format"])
        else:
            created = raw_write(path)
        return relative, "written" if created else "reused", path.stat().st_size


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
    prime=None,
):
    # 精确勾选一个同号位置时仍按完整目录命名，避免与同号的其他来源冲突。
    if pairs is None:
        pairs = selected(options, locations)
    pairs.sort(key=lambda pair: (pair[1].location["source"], pair[1].offset))
    root = options.export
    if (
        not options.offline
        and (options.group_event or options.descriptive)
        and relations is not None
    ):
        # 在线查询的关系迭代器还要供增量入库消费。离线清单已有完整的事件列表。
        relations = list(relations)
    paths = destinations(
        options, locations, pairs, relations, retry_files, result, prime=prime
    )

    client.check()
    originals = (
        None
        if options.offline
        else Originals(options, client, result, pairs, relations or ())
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
    writer = _Writer(options, originals, products, version, client.check, elapsed)
    for relative, (number, clip, event) in paths.items():
        row = {
            "id": number,
            "source": clip.location["source"],
            "file": relative.as_posix(),
            "format": relative.suffix[1:],
        }
        if event is not None:
            row["event"] = event
        try:
            actual, outcome, length = writer.save(relative, clip, row)
        except Exception as exc:  # noqa: BLE001  逐项保留解码和交付失败，来源变化必须停止。
            diagnostics.caught("export", exc)
            client.check()
            stats["unavailable"] += 1
            result.setdefault("export_errors", []).append(
                dict(row, error=f"{type(exc).__name__}: {exc}")
            )
        else:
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
