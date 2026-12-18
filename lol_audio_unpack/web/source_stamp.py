"""工作台批量选择所依赖的客户端身份，与显示或提交的版本文字分开。"""

from contextlib import ExitStack
from pathlib import Path

from ..app.library import encode, fingerprint
from ..app.tasks import metadata_stamps
from ..lookup.resources import Client


def client_stamp(root: Path, locale: str, client: Client | None = None) -> str:
    """打开目录和执行任务复用各自已跟踪的文件，受理时只取同一组文件的属性。"""
    if client is None:
        with ExitStack() as stack:
            stamps = metadata_stamps(root, Client(stack))
    else:
        stamps = metadata_stamps(root, client)
    return fingerprint(encode([str(root.resolve()), locale, stamps]))
