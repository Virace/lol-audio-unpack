"""按本次选择核实原件和成品，各自只在文件身份变化时复核正文。"""

from dataclasses import dataclass, replace
from hashlib import file_digest
from pathlib import Path

from ..failures import stop_reason
from ..lookup.resources import identity
from ..messages import error
from . import file_jobs
from .export_cache import ExportCache, Product, path_key
from .layout import original_format
from .products import candidate, checked_path


@dataclass(slots=True)
class Original:
    path: Path
    digest: bytes
    stamp: tuple
    verified: bool

    def linked(self, path, stamp):
        """同卷且文件编号相同才是同一原件，缺少编号时交给文件系统核对。"""
        if stamp[1] and self.stamp[1]:
            return stamp[:2] == self.stamp[:2]
        return path.samefile(self.path)


def _same_content(path, current, previous, digest):
    if current[2] != previous[2]:
        return False
    # 没有可靠文件编号时，每次核对完整摘要。仅凭长度和时间不能证明没有换件。
    if current == previous and current[1]:
        return True
    with path.open("rb") as file:
        matches = file_digest(file, "sha256").digest() == digest
    return matches and identity(path.stat()) == current


def _format(relative, options):
    # 解码器或循环规则改变时更新这一代。原件不受 WAV 默认值和采样选项影响。
    if relative.suffix == ".wav":
        return "wav:1:" + options.sample_format
    return relative.suffix[1:]


class Reuse:
    """开始调度前排除已完成的文件；新来源读出原件后再核对一次已有成品。"""

    def __init__(self, options, paths, originals, products, version, retry):
        self.options = options
        self.root = options.export
        self.originals = originals
        self.products = products
        self.version = version
        self.alternates = products.automatic and not options.filename
        enabled = options.keep_ogg and not retry and not products.retry
        # 同一份工作台勾选按来源分组执行，沿用本次已经确认的缓存可用性。
        if enabled and products.cache is not None and products.cache.root == self.root:
            self.cache = products.cache
        else:
            self.cache = ExportCache(self.root, enabled)
            if enabled:
                products.cache = self.cache
        self.records = self.cache.load(paths, alternates=self.alternates)
        self.current = {
            item.receipt.relative: item
            for records in self.records.values()
            for item in records
        }
        self.pending = {}
        self.inputs = {}
        self.ready = {}
        self.alternate = {}
        self.planned = {}
        self.missing = set()
        self.waiting = set()
        if self.records or products.proven:
            self._plan(paths)
        # 当前批晚出现的命中不能抢占早先尚未读出的原件。实际执行只认已领取的成品。
        self.planned.clear()

    def original_path(self, clip, digest):
        if self.originals:
            return self.originals.objects.path(
                digest.hex(), lobby=bool(clip.location.get("lobby"))
            )
        return Path(clip.location["file"])

    def _original(self, clip, digest, *, loaded=False):
        path = self.original_path(clip, digest)
        if path.is_symlink():
            raise error("library_object_symlink", path=str(path))
        stamp = identity(path.stat())
        if stamp[2] != clip.location["bytes"]:
            raise error("library_object_changed", path=str(path))
        return Original(path, digest, stamp, loaded)

    def _registered(self, number, clip):
        key = id(clip)
        if key not in self.inputs:
            digest = (
                self.originals.registered(number, clip)
                if self.originals
                else clip.location.get("sha256")
            )
            source = None
            if digest and "recovery_issue" not in clip.location:
                try:
                    source = self._original(clip, bytes.fromhex(digest))
                except FileNotFoundError:
                    # 在线回原位置补缺，离线沿用实际读取时的缺件报告。
                    pass
            self.inputs[key] = source
        return self.inputs[key]

    def _plan(self, paths):
        for relative, (number, clip, _) in paths.items():
            if relative in self.records or self.products.proven or self.planned:
                self._verify(relative, number, clip, planning=True)

    def _verify(self, relative, number, clip, *, planning=False):
        try:
            if (source := self._registered(number, clip)) and (
                hit := self.lookup(relative, source, planning=planning)
            ):
                self.ready[relative] = hit
        except (OSError, ValueError) as exc:
            # 整批故障在核对时就已确认，不能等轮到这件才停止前面缺件的补写。
            if stop_reason(exc):
                raise
            # 用户编辑等局部冲突仍留在该项自己的位置报告。
            self.ready[relative] = exc

    def blocks(self, paths):
        """合并过的成品只补一次。先领取前一份，再判后续位置能否免读和免解码。"""
        for group in file_jobs.blocks(
            paths.items(), lambda item: item[1][1].location.get("bytes", 0)
        ):
            start = 0
            for index, (relative, (number, clip, _)) in enumerate(group):
                if relative not in self.waiting:
                    continue
                if index > start:
                    yield group[start:index]
                    start = index
                # 修复失败时仍会走原本的读取和发布流程，不漏掉可独立交付的后项。
                self._verify(relative, number, clip)
            yield group[start:]

    def remaining(self, paths):
        return sum(
            path.suffix == ".wav"
            and path not in self.ready
            and path not in self.waiting
            and original_format(clip.location) == "wem"
            for path, (_, clip, _) in paths.items()
        )

    def loaded(self, clip, digest):
        if not self.cache.enabled:
            return None
        source = self._original(clip, digest, loaded=True)
        self.inputs[id(clip)] = source
        return source

    def _proof(self, relative, fmt, source):
        if self.products.merge:
            key = self.version, fmt, source.digest
            prior = self.products.proven.get(key) or self.planned.get(key)
            if prior is not None:
                return prior
        for item in self.records.get(relative, ()):
            if item.format == fmt and source.digest in item.inputs:
                return item
        return None

    def lookup(self, relative, source, *, planning=False):
        fmt = _format(relative, self.options)
        item = self._proof(relative, fmt, source)
        if item is None:
            return None
        if not source.verified:
            if not _same_content(
                source.path, source.stamp, item.inputs[source.digest], source.digest
            ):
                raise error("library_object_changed", path=str(source.path))
            source.verified = True
        receipt = item.receipt
        if self.products.merge and planning:
            for digest in item.inputs:
                self.planned.setdefault((self.version, fmt, digest), item)
            if receipt.relative in self.missing:
                self.waiting.add(relative)
                return None
        path = checked_path(self.root, receipt.relative)
        try:
            current = identity(path.stat())
        except FileNotFoundError:
            if self.products.merge and planning:
                self.missing.add(receipt.relative)
            return None
        if (
            fmt in {"wem", "ogg"}
            and source.linked(path, current) != self.options.hardlink
        ):
            return None
        if not _same_content(path, current, receipt.stamp, receipt.digest):
            return self._conflict(relative, receipt)
        if current != receipt.stamp:
            receipt = replace(receipt, stamp=current)
        return receipt

    def _conflict(self, relative, receipt):
        path = self.root / receipt.relative
        if not self.alternates:
            code = (
                "wav_content_conflict"
                if relative.suffix == ".wav"
                else "file_content_conflict"
            )
            raise error(code, FileExistsError, path=str(path))
        alternate = candidate(relative, receipt.digest)
        if alternate != receipt.relative:
            # 用户修改过原名对应的成品。只允许既有避让名，不能再追加第二个后缀。
            self.alternate[relative] = alternate

    def remember(self, relative, clip, receipt, outcome):
        if not self.cache.enabled or not (source := self.inputs.get(id(clip))):
            return
        fmt = _format(relative, self.options)
        key = receipt.relative
        item = self.current.get(key)
        if item is None and outcome == "merged":
            # 跨目标合并时保留第一份成品在本次核实过的全部输入。
            item = self.products.proven.get((self.version, fmt, source.digest))
            if item is None:
                return
        if item is None or item.receipt.digest != receipt.digest or item.format != fmt:
            base = path_key(self.root / relative) if relative != key else b""
            item = Product(receipt, fmt, {}, base)
        if self.products.merge:
            for digest in item.inputs:
                self.products.proven.setdefault((self.version, fmt, digest), item)
            self.products.proven[self.version, fmt, source.digest] = item
        if (
            item.receipt.stamp == receipt.stamp
            and item.inputs.get(source.digest) == source.stamp
        ):
            return
        item.receipt = receipt
        item.inputs[source.digest] = source.stamp
        self.current[key] = self.pending[key] = item

    def flush(self):
        if self.pending:
            self.cache.store(self.pending)
            self.pending.clear()
