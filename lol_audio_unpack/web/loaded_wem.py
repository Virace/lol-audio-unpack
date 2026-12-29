"""可见行和试听只保留本次已经取得的完整 WEM。"""

from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field, replace
from functools import partial
from threading import Lock
from typing import NamedTuple

from league_tools import inspect_wem

from ..app import automatic, diagnostics
from ..lookup.resources import Client
from ..messages import error, error_fields
from .manifest_sessions import check_cancelled


def requested(data):
    if data.get("retain_wem") is not True:
        return False
    # 旧 save 可补取正文和大厅。两种意图互斥，不能按较宽的权限执行。
    if data.get("save", False) is not False:
        raise error("invalid_workbench_request")
    return True


def complete(data, location):
    """BNK 目录项可以只是一段预载。长度同时符合目录和 RIFF 声明才是原件。"""
    return (
        not location.get("lobby")
        and len(data) == location.get("bytes")
        and inspect_wem(data).status == "complete"
    )


class LibraryRead(NamedTuple):
    """仅本次实际从已登记位置校验过的原件可直接确认保存。"""

    data: bytes
    location: dict
    generation: object


class _SavingClient(Client):
    def check(self):
        # 发布文件和提交索引时都要确认参数请求仍有效。
        check_cancelled()
        super().check()


@dataclass
class _Reading:
    lock: Lock = field(default_factory=Lock)
    users: int = 0
    result: tuple | None = None


_reading = {}
_guard = Lock()


@contextmanager
def _reserve(key):
    with _guard:
        slot = _reading.setdefault(key, _Reading())
        slot.users += 1
    try:
        while not slot.lock.acquire(timeout=0.1):
            check_cancelled()
        try:
            check_cancelled()
            yield slot
        finally:
            slot.lock.release()
    finally:
        with _guard:
            slot.users -= 1
            if not slot.users:
                del _reading[key]


@contextmanager
def sharing(scope, pairs):
    """按固定顺序取得重叠位置。仅在途读者共享超出短缓存上限的原件。"""
    with ExitStack() as stack:
        yield {
            pair: stack.enter_context(_reserve((scope, pair))) for pair in sorted(pairs)
        }


class LoadedWems:
    """本批只登记读到的原件。库事务失败不影响已经可用的参数。"""

    def __init__(self):
        self.verified = set()
        self.pending = {}
        self.planned = {}
        self.failures = {}
        self.context = None

    def bind(self, client, result, clips, relations):
        self.context = client.stamps, result, clips.copy(), tuple(relations)

    def add(self, pair, data, location):
        if pair not in self.verified and complete(data, location):
            self.pending[pair] = data

    def failed(self, pairs, exc):
        code = diagnostics.request_id()
        diagnostics.background("parameters-save", code, exc)
        fields = error_fields(exc)
        self.failures.update({pair: {**fields, "request_id": code} for pair in pairs})

    def commit(self, args):
        stamps, result, clips, relations = self.context
        pairs = []
        for pair in self.pending:
            if pair not in clips:
                self.failed([pair], error("selection_source_incomplete"))
                continue
            pairs.append((pair[0], clips[pair]))
        if not pairs:
            return
        # 读者仍持有原目录和凭据。单独收尾写库，事务提交后才发布成功标记。
        with ExitStack() as stack:
            client = _SavingClient(stack)
            client.stamps.update(stamps)
            client.check()
            store = automatic.Originals(args, client, result, pairs, relations)
            buffered = {
                i: self.pending[n, clip.location["source"]]
                for i, (n, clip) in enumerate(pairs)
            }
            # 原区间已核过内容和来源。保留同一次读取的世代，供事务后复核覆盖。
            ready = {
                i: replace(read, data=buffered[i])
                for i, (n, clip) in enumerate(pairs)
                if (read := self.planned.get((n, clip.location["source"])))
            }
            jobs = store.prepare_group(pairs, partial, buffered=buffered, ready=ready)
            for (number, clip), job in zip(pairs, jobs, strict=True):
                pair = number, clip.location["source"]
                try:
                    if job() != self.pending[pair]:
                        raise error("preview_original_mismatch")
                except Exception as exc:  # noqa: BLE001  每个位置独立报告，其他成功件仍可登记。
                    self.failed([pair], exc)
        self.verified.update(self.pending.keys() - self.failures.keys())

    def report(self, pair, value):
        if issue := self.failures.get(pair):
            return dict(value, retention={"status": "failed", **issue})
        status = "saved" if pair in self.verified else "skipped"
        return dict(value, retention={"status": status})
