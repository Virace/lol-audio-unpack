"""本地双清单试验。只复用已独立核过的补查范围，保留实际目录、内容与来源核验。"""

import json
import logging
import os
import sys
from contextlib import ExitStack
from copy import copy
from dataclasses import replace
from functools import partial
from hashlib import sha256
from pathlib import Path
from secrets import token_hex
from weakref import ref

from riotmanifest import ManifestError

from ..lookup.exclusive import MediaIndex
from ..lookup.ownership import skin_entries
from ..lookup.resources import Client, find_media
from ..messages import error
from .manifest_sessions import check_cancelled

# 固定的是本次完整枚举和独立复核共同确认的文件。运行时不接受外部传入的校验值。
_PIN = "17690131e99247affd62d9b6a003c0f462518cd6bbfcc563b7ee398df949d85f"
_SIZE = 8401
_log = logging.getLogger(__name__)


def _read(path):
    if not path.is_file():
        raise ValueError
    with path.open("rb") as stream:
        return stream.read(_SIZE + 1)


def load_local():
    """仅源码服务启动时显式指定。文件不随包提供，重启后重新核实。"""
    name = os.environ.get("LAU_LOCAL_SUPPLEMENT")
    if not name or getattr(sys, "frozen", False):
        return None
    try:
        raw = _read(Path(name))
        if len(raw) == _SIZE and sha256(raw).hexdigest() == _PIN:
            data = json.loads(raw)
            if data["format"] == "supplement-v1":
                return Supplement(data)
    except OSError, ValueError, KeyError, TypeError:
        pass
    _log.warning("本地补查文件不可用或与独立复核不符，保留全查")
    return None


def _file(file, role):
    return {
        "role": role,
        "path": file.name,
        "fileId": f"{file.id:016X}",
        "bytes": str(file.size),
        "hashType": file.hash_type,
    }


def _require(valid):
    if not valid:
        raise ValueError


def _recheck(tree_ref, stamp, number, source, span):
    """交付时发现来源内容有变，独立全查同一选择。位置缓存不能持有已关闭的清单。"""
    from ..app import Request
    from ..lookup.query import query, select

    check_cancelled()
    tree = tree_ref()
    if tree is None or tree.supplement_stamp != stamp:
        raise error("source_changed")
    scope = tree.supplement.scope
    # 共享正在使用的只读清单和读取预算，不影响其他请求的补查方式。
    plain = copy(tree)
    plain.supplement = None
    options = Request(
        client=plain.root,
        champion=scope["alias"],
        locale=scope["locale"],
        skin_ids=[scope["skin"]],
        media=True,
    )
    try:
        with ExitStack() as stack:
            client = Client(stack)
            result = {}
            locations, rows = query(options, client, result)
            _require(not result.get("unresolved"))
            _require(all(row.get("status") != "failed" for row, _ in rows))
            clip = select(locations, number, source)
            _require(clip.span and clip.span.expected in (None, span.expected))
            _require(replace(clip.span, expected=span.expected) == span)
            data = clip.read()
            _require(sha256(data).hexdigest() == span.expected)
            client.check()
            check_cancelled()
            _require(tree.supplement_stamp == stamp)
            return data
    except (OSError, EOFError, ValueError, ManifestError) as exc:
        check_cancelled()
        if tree.supplement_stamp == stamp:
            tree.supplement_stamp = token_hex(16)
        raise error("source_changed") from exc


class Supplement:
    def __init__(self, data):
        self.scope = data["scope"]
        self.coverage = data["coverage"]
        self.containers = data["containers"]
        self.rows = {r["id"]: r["candidates"] for r in data["media"]}
        self.ids = frozenset(self.rows)
        _require(self.ids and len(self.ids) == len(data["media"]))

    def matches(self, source, opened):
        """上传和自选地址没有官方复用键。同号清单还须核实原始字节与实际名单。"""
        scope = self.scope
        locale = scope["locale"]
        if (
            source.key != (scope["game"]["id"], scope["lcu"]["id"])
            or not source.choice.lcu
            or scope["kind"] != "ordinary"
            or opened["locale"] != locale
            or opened["metadata_locale"] != locale
        ):
            return False
        for role, part in (("game", source.choice.game), ("lcu", source.choice.lcu)):
            if scope[role] != {"id": part.manifest_id, "sha256": part.digest}:
                return False
        heroes = [
            row
            for row in opened["entries"]
            if row["group"] == "champion"
            and (
                row["id"].casefold() == scope["alias"].casefold()
                or row.get("number") == scope["championId"]
            )
        ]
        return (
            len(heroes) == 1
            and heroes[0]["id"] == scope["alias"]
            and heroes[0].get("number") == scope["championId"]
            and "prime_alias" not in heroes[0]
        )

    def _files(self, pool):
        client = pool.client
        tree = pool.options.client.tree
        files = {}
        actual = {}
        for path in client.files:
            _require(path.tree is tree)
            files[path.name] = tree.files[path.path]
            actual[path.name] = _file(files[path.name], "game")
        prefix = f"Plugins/rcp-be-lol-game-data/{self.scope['locale']}-assets"
        for path, file in tree.files.items():
            if path.startswith(prefix):
                actual[path.rsplit("/", 1)[-1]] = _file(file, "lcu")
        _require(actual == self.scope["files"])
        skins = [n for n, _ in skin_entries(client.files.values(), self.scope["alias"])]
        _require(skins == self.coverage["skins"] and self.scope["skin"] in skins)
        if pool.references is not None:
            # 批量归属查询已持有全量声明，逐项核对后再缩小音频容器范围。
            bindings = []
            for claims in pool.references.values():
                path = claims[0][3]
                wad = Path(client.unique(path).origin["wad"]).name
                bindings.append(
                    [wad + "/" + path, sorted({c[1] % 1000 for c in claims})]
                )
            raw = json.dumps(
                sorted(bindings), ensure_ascii=False, separators=(",", ":")
            )
            _require(
                sha256(raw.encode()).hexdigest() == self.coverage["declarationsSha256"]
            )
        return files

    def _paths(self, pool):
        paths = []
        for name, desc in self.containers.items():
            path = desc["path"]
            entry = pool.client.unique(path)
            record = entry.record
            _require(
                path not in pool.scanned
                and name == desc["wad"] + "/" + path
                and Path(entry.origin["wad"]).name == desc["wad"]
                and record.type == 0
                and not record.duplicate
                and record.compressed_size == record.size
                and str(record.size) == desc["bytes"]
                and str(record.offset) == desc["wadOffset"]
                and f"{record.path_hash:016X}" == desc["pathHash"]
                and f"{record.sha256:016X}" == desc["entryHash"]
            )
            paths.append(path)
        return sorted(paths)

    def _position(self, clip, expected, files):
        loc = clip.location
        desc = self.containers[loc["source"]]
        span = clip.span
        _require(
            span
            and not loc.get("recovery_issue")
            and str(clip.offset) == expected["offset"]
            and span.length == loc["bytes"] == expected["bytes"]
            and span.start
            == int(desc["wadOffset"]) + int(desc["dataOffset"]) + clip.offset
        )
        plan = files[desc["wad"]].plan([(span.start, span.length)])
        parts = [
            [f"{p.chunk.id:016X}", p.chunk.size, p.offset, p.length] for p in plan.parts
        ]
        _require(parts == expected["parts"])

    def _verify(self, pool):
        files = self._files(pool)
        paths = self._paths(pool)
        found = {}
        report = {"sources": []}
        find_media(pool.client, paths, found, None, report)
        _require(not report.get("unresolved"))
        # 验完前不合入原查询，回退不能借用失败分支的目录或摘要。
        media = MediaIndex(pool.client)
        checks = {}
        for number, rows in self.rows.items():
            clips = sorted(found[number], key=lambda c: c.location["source"])
            _require(len({r["sha256"] for r in rows}) == 1)
            for clip, expected in zip(clips, rows, strict=True):
                _require(clip.location["source"] == expected["source"])
                self._position(clip, expected, files)
                key = media.position(number, clip)
                _require(key not in checks)
                checks[key] = expected["sha256"]
        media.prefetch(checks)
        tree = pool.options.client.tree
        for key, digest in checks.items():
            check_cancelled()
            _require(media.digest(key).hex() == digest)
            clip = media.clips[key]
            recheck = partial(
                _recheck,
                ref(tree),
                tree.supplement_stamp,
                key[2],
                clip.location["source"],
            )
            clip.span = replace(clip.span, expected=digest, recheck=recheck)
        return found, report["sources"], media

    def applies(self, options):
        return (
            options.champion == self.scope["alias"]
            and options.locale == self.scope["locale"]
            and list(options.skin_ids) == [self.scope["skin"]]
            and not (
                options.all_skins or options.event or options.category or options.lobby
            )
        )

    def resolve(self, pool, missing):
        if (
            not self.applies(pool.options)
            or pool.result.get("unresolved")
            or missing != self.ids
        ):
            return None
        check_cancelled()
        try:
            verified = self._verify(pool)
        except OSError, EOFError, ValueError, KeyError, ManifestError:
            check_cancelled()
            pool.options.client.tree.supplement_retry = True
            _log.warning("补查候选与当前来源不符，重新全查")
            return None
        check_cancelled()
        pool.options.client.tree.supplement_retry = False
        return verified
