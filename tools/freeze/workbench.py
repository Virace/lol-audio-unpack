"""便携版工作台入口。解码子进程须在启动本机服务前接管启动。"""

import os
import sys


def _verify_web() -> None:
    """构建时核对工作台专用依赖，离线加载完整的 Manifest 读取入口。"""
    from pathlib import Path

    import urllib3
    from riotmanifest import Manifest, ManifestError, _native

    library = Path(sys.executable).resolve().parent / "lib"
    for module in (_native, urllib3):
        if not Path(module.__file__).resolve().is_relative_to(library):
            raise RuntimeError(f"{module.__name__} 未从便携包加载")
    try:
        Manifest(b"RMAN")
    except ManifestError:
        return
    raise RuntimeError("便携包未拒绝截断的 RMAN 文件")


if __name__ == "__main__":
    from multiprocessing import freeze_support

    freeze_support()
    if sys.argv[1:] == ["--help"] and os.environ.get("_LAU_VERIFY_NATIVE") == "1":
        _verify_web()
    from lol_audio_unpack.web.__main__ import main

    raise SystemExit(main())
