"""一次导出里的内容归并和独占发布。路径归属按选择顺序确定。"""

import os
from collections.abc import Callable
from concurrent.futures import Future
from contextlib import ExitStack
from dataclasses import dataclass
from functools import partial
from hashlib import file_digest, sha256
from pathlib import Path

from ..lookup.resources import identity
from ..messages import error
from .delivery import (
    BufferedWave,
    CompareWriter,
    decode_buffered,
    deliver,
    publish,
    staged,
)
from .library import directory
from .request import Request


def checked_path(root, relative, *, create=False):
    """逐级排除链接，避免经子目录联接把输出写到目标以外。"""
    folder = directory(root)
    for part in relative.parts[:-1]:
        folder = directory(folder / part, create=create)
    path = root / relative
    if path.is_symlink() or path.is_junction():
        raise error("output_path_link", FileExistsError, path=str(path))
    return path


class _DigestWriter:
    """解码器按预先确认的总帧数顺序写 WAV，摘要包含文件头及所有样本。"""

    def __init__(self, file):
        self.file = file
        self.digest = sha256()

    def write(self, data):
        # 解码器会续写未接收的部分，摘要只计入本次实际写出的字节。
        count = self.file.write(data)
        self.digest.update(data[:count])
        return count


@dataclass(frozen=True, slots=True)
class Receipt:
    relative: Path
    stamp: tuple
    digest: bytes
    frames: int | None = None
    sample_format: str | None = None


def _matches(path, digest):
    with path.open("rb") as file:
        return file_digest(file, "sha256").digest() == digest


def candidate(path, digest):
    return path.with_stem(f"{path.stem} - {digest.hex()[:12]}")


def _input_key(version, fmt, extension, digest):
    return version, "wav:" + extension if fmt == "wav" else fmt, digest


def _prior_copy(path, digest, raw_write):
    """用户移走了编辑版，先前为避让它生成的副本仍可能完好。只查这一处。"""
    alternate = candidate(path, digest)
    if not alternate.is_file() or alternate.is_symlink():
        return None
    if raw_write:
        try:
            return alternate, raw_write(alternate)
        except FileExistsError:
            return None
    return (alternate, False) if _matches(alternate, digest) else None


def _publish_wave(pending, path, digest, check):
    try:
        publish(pending, path, check)
    except FileExistsError:
        # 并发任务刚刚占名。与原件发布一样，只承认全文相同的普通文件。
        if path.is_symlink() or not path.is_file() or not _matches(path, digest):
            raise error(
                "wav_content_conflict", FileExistsError, path=str(path)
            ) from None
        return False
    return True


def _alternate_wave(path, digest, decoded, options, data, elapsed, check, row):
    if path.exists():
        if not path.is_file() or not _matches(path, digest):
            raise error(
                "wav_alternate_conflict", FileExistsError, path=str(path)
            ) from None
        return False
    if decoded is not None:
        with staged(path.parent) as alternate:
            alternate.file.write(decoded.content)
            return _publish_wave(alternate, path, digest, check)
    # 对照原名时没有另存 PCM。仅编辑版与生成内容不同且没有已有副本时再解码。
    options.wav = path
    detail = {}
    row["decodes"] = 2
    deliver(data, options, detail, elapsed, check, reuse=True)
    return not detail["reused"]


@dataclass(slots=True)
class PendingWave:
    """先并行解码，再按原序认领摘要、决定避让和发布。超预算时回到分块写。"""

    future: Future
    save: Callable

    def finish(self):
        return self.save(self.future.result())


class Products:
    def __init__(self, *, merge, history=None, retry=False, automatic=True):
        self.merge = merge
        self.records = history if history is not None else {}
        self.retry = retry or bool(self.records)
        self.automatic = automatic
        self.proven = {}
        self.cache = None

    def _previous(self, root, key):
        receipt = self.records.get(key)
        if receipt is None:
            return None
        path = checked_path(root, receipt.relative)
        if identity(path.stat()) != receipt.stamp:
            raise error("merged_file_changed", path=str(path))
        # 两次执行之间用户可自行编辑文件，重试时不能只比较大小和时间。
        if self.retry and not _matches(path, receipt.digest):
            raise error("merged_content_changed", path=str(path))
        return receipt

    def reuse(self, options, version, fmt, raw_digest, receipt):
        """命中磁盘记录仍要按本次顺序认领成品，不能抢占前面的同内容项。"""
        if self.merge:
            key = _input_key(version, fmt, options.input_ext, raw_digest)
            product = version, fmt, receipt.digest
            prior = self._previous(options.export, key) or self._previous(
                options.export, product
            )
            if prior is not None:
                self.records[key] = prior
                return prior, "merged"
            self.records[key] = self.records[product] = receipt
        return receipt, "reused"

    def prepare(
        self,
        submit,
        scheduled,
        options,
        relative,
        version,
        data,
        raw_digest,
        raw_write,
        elapsed,
        check,
        row,
        *,
        pool=None,
    ):
        """同组同内容只让第一份先写。收到结果后才把凭据交给后续位置。"""
        args = (
            options,
            relative,
            version,
            data,
            raw_digest,
            raw_write,
            elapsed,
            check,
            row,
        )
        key = _input_key(version, row["format"], options.input_ext, raw_digest)
        if self.merge and (key in scheduled or key in self.records):
            return partial(submit.run, self.save, *args)
        if row["format"] == "wav" and pool is not None and options.input_ext == "wem":
            # 子进程不接触路径。不同原件也可能产生同一成品，按原序决定谁发布。
            request = Request(
                client=options.client,
                select_ids=options.select_ids,
                input_ext=options.input_ext,
                sample_format=options.sample_format,
                pcm=True,
            )
            ready = pool.submit(decode_buffered, data, request)
            scheduled.add(key)
            row["decodes"] = 1
            return PendingWave(ready, partial(submit.run, self.save, *args))
        # 需要按内容合并时，不能让并发写出的顺序决定最终名称。自动避让重名是另一项选择。
        if not self.automatic and not self.merge:
            return submit(self.save, *args)
        # WEM 自动名末尾是媒体编号或来源后缀，与避让编辑版的 12 位摘要不同。
        if row["format"] != "wem" or options.filename:
            return partial(submit.run, self.save, *args)
        scheduled.add(key)
        return self._independent(submit, args)

    def _independent(self, submit, args):
        # 只有确定是全新的路径才交给线程写入。命中、避让和并发占名都在
        # 请求线程按原顺序核实，独立线程没有更改目标名称的权限。
        options, relative, _, _, raw_digest, *_ = args
        path = options.export / relative
        if path.exists() or candidate(path, raw_digest).exists():
            return partial(submit.run, self.save, *args)
        single = Products(merge=self.merge, automatic=False)
        finish = submit(single.save, *args)

        def commit():
            try:
                outcome = finish()
            except FileExistsError:
                return submit.run(self.save, *args)
            self.records.update(single.records)
            return outcome

        return commit

    def save(
        self,
        options,
        relative,
        version,
        data,
        raw_digest,
        raw_write,
        elapsed,
        check,
        row,
        decoded: BufferedWave | None = None,
    ):
        """相同输入只需解码一次。不同输入生成相同 WAV 时，只发布第一份。"""
        root = options.export
        fmt = row["format"]
        raw_key = _input_key(version, fmt, options.input_ext, raw_digest)
        if self.merge and (prior := self._previous(root, raw_key)):
            return prior, "merged"
        if (
            self.merge
            and decoded is not None
            and (prior := self._previous(root, (version, fmt, decoded.digest)))
        ):
            self.records[raw_key] = prior
            row.update(frames=decoded.frames, sample_format=decoded.sample_format)
            return prior, "merged"

        with ExitStack() as stack:
            path = checked_path(root, relative)
            digest = raw_digest
            if fmt == "wav":
                if path.exists():
                    if not path.is_file():
                        raise error("output_not_file", FileExistsError, path=str(path))
                    existing = stack.enter_context(path.open("rb"))
                    previous_stamp = identity(os.fstat(existing.fileno()))
                    pending = None
                    sink = CompareWriter(existing)
                else:
                    pending = stack.enter_context(staged(root))
                    sink = pending.file
                row["decodes"] = 1
                if decoded is None:
                    writer = _DigestWriter(sink)
                    detail = {}
                    options.wav = path
                    deliver(data, options, detail, elapsed, check, wav_buffer=writer)
                    row.update(
                        frames=detail["frames"], sample_format=detail["pcm"]["format"]
                    )
                    digest = writer.digest.digest()
                else:
                    row.update(
                        frames=decoded.frames, sample_format=decoded.sample_format
                    )
                    sink.write(decoded.content)
                    sink.flush()
                    if pending is None:
                        check()
                    digest = decoded.digest
                key = (version, fmt, digest)
                if self.merge and (prior := self._previous(root, key)):
                    self.records[raw_key] = prior
                    return prior, "merged"

            # 手填文件名必须保持原意。自动名碰到不同内容时，后缀只由成品决定。
            try:
                if (
                    self.automatic
                    and not options.filename
                    and not path.exists()
                    and (previous := _prior_copy(path, digest, raw_write))
                ):
                    path, created = previous
                    relative = path.relative_to(root)
                elif fmt != "wav":
                    created = raw_write(checked_path(root, relative, create=True))
                elif pending is None:
                    if identity(path.stat()) != previous_stamp:
                        raise error("merged_file_changed", path=str(path))
                    if not sink.matches or existing.read(1):
                        raise error(
                            "wav_content_conflict", FileExistsError, path=str(path)
                        )
                    created = False
                else:
                    created = _publish_wave(
                        pending,
                        checked_path(root, relative, create=True),
                        digest,
                        check,
                    )
            except FileExistsError:
                if (
                    not self.automatic
                    or options.filename
                    or not path.is_file()
                    or path.is_symlink()
                ):
                    raise
                relative = candidate(relative, digest)
                path = checked_path(root, relative)
                if fmt == "wav":
                    created = _alternate_wave(
                        path, digest, decoded, options, data, elapsed, check, row
                    )
                else:
                    created = raw_write(path)
            receipt = Receipt(
                relative,
                identity(path.stat()),
                digest,
                row.get("frames"),
                row.get("sample_format"),
            )
            if self.merge:
                self.records[raw_key] = receipt
                if fmt == "wav":
                    self.records[key] = receipt
            return receipt, "written" if created else "reused"
