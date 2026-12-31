"""命令行只读用户的显示语言偏好，不修改区域设置或游戏语言。"""

import os
import re
import sys


def _windows_languages() -> list[str]:
    import ctypes as c

    read = c.WinDLL("kernel32").GetUserPreferredUILanguages
    read.argtypes = (
        c.c_ulong,
        c.POINTER(c.c_ulong),
        c.c_wchar_p,
        c.POINTER(c.c_ulong),
    )
    read.restype = c.c_int
    count, length = c.c_ulong(), c.c_ulong()
    # MUI_LANGUAGE_NAME 返回按用户偏好排列的语言名。长度以宽字符计，含末尾双 NUL。
    names = 0x08
    if not read(names, c.byref(count), None, c.byref(length)) or not length.value:
        return []
    buffer = c.create_unicode_buffer(length.value)
    if not read(names, c.byref(count), buffer, c.byref(length)):
        return []
    return buffer[: length.value].split("\0")[: count.value]


def _mac_languages() -> list[str]:
    import ctypes as c

    cf = c.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    cf.CFLocaleCopyPreferredLanguages.argtypes = ()
    cf.CFLocaleCopyPreferredLanguages.restype = c.c_void_p
    cf.CFArrayGetCount.argtypes = (c.c_void_p,)
    cf.CFArrayGetCount.restype = c.c_ssize_t
    cf.CFArrayGetValueAtIndex.argtypes = (c.c_void_p, c.c_ssize_t)
    cf.CFArrayGetValueAtIndex.restype = c.c_void_p
    cf.CFStringGetLength.argtypes = (c.c_void_p,)
    cf.CFStringGetLength.restype = c.c_ssize_t
    cf.CFStringGetCString.argtypes = (c.c_void_p, c.c_char_p, c.c_ssize_t, c.c_uint32)
    cf.CFStringGetCString.restype = c.c_bool
    cf.CFRelease.argtypes = (c.c_void_p,)
    cf.CFRelease.restype = None

    preferences = cf.CFLocaleCopyPreferredLanguages()
    if not preferences:
        return []
    languages = []
    try:
        # 规范语言标识只含 ASCII，留一字节给结尾 NUL。
        ascii_encoding = 0x0600  # kCFStringEncodingASCII
        for index in range(cf.CFArrayGetCount(preferences)):
            item = cf.CFArrayGetValueAtIndex(preferences, index)
            buffer = c.create_string_buffer(cf.CFStringGetLength(item) + 1)
            if cf.CFStringGetCString(item, buffer, len(buffer), ascii_encoding):
                languages.append(buffer.value.decode("ascii"))
    finally:
        # Copy 取得数组所有权，数组内的语言名仍由数组持有。
        cf.CFRelease(preferences)
    return languages


def _linux_languages() -> list[str]:
    for key in ("LC_ALL", "LC_MESSAGES", "LANG"):
        if locale := os.environ.get(key, "").strip():
            break
    else:
        return []
    # C、C.UTF-8、POSIX 或无有效消息区域时，LANGUAGE 不参与选择。
    if not re.fullmatch(
        r"[a-z]{2,3}(?:[-_][a-z0-9]+)*(?:\.[a-z0-9_-]+)?(?:@[a-z0-9_-]+)?",
        locale,
        re.ASCII | re.IGNORECASE,
    ):
        return []
    return [*os.environ.get("LANGUAGE", "").split(":"), locale]


def cli_language() -> str:
    """在创建参数解析器前确定一次本次命令的提示和自动命名语言。"""
    override = os.environ.get("LAU_CLI_LANG", "").strip().casefold()
    if override in ("zh", "en"):
        return override
    try:
        if sys.platform == "win32":
            languages = _windows_languages()
        elif sys.platform == "darwin":
            languages = _mac_languages()
        elif sys.platform == "linux":
            languages = _linux_languages()
        else:
            return "en"
    except OSError, AttributeError, ImportError:
        # 系统库不可用或缺少语言接口时仍能显示帮助、处理请求。
        return "en"
    for locale in languages:
        language = re.split(r"[-_.@]", locale.strip(), maxsplit=1)[0].casefold()
        if language in ("zh", "en"):
            return language
    return "en"
