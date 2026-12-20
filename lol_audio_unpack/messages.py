"""面向用户的说明与错误。界面语言只在当前请求内生效，不参与来源和路径判断。"""

import json
from contextlib import contextmanager
from functools import cache
from pathlib import Path
from threading import local

LANGUAGES = ("zh", "en")
_request = local()


def current_language() -> str:
    """独立 API 及没有显式绑定的线程沿用中文，不读取主机或工作台偏好。"""
    return getattr(_request, "language", "zh")


@contextmanager
def using_language(language: str):
    """调用方可嵌套执行另一请求，退出时恢复原语言。后台任务需显式带入语言。"""
    if language not in LANGUAGES:
        raise error("invalid_language")
    previous = current_language()
    _request.language = language
    try:
        yield
    finally:
        _request.language = previous


@cache
def _catalog() -> dict[str, dict[str, str]]:
    # 只在需要给出说明时读取。共享包不依赖工作台目录或前端构建产物。
    entries = {}
    for file in sorted(Path(__file__).with_name("i18n").rglob("*.json")):
        entries.update(json.loads(file.read_bytes()))
    return entries


def _value(value, language):
    if isinstance(value, (tuple, list)):
        if not value:
            return "无" if language == "zh" else "none"
        return ("、" if language == "zh" else ", ").join(map(str, value))
    return str(value)


def message(code: str, *, language: str | None = None, **params) -> str:
    """用业务码和显式参数生成整句。译文缺项不能覆盖原来的失败事实。"""
    language = language or current_language()
    entries = _catalog().get(code, {})
    for key in (language, "en" if language == "zh" else "zh"):
        if template := entries.get(key):
            try:
                return template.format_map(
                    {k: _value(v, key) for k, v in params.items()}
                )
            except KeyError, ValueError:
                continue
    return (
        "操作失败，请核对选择后重试。"
        if language == "zh"
        else "Check your selection and try again."
    )


def describe_error(exc: Exception, code: str, params: dict) -> None:
    """仅标记项目已筛选的参数。依赖库的同名属性不属于对外协议。"""
    exc.error_code = code
    exc.error_params = params
    exc._lau_error = True


def known_error_code(exc: BaseException) -> str | None:
    if not getattr(exc, "_lau_error", False):
        return None
    code = getattr(exc, "error_code", None)
    return code if isinstance(code, str) and code in _catalog() else None


def error(code: str, exception=ValueError, /, **params) -> Exception:
    """保留原有异常类型。只传入该错误码允许向用户展示的参数。"""
    exc = exception(message(code, **params))
    describe_error(exc, code, params)
    return exc


def _fallback(exc: BaseException) -> str:
    if isinstance(exc, FileNotFoundError):
        return "file_not_found"
    if isinstance(exc, FileExistsError):
        return "file_exists"
    if isinstance(exc, PermissionError):
        return "permission_denied"
    if isinstance(exc, OSError):
        return "io_error"
    return "operation_failed"


def error_fields(exc: BaseException, language: str | None = None) -> dict:
    """供 API、任务及 HTTP 共用。未知系统或第三方异常的原文可能包含敏感数据。"""
    known = known_error_code(exc)
    code = known or _fallback(exc)
    params = exc.error_params if known else {}
    fields = {
        "error": message(code, language=language, **params),
        "error_code": code,
        "error_params": params,
    }
    if known and (field := getattr(exc, "field", None)):
        fields["choice"] = field
    return fields


def localized(record: dict, language: str | None = None) -> dict:
    """重绘已有失败记录，不修改缓存、原始清单或旧记录中仅有的说明。"""
    code = record.get("error_code")
    if not isinstance(code, str) or code not in _catalog():
        return record
    return dict(
        record, error=message(code, language=language, **record.get("error_params", {}))
    )
