"""工作台部分成功时的提示，保留排查编号和可按语言重新显示的业务原因。"""

from ..app import diagnostics
from ..messages import error, error_fields, known_error_code, localized


def warning(code: str, exc: Exception, **params) -> dict:
    """按失败步骤记录有限的诊断信息。不能把系统异常正文或调用方参数写进日志。"""
    number = diagnostics.request_id()
    diagnostics.background(code, number, exc)
    detail = dict(error_fields(error(code, **params)), request_id=number)
    if known_error_code(exc):
        detail["cause"] = error_fields(exc)
    return detail


def warning_fields(details: list[dict]) -> dict:
    """已缓存的装备索引可跨语言复用。只重绘警告，保留原有字符串列表和顺序。"""
    rows = []
    for detail in details:
        row = localized(detail)
        if cause := detail.get("cause"):
            row = dict(row, cause=localized(cause))
        rows.append(row)
    return {"warnings": [row["error"] for row in rows], "warning_details": rows}
