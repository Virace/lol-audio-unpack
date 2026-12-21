"""一次导出里的成品归并。只在执行及失败重试期间保留凭据。"""

from collections.abc import Callable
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
class _Receipt:
    relative: Path
    stamp: tuple
    digest: bytes


def _matches(path, digest):
    with path.open("rb") as file:
        return file_digest(file, "sha256").digest() == digest


def _candidate(path, digest):
    return path.with_stem(f"{path.stem} - {digest.hex()[:12]}")


def _input_key(version, fmt, extension, digest):
    return version, "wav:" + extension if fmt == "wav" else fmt, digest


def _prior_copy(path, digest, raw_write):
    """用户移走了编辑版，先前为避让它生成的副本仍可能完好。只查这一处。"""
    candidate = _candidate(path, digest)
    if not candidate.is_file() or candidate.is_symlink():
        return None
    if raw_write:
        try:
            return candidate, raw_write(candidate)
        except FileExistsError:
            return None
    return (candidate, False) if _matches(candidate, digest) else None


@dataclass(slots=True)
class PendingWave:
    """先让整组开始解码，再按原序给每种成品的第一份安排独立写入。"""

    receive: Callable[[], BufferedWave | None]
    ordered: Callable
    independent: Callable
    version: str | None

    def dispatch(self, scheduled, records):
        wave = self.receive()
        if wave is None:
            return self.ordered
        key = self.version, "wav", wave.digest
        if key in records or key in scheduled:
            return partial(self.ordered, decoded=wave)
        scheduled.add(key)
        return self.independent(decoded=wave)


class Products:
    def __init__(self, *, merge, history=None):
        self.merge = merge
        self.records = history if history is not None else {}
        self.retry = bool(self.records)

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
        if options.filename or key in scheduled or key in self.records:
            return partial(self.save, *args)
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
            return PendingWave(
                ready.result,
                partial(self.save, *args),
                partial(self._independent, submit, args),
                version,
            )
        # WEM 自动名末尾是媒体编号或来源后缀，与避让编辑版的 12 位摘要不同。
        if row["format"] != "wem":
            return partial(self.save, *args)
        scheduled.add(key)
        return self._independent(submit, args)

    def _independent(self, submit, args, *, decoded=None):
        single = Products(merge=self.merge)
        finish = submit(single.save, *args, decoded)

        def commit():
            outcome = finish()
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
            return prior.relative, "merged", 0

        with ExitStack() as stack:
            path = checked_path(root, relative)
            digest = raw_digest
            if fmt == "wav":
                if path.exists():
                    if not path.is_file():
                        raise error("output_not_file", FileExistsError, path=str(path))
                    existing = stack.enter_context(path.open("rb"))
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
                    check()
                    digest = decoded.digest
                key = (version, fmt, digest)
                if self.merge and (prior := self._previous(root, key)):
                    self.records[raw_key] = prior
                    return prior.relative, "merged", 0

            # 手填文件名必须保持原意。自动名碰到不同内容时，后缀只由成品决定。
            try:
                if (
                    not options.filename
                    and not path.exists()
                    and (previous := _prior_copy(path, digest, raw_write))
                ):
                    path, created = previous
                    relative = path.relative_to(root)
                elif fmt != "wav":
                    created = raw_write(checked_path(root, relative, create=True))
                elif pending is None:
                    if not sink.matches or existing.read(1):
                        raise error(
                            "wav_content_conflict", FileExistsError, path=str(path)
                        )
                    created = False
                else:
                    publish(pending, checked_path(root, relative, create=True), check)
                    created = True
            except FileExistsError:
                if options.filename or not path.is_file() or path.is_symlink():
                    raise
                relative = _candidate(relative, digest)
                path = checked_path(root, relative)
                if fmt == "wav":
                    if path.exists():
                        if not path.is_file() or not _matches(path, digest):
                            raise error(
                                "wav_alternate_conflict",
                                FileExistsError,
                                path=str(path),
                            ) from None
                        created = False
                    else:
                        # 已有成品被编辑时才需要重新输出，原有文件全程只读。
                        options.wav = path
                        detail = {}
                        row["decodes"] = 2
                        deliver(data, options, detail, elapsed, check, reuse=True)
                        created = not detail["reused"]
                else:
                    created = raw_write(path)
            stat = path.stat()
            if self.merge:
                receipt = _Receipt(relative, identity(stat), digest)
                self.records[raw_key] = receipt
                if fmt == "wav":
                    self.records[key] = receipt
            return relative, "written" if created else "reused", stat.st_size
