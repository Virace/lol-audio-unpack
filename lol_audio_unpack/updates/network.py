"""本体更新只访问公开 HTTPS 地址。逐跳筛选、固定已解析的地址，按原主机校验证书。"""

import errno
import ipaddress
import re
import socket
import ssl
from http.client import HTTPSConnection
from time import monotonic
from urllib.parse import urljoin, urlsplit

from .manifest import LIMIT, REPOSITORY, Missing

GITHUB = f"https://github.com/{REPOSITORY}/releases/"
CNB = "https://cnb.cool/Virace-OpenSource/lol-audio-unpack/-/releases/"
PRESETS = {"preset-ghproxy": "https://ghproxy.net/"}
# 只有清单和对应文件均在镜像匿名回读通过后才启用该入口。
CNB_READY = False
OFFLINE = {errno.ENETUNREACH, errno.ENETDOWN, errno.EHOSTUNREACH, 10050, 10051, 10065}


def _public(address):
    ip = ipaddress.ip_address(address)
    if ip.version == 6:
        if ip.ipv4_mapped:
            return _public(ip.ipv4_mapped)
        if ip.sixtofour or ip.teredo or ip not in ipaddress.ip_network("2000::/3"):
            return False
    return ip.is_global and not ip.is_multicast and not ip.is_reserved


def _target(url):
    if (
        not isinstance(url, str)
        or not url.isascii()
        or any(ord(ch) <= 32 or ord(ch) == 127 or ch in "\\#" for ch in url)
    ):
        raise ValueError("地址格式无效")
    target = urlsplit(url)
    host = target.hostname
    if (
        target.scheme != "https"
        or not host
        or target.port not in (443, None)
        or target.username is not None
        or "%" in target.netloc
    ):
        raise ValueError("需要公开 HTTPS 地址")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        if (
            len(host) > 253
            or "." not in host
            or host.endswith((".local", ".localhost", ".internal"))
            or host.rsplit(".", 1)[-1].isdigit()
            or any(
                not re.fullmatch("[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", p)
                for p in host.split(".")
            )
        ):
            raise ValueError("主机名无效") from None
    else:
        if not _public(ip):
            raise ValueError("需要公网地址")
    return target


def addresses(host):
    results = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    if not results or any(not _public(item[4][0]) for item in results):
        raise ValueError("仅允许访问公网地址")
    return list(dict.fromkeys(item[4][0] for item in results))


def custom_prefix(value, *, resolve=False):
    target = _target(value)
    if (
        len(value) > 512
        or "?" in value
        or not re.fullmatch(r"[/a-zA-Z0-9_.~-]*", target.path)
        or any(part in (".", "..") for part in target.path.split("/"))
    ):
        raise ValueError("代理前缀无效")
    if resolve:
        addresses(target.hostname)
    return value.rstrip("/") + "/"


def base(route):
    selected = route["selected"]
    if selected == "github":
        return GITHUB
    if selected == "cnb" and CNB_READY:
        return CNB
    if selected == "custom":
        return custom_prefix(route["prefix"]) + GITHUB
    if selected in PRESETS:
        return PRESETS[selected] + GITHUB
    raise ValueError("线路未启用")


def manifest_url(root, channel):
    if channel not in ("stable", "preview"):
        raise ValueError("更新渠道无效")
    if root == CNB:
        return CNB.removesuffix("releases/") + f"git/raw/lau-updates/{channel}.json"
    prefix = root.removesuffix(GITHUB)
    return (
        prefix
        + f"https://raw.githubusercontent.com/{REPOSITORY}/refs/heads/lau-updates/{channel}.json"
    )


def options(route, channel):
    names = ["github", *(["cnb"] if CNB_READY else []), *PRESETS, "custom"]
    return [
        {
            "id": name,
            "preview": None
            if name == "custom" and not route["prefix"]
            else manifest_url(base(dict(route, selected=name)), channel),
        }
        for name in names
    ]


def _connect(host, deadline):
    context = ssl.create_default_context()
    failure = None
    for ip in addresses(host):
        timeout = min(deadline - monotonic(), 4)
        if timeout <= 0:
            raise TimeoutError
        try:
            sock = socket.create_connection((ip, 443), timeout=timeout)
        except OSError as exc:
            failure = exc
            continue
        conn = HTTPSConnection(host, timeout=timeout, context=context)
        try:
            conn.sock = context.wrap_socket(sock, server_hostname=host)
            return conn
        except BaseException:
            sock.close()
            raise
    raise failure or TimeoutError()


def fetch(url, *, size=None):
    """读取小清单，成品只用 HEAD 核对可访问性与长度。绝不转发用户凭据。"""
    origin = _target(url).hostname
    allowed = {origin}
    if origin == "cnb.cool":
        allowed.add("asset.cnb.cool")
    if origin == "github.com":
        allowed.update(
            ("release-assets.githubusercontent.com", "objects.githubusercontent.com")
        )
    deadline = monotonic() + 12
    for _ in range(5):
        target = _target(url)
        if target.hostname not in allowed:
            raise ValueError("重定向改变了线路")
        conn = _connect(target.hostname, deadline)
        try:
            path = target.path + ("?" + target.query if target.query else "")
            conn.request(
                "GET" if size is None else "HEAD",
                path,
                headers={"User-Agent": "LAU-Update"},
            )
            with conn.getresponse() as response:
                if response.status in (301, 302, 303, 307, 308) and response.getheader(
                    "Location"
                ):
                    url = urljoin(url, response.getheader("Location"))
                    continue
                if response.status in (404, 410):
                    raise Missing("未找到附件")
                if response.status != 200:
                    raise OSError("更新请求失败")
                if size is not None:
                    if response.getheader("Content-Length") != str(size):
                        raise Missing("附件大小无法核对")
                    return
                if response.length is not None and response.length > LIMIT:
                    raise ValueError("清单过大")
                data = bytearray()
                while chunk := response.read1(min(16384, LIMIT + 1 - len(data))):
                    if monotonic() > deadline:
                        raise TimeoutError
                    data.extend(chunk)
                    if len(data) > LIMIT:
                        raise ValueError("清单过大")
                return bytes(data)
        finally:
            conn.close()
    raise OSError("重定向次数过多")
