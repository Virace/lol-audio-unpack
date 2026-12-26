"""便携版命令行入口。解码子进程须在解析用户参数前接管启动。"""

import os
import sys


def _verify_native() -> None:
    """两种便携包都带 lau。构建时用它核实扩展来源和真实事件检索，不读取用户配置。"""
    from pathlib import Path

    from cryptography.hazmat.bindings import _rust
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    from league_tools import _native as league
    from lol_audio_event_semantics import _native as semantics
    from pyvgmstream import _native as decoder

    from lol_audio_unpack.lookup.search import search

    library = Path(sys.executable).resolve().parent / "lib"
    for native in (league, semantics, decoder, _rust):
        if not Path(native.__file__).resolve().is_relative_to(library):
            raise RuntimeError(f"{native.__name__} 未从便携包加载")
    event = {"name": "Play_vo_Yasuo_YasuoR_cast3D", "category": "Yasuo_Base_VO"}
    if not search([event], "Yasuo", "R", {}):
        raise RuntimeError("便携包无法识别亚索 R 事件")
    Ed25519PublicKey.from_public_bytes(bytes(32))


if __name__ == "__main__":
    from multiprocessing import freeze_support

    freeze_support()
    if sys.argv[1:] == ["--help"] and os.environ.get("_LAU_VERIFY_NATIVE") == "1":
        _verify_native()
    from lol_audio_unpack.__main__ import main

    raise SystemExit(main())
