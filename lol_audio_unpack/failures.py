"""来源读取、文件交付和已知磁盘错误共用的整批停止条件。"""

import errno

from .messages import known_error_code

_FULL = {errno.ENOSPC}
if hasattr(errno, "EDQUOT"):
    _FULL.add(errno.EDQUOT)


def stop_reason(exc: BaseException) -> str | None:
    """只认能确认影响整批的原因。通用 I/O 错误或单个不可用分片仍按项处理。"""
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        code = known_error_code(exc)
        if code in {
            "collection_version_changed",
            "batch_source_changed",
            "cdn_service_unavailable",
            "storage_full",
            "storage_disconnected",
        }:
            return code
        # Client.check 对已打开文件身份变化抛 RuntimeError。单个位置的摘要冲突不代表整批变化。
        if code == "source_changed" and isinstance(exc, RuntimeError):
            return code
        if getattr(exc, "sqlite_errorname", None) == "SQLITE_FULL":
            return "storage_full"
        if isinstance(exc, OSError):
            windows = getattr(exc, "winerror", None)
            if windows in {39, 112} or exc.errno in _FULL:
                return "storage_full"
            if windows in {21, 55, 1167} or exc.errno in {errno.ENODEV, errno.ENXIO}:
                return "storage_disconnected"
        # 仅沿显式包装追溯，不能把已处理的缓存异常当作后续交付失败的原因。
        exc = exc.__cause__
    return None
