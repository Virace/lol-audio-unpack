"""本机工作台的请求正文。仅检测清单时允许有界的二进制表单。"""

import json
import re
from email import policy
from email.errors import MessageError
from email.parser import BytesHeaderParser
from io import BytesIO

from ..messages import error
from ..updates import UPDATE_OPERATIONS
from .manifest_input import MAX_MANIFEST, invalid

_MAX_JSON = 16 * 1024 * 1024
_MAX_OVERHEAD = 16 * 1024
_MAX_FIELD = 4096
_MAX_BOUNDARY = 70
_FILES = {"file", "game_file", "lcu_file"}
_TEXT = {
    "bundle_url",
    "game_manifest_id",
    "lcu_manifest_id",
    "game_preselection",
    "lcu_preselection",
}


def _multipart(headers, route):
    return (
        route == "inspect-manifest"
        and headers.get_content_type() == "multipart/form-data"
    )


def allowed(headers, path, address):
    """只有同源工作台能向本机发送读写请求。单独限定文件表单入口。"""
    return (
        path.startswith("/api/")
        and headers.get_all("Host") == [address]
        and headers.get_all("Origin") == ["http://" + address]
        and headers.get_all("X-Workbench") == ["1"]
        and len(headers.get_all("Content-Type", [])) == 1
        and (
            headers.get_content_type() == "application/json"
            or _multipart(headers, path[5:])
        )
    )


def _unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs) or "file" in fields:
        raise invalid()
    return fields


def read_request(stream, headers, route):
    """先核对报文长度。清单只从二进制文件字段传入，JSON 仍用原上限。"""
    upload = _multipart(headers, route)
    manifest = route in {"inspect-manifest", "open-manifest"}
    lengths = headers.get_all("Content-Length", [])
    limit = 2 * MAX_MANIFEST + _MAX_OVERHEAD if upload else _MAX_JSON
    if route in UPDATE_OPERATIONS:
        limit = _MAX_FIELD
    if (
        "Transfer-Encoding" in headers
        or len(lengths) != 1
        or not re.fullmatch(r"[0-9]{1,10}", lengths[0])
        or not 0 < (size := int(lengths[0])) <= limit
    ):
        raise invalid() if manifest else error("request_size_invalid")
    if upload:
        if "Content-Encoding" in headers:
            raise invalid()
        return _form(stream, size, headers)
    raw = stream.read(size)

    def failure():
        return invalid() if manifest else error("invalid_workbench_request")

    try:
        data = json.loads(
            raw,
            object_pairs_hook=_unique_fields
            if manifest or route in UPDATE_OPERATIONS
            else None,
        )
    except (ValueError, RecursionError) as exc:
        raise failure() from exc
    if len(raw) != size or not isinstance(data, dict):
        raise failure()
    return data


class _Reader:
    """只保留待处理的块及可能跨块的分隔符，避免整份报文和原文件同时驻留。"""

    def __init__(self, stream, size):
        self.stream = stream
        self.remaining = size
        self.buffer = b""

    def fill(self):
        chunk = self.stream.read(min(self.remaining, 64 * 1024))
        if not chunk:
            raise invalid()
        self.remaining -= len(chunk)
        self.buffer += chunk

    def take(self, separator, limit, role="Riot CDN"):
        data = BytesIO()
        while True:
            marker = separator.search(self.buffer)
            # 保留可能被截断的 CRLF、双连字符、边界与结束标记。
            count = (
                marker.start()
                if marker
                else max(0, len(self.buffer) - (_MAX_BOUNDARY + 6))
            )
            if data.tell() + count > limit:
                raise invalid(role)
            data.write(self.buffer[:count])
            if marker:
                self.buffer = self.buffer[marker.end() :]
                return data.getvalue(), marker[0]
            self.buffer = self.buffer[count:]
            self.fill()

    def finish(self):
        if len(self.buffer) + self.remaining > 2:
            raise invalid()
        while self.remaining:
            self.fill()
        if self.buffer not in (b"", b"\r\n"):
            raise invalid()


def _field(raw):
    try:
        headers = BytesHeaderParser(policy=policy.default).parsebytes(raw)
        dispositions = headers.get_all("Content-Disposition", [])
    except (ValueError, RecursionError, MessageError) as exc:
        raise invalid() from exc
    if headers.defects or len(dispositions) != 1:
        raise invalid()
    disposition = dispositions[0]
    if (
        disposition.defects
        or disposition.content_disposition != "form-data"
        or "Content-Transfer-Encoding" in headers
        or "Content-Encoding" in headers
    ):
        raise invalid()
    name = disposition.params.get("name")
    # 文件名由浏览器提供。只用它区分文件和文本，不把它当作路径或清单身份。
    if name in _FILES and disposition.params.get("filename"):
        return name
    if name in _TEXT and "filename" not in disposition.params:
        return name
    raise invalid()


def _part(reader, separator, data):
    """同一角色只能出现一次。先检查字段，再读取可能很大的文件正文。"""
    raw, _ = reader.take(re.compile(rb"\r\n\r\n"), _MAX_FIELD)
    name = _field(raw)
    slot, key = (name, None) if name in {"file", "bundle_url"} else name.split("_", 1)
    role = "LCU" if slot == "lcu" else "GAME"
    if (
        slot in data
        or (key and "file" in data)
        or (slot == "file" and data.keys() & {"game", "lcu"})
    ):
        raise invalid(role)
    if name in _FILES:
        value, marker = reader.take(separator, MAX_MANIFEST, role)
        if not value:
            raise invalid(role)
        size = len(value)
    else:
        raw, marker = reader.take(separator, _MAX_FIELD)
        try:
            value = raw.decode("utf-8")
        except UnicodeError as exc:
            raise invalid() from exc
        size = 0
    data[slot] = {key: value} if key else value
    return size, marker.endswith(b"--")


def _form(stream, size, headers):
    boundary = headers.get_boundary()
    if (
        not boundary
        or len(boundary) > _MAX_BOUNDARY
        or not re.fullmatch(r"[A-Za-z0-9'()+_,./:=? -]+", boundary)
        or sum(name == "boundary" for name, _ in headers.get_params()) != 1
    ):
        raise invalid()
    start = b"--" + boundary.encode("ascii")
    separator = re.compile(rb"\r\n" + re.escape(start) + rb"(?:\r\n|--)")
    reader = _Reader(stream, size)
    if reader.take(re.compile(rb"\r\n"), len(start))[0] != start:
        raise invalid()
    data = {}
    file_bytes = 0
    while True:
        length, last = _part(reader, separator, data)
        file_bytes += length
        if last:
            break
    reader.finish()
    # 配对纠错可以沿用启动时的文件，用另一侧的 ID 替换，无需再次上传文件。
    preset = any("preselection" in data.get(role, {}) for role in ("game", "lcu"))
    if (not file_bytes and not preset) or size - file_bytes > _MAX_OVERHEAD:
        raise invalid()
    return data
