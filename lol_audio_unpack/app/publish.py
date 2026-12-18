"""在同一文件系统内发布成品或迁移原件，禁止覆盖并发创建的目标。"""

import errno
import os
import sys
from functools import cache
from pathlib import Path


@cache
def _rename():
    """只在 POSIX 首次交付时查找独占改名接口。"""
    import ctypes as c

    libc = c.CDLL(None, use_errno=True)
    if sys.platform == "linux" and hasattr(libc, "renameat2"):
        fn = libc.renameat2
        fn.argtypes = [c.c_int, c.c_char_p, c.c_int, c.c_char_p, c.c_uint]

        def rename(src, dst):
            return fn(-100, src, -100, dst, 1)  # AT_FDCWD，RENAME_NOREPLACE

    elif sys.platform == "darwin" and hasattr(libc, "renamex_np"):
        fn = libc.renamex_np
        fn.argtypes = [c.c_char_p, c.c_char_p, c.c_uint]

        def rename(src, dst):
            return fn(src, dst, 4)  # RENAME_EXCL

    else:
        return None
    return rename


def publish_exclusive(source: Path, target: Path) -> bool:
    """返回原文件名是否已移走。只创建链接时，由调用者核验后释放旧名。"""
    if os.name == "nt":
        source.rename(target)
        return True
    if rename := _rename():
        import ctypes

        if rename(os.fsencode(source), os.fsencode(target)) == 0:
            return True
        code = ctypes.get_errno()
        if code not in {errno.ENOSYS, errno.EINVAL, errno.ENOTSUP}:
            raise OSError(code, os.strerror(code), target)
    # 旧系统或卷不支持独占改名时，仍须原子地占用目标名称。
    os.link(source, target)
    return False
