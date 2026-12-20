"""Windows 系统目录选择。每次请求在自己的线程初始化和释放 COM。"""

import ctypes as c
from uuid import UUID

from ..messages import error, message

_ole = c.OleDLL("ole32")
_clsid = UUID("DC1C5A9C-E88A-4DDE-A5A1-60F82A20AEF7").bytes_le
_iid = UUID("D57C7288-D4AD-4768-BE02-9D969532D960").bytes_le
_cancelled = 0x800704C7

# Windows SDK ShObjIdl_core.h 中 IFileOpenDialog 和 IShellItem 的虚表序号。
_release = c.WINFUNCTYPE(c.c_ulong)(2, "Release")
_show = c.WINFUNCTYPE(c.HRESULT, c.c_void_p)(3, "Show")
_set_options = c.WINFUNCTYPE(c.HRESULT, c.c_uint)(9, "SetOptions")
_get_options = c.WINFUNCTYPE(c.HRESULT, c.POINTER(c.c_uint))(10, "GetOptions")
_set_title = c.WINFUNCTYPE(c.HRESULT, c.c_wchar_p)(17, "SetTitle")
_get_result = c.WINFUNCTYPE(c.HRESULT, c.POINTER(c.c_void_p))(20, "GetResult")
_get_name = c.WINFUNCTYPE(c.HRESULT, c.c_uint, c.POINTER(c.c_wchar_p))(
    5, "GetDisplayName"
)


def _selection(dialog: c.c_void_p) -> str:
    item = c.c_void_p()
    _get_result(dialog, c.byref(item))
    try:
        name = c.c_wchar_p()
        _get_name(item, 0x80058000, c.byref(name))  # SIGDN_FILESYSPATH
        try:
            if not name.value:
                raise error("picker_path_unavailable", OSError)
            return name.value
        finally:
            c.windll.ole32.CoTaskMemFree(name)
    finally:
        _release(item)


def _choose(dialog: c.c_void_p) -> str:
    options = c.c_uint()
    _get_options(dialog, c.byref(options))
    # 保留系统默认项，增加 PICKFOLDERS、FORCEFILESYSTEM、PATHMUSTEXIST 和 NOCHANGEDIR。
    _set_options(dialog, options.value | 0x20 | 0x40 | 0x800 | 0x8)
    _set_title(dialog, message("picker_folder_title"))
    try:
        _show(dialog, None)
    except OSError as exc:
        if (exc.winerror or 0) & 0xFFFFFFFF == _cancelled:
            return ""
        raise
    return _selection(dialog)


def choose() -> str:
    dialog = c.c_void_p()
    _ole.CoInitializeEx(None, 2)  # COINIT_APARTMENTTHREADED
    try:
        _ole.CoCreateInstance(_clsid, None, 1, _iid, c.byref(dialog))
        try:
            return _choose(dialog)
        finally:
            _release(dialog)
    finally:
        c.windll.ole32.CoUninitialize()
