"""一次导出里的成品归并。只在执行及失败重试期间保留凭据。"""

from contextlib import ExitStack
from dataclasses import dataclass
from hashlib import file_digest, sha256
from pathlib import Path

from ..lookup.resources import identity
from .delivery import CompareWriter, deliver, publish, staged
from .library import directory


def checked_path(root, relative, *, create=False):
    """逐级排除链接，避免经子目录联接把输出写到目标以外。"""
    folder = directory(root)
    for part in relative.parts[:-1]:
        folder = directory(folder / part, create=create)
    path = root / relative
    if path.is_symlink() or path.is_junction():
        raise FileExistsError(f"输出位置为链接，拒绝写入 {path}")
    return path


class _DigestWriter:
    """解码器按预先确认的总帧数顺序写 WAV，摘要包含文件头及所有样本。"""

    def __init__(self, file):
        self.file = file
        self.digest = sha256()

    def write(self, data):
        self.digest.update(data)
        return self.file.write(data)

    def flush(self):
        self.file.flush()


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
            raise ValueError(f"已合并的文件发生变化，请重新核对 {path}")
        # 两次执行之间用户可自行编辑文件，重试时不能只比较大小和时间。
        if self.retry and not _matches(path, receipt.digest):
            raise ValueError(f"已合并的文件内容已变化，请重新核对 {path}")
        return receipt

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
    ):
        """相同输入只需解码一次。不同输入生成相同 WAV 时，只发布第一份。"""
        root = options.export
        fmt = row["format"]
        raw_key = (
            version,
            "wav:" + options.input_ext if fmt == "wav" else fmt,
            raw_digest,
        )
        if self.merge and (prior := self._previous(root, raw_key)):
            return prior.relative, "merged", 0

        with ExitStack() as stack:
            path = checked_path(root, relative)
            digest = raw_digest
            if fmt == "wav":
                if path.exists():
                    if not path.is_file():
                        raise FileExistsError(f"已有目标不是普通文件 {path}")
                    existing = stack.enter_context(path.open("rb"))
                    sink = CompareWriter(existing)
                else:
                    sink = stack.enter_context(staged(root))
                writer = _DigestWriter(sink)
                detail = {}
                options.wav = path
                row["decodes"] = 1
                deliver(data, options, detail, elapsed, check, wav_buffer=writer)
                digest = writer.digest.digest()
                row.update(
                    frames=detail["frames"], sample_format=detail["pcm"]["format"]
                )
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
                elif isinstance(sink, CompareWriter):
                    if not sink.matches or existing.read(1):
                        raise FileExistsError(f"已有 WAV 内容不同，未覆盖 {path}")
                    created = False
                else:
                    publish(sink, checked_path(root, relative, create=True), check)
                    created = True
            except FileExistsError:
                if options.filename or not path.is_file() or path.is_symlink():
                    raise
                relative = _candidate(relative, digest)
                path = checked_path(root, relative)
                if fmt == "wav":
                    if path.exists():
                        if not path.is_file() or not _matches(path, digest):
                            raise FileExistsError(
                                f"备用 WAV 文件名也已被占用，未覆盖 {path}"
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
