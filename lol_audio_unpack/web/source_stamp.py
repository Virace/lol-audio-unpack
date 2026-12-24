"""工作台批量选择所依赖的客户端身份，与显示或提交的版本文字分开。"""

import sqlite3
from contextlib import ExitStack
from pathlib import Path

from ..app import automatic
from ..app.library import encode, fingerprint
from ..app.tasks import metadata_stamps
from ..lookup.game_files import GamePath
from ..lookup.resources import Client
from ..messages import error


def manifest_stamp(identity: str, locale: str) -> str:
    """清单快照在离线重跑时可从归档头重算，不依赖会话凭据。"""
    return fingerprint(encode([identity, locale]))


def verify_archives(scopes):
    """每个清单归档只核对一次。原快照丢失或被替换时，不能用当前来源补齐。"""
    checks = {
        (s["library"], s["locale"], s["manifest_stamp"])
        for s in scopes
        if "manifest_stamp" in s
    }
    for version, locale, stamp in checks:
        try:
            with automatic.open_index(automatic.saved_version(version)) as (info, _):
                actual = manifest_stamp(info["manifest"], info["locale"])
        except (KeyError, OSError, ValueError, sqlite3.Error) as exc:
            raise error("expired") from exc
        if info["locale"] != locale or actual != stamp:
            raise error("expired")


def client_stamp(
    root: Path | GamePath, locale: str, client: Client | None = None
) -> str:
    """打开目录和执行任务复用各自已跟踪的文件，受理时只取同一组文件的属性。"""
    if isinstance(root, GamePath):
        return manifest_stamp(root.tree.identity, locale)
    if client is None:
        with ExitStack() as stack:
            stamps = metadata_stamps(root, Client(stack))
    else:
        stamps = metadata_stamps(root, client)
    return fingerprint(encode([str(root.resolve()), locale, stamps]))
