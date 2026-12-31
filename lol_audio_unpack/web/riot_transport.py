"""只从 Riot 的公共游戏目录读取指定清单和 Bundle 区间。"""

import re
from contextlib import contextmanager
from contextvars import copy_context
from functools import partial
from io import BytesIO
from urllib.parse import urljoin

import urllib3
from riotmanifest import ManifestError
from riotmanifest.reader import validate_response

from . import cdn_http
from .cdn_ranges import RangeReaders
from .manifest_input import MAX_MANIFEST, invalid, unavailable

_CDN = "https://lol.secure.dyn.riotcdn.net/channels/public/"
_BUNDLES = _CDN + "bundles/"
_DIRECTORY = re.compile(
    r"(?i:https://(lol(?:\.secure)?\.dyn\.riotcdn\.net))(?::443)?/channels/public/bundles/?",
    re.ASCII,
)
_HTTP = cdn_http.HTTP


def _redirect(url, location, resource):
    # 只允许在两个已知镜像间切换同一文件。请求地址始终由本地常量组装。
    if not location or re.search(r"[\x00-\x20\\?#]", location):
        raise unavailable()
    try:
        target = urljoin(url, location)
    except ValueError as exc:
        raise unavailable() from exc
    for base in (_CDN, "https://lol.dyn.riotcdn.net/channels/public/"):
        if target == base + resource:
            return target
    raise unavailable()


def _body(response, limit, check, expected):
    data = BytesIO()
    while data.tell() <= limit:
        check()
        block = response.read(min(64 * 1024, limit + 1 - data.tell()))
        if not block:
            if expected is not None and data.tell() < expected:
                raise cdn_http.ShortRead
            return data.getvalue()
        data.write(block)
    raise unavailable()


def _fetch(base, resource, check, interval=None, *, on_transfer=None):
    headers = {"Accept-Encoding": "identity"}
    if interval is not None:
        offset, length = interval
        headers["Range"] = f"bytes={offset}-{offset + length - 1}"

    def consume(response, remaining):
        # 必须先确认状态、起止位置和编码，才能把长度不足视为可恢复短读。
        if interval is not None:
            try:
                validate_response(response.status, response.headers, offset, length)
            except ManifestError as exc:
                if (
                    exc.code == "short_read"
                    and exc.actual is not None
                    and exc.actual < length
                ):
                    raise cdn_http.ShortRead from exc
                raise
            return _body(response, length, remaining, length)
        if response.status in {404, 410}:
            raise invalid()
        size = response.length_remaining
        if (
            response.status != 200
            or response.headers.get("Content-Encoding", "identity").lower()
            != "identity"
            or size is not None
            and size > MAX_MANIFEST
        ):
            raise unavailable()
        return _body(response, MAX_MANIFEST, remaining, size)

    return cdn_http.fetch(
        _HTTP,
        base + resource,
        headers,
        check,
        consume,
        partial(_redirect, resource=resource),
        on_transfer=on_transfer,
    )


def download_manifest(manifest_id: str, *, on_transfer=None) -> bytes:
    """清单下载不受自定义 Bundle 目录影响。"""
    from .manifest_sessions import check_cancelled

    try:
        return _fetch(
            _CDN,
            f"releases/{manifest_id}.manifest",
            check_cancelled,
            on_transfer=on_transfer,
        )
    except (OSError, urllib3.exceptions.HTTPError, cdn_http.ShortRead) as exc:
        raise unavailable() from exc


def bundle_base(directory: str) -> str:
    """只允许使用 Riot 公共分片目录。清单下载仍走固定地址。"""
    if not isinstance(directory, str) or not (match := _DIRECTORY.fullmatch(directory)):
        raise invalid("Bundle URL")
    return f"https://{match[1].lower()}/channels/public/"


class BundleSource:
    """每份清单共享读取器和等待者，RiotManifest 负责区间合并与分片校验。"""

    def __init__(self, directory=None, *, role="GAME", cache):
        if directory is None:
            directory = _BUNDLES
        self.base = bundle_base(directory)
        self.role = role
        self.cache = cache
        self.archives = frozenset()
        self.patch = None
        self._readers = RangeReaders()

    @contextmanager
    def waiting(self, manifest, required, close):
        from .manifest_sessions import check_cancelled, failed_ranges, service_health

        context = copy_context()
        with self._readers.waiting(
            manifest,
            required,
            lambda: context.copy().run(check_cancelled),
            failed_ranges(),
            close,
            health=service_health(),
        ):
            yield

    def __call__(self, bundle_id: int, offset: int, length: int) -> bytes:
        resource = f"bundles/{bundle_id:016X}.bundle"
        return self._readers.read(
            bundle_id,
            offset,
            length,
            partial(
                _fetch,
                self.base,
                resource,
                interval=(offset, length),
                on_transfer=self.cache.on_transfer,
            ),
        )
