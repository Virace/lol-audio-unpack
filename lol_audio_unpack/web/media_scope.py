"""工作台的查询范围和来源凭据，供目录、试听、勾选交付共同使用。"""

from contextlib import ExitStack
from dataclasses import replace
from pathlib import Path

from ..app import Request, automatic
from ..app.library import encode, fingerprint
from ..app.run import prepare
from ..lookup.game_files import GamePath
from ..lookup.lobby import asset_paths
from ..lookup.query import discover
from ..lookup.resources import Client
from ..messages import current_language, error
from .manifest_sessions import manifest_root
from .positions import media_position


class _Inputs(Client):
    """复用客户端选包规则检查来源，不为核对文件身份而重新读取 WAD。"""

    def add(self, path):
        self.track(path)


def game_request(scope):
    root = manifest_root(scope)
    if scope.get("offline") or "library" in scope or not scope.get("locale"):
        raise error("game_scope_required")
    return Request(
        language=current_language(),
        client=root or Path(scope["client"]),
        locale=scope.get("locale"),
        champion=scope.get("champion"),
        map=scope.get("map"),
        skin_ids=scope.get("skin_ids", []),
        category=scope.get("category"),
        lobby=bool(scope.get("lobby")),
        media=True,
    )


def active_supplement(args):
    if isinstance(args.client, GamePath):
        proof = args.client.tree.supplement
        if proof and proof.applies(args):
            return proof
    return None


def input_stamp(client, args):
    files = {str(k): v for k, v in client.stamps.items()}
    if isinstance(args.client, GamePath):
        tree = args.client.tree
        session = tree.session
        if tree.supplement_stamp and active_supplement(args):
            session = session, tree.supplement_stamp
        return fingerprint(encode(scope_key(args, (session, files))))
    return fingerprint(encode(files))


def scope_stamp(args, evidence=None, *, hero=None):
    """按查询范围核对实际依赖的文件。凭据只供判断来源变化，不表示音频内容相同。"""
    with ExitStack() as stack:
        inputs = _Inputs(stack)
        result = {"champion": hero} if hero else {}
        discover(args, inputs, result)
        if args.champion:
            for path in asset_paths(args.client.resolve(), args.locale):
                inputs.track(path)
        if evidence is not None:
            evidence.update(client=inputs, result=result)
        return input_stamp(inputs, args)


def checked_request(scope, stamp, evidence=None):
    if not isinstance(stamp, str) or not stamp:
        raise error("source_changed")
    if "library" in scope:
        manifest_root(scope)
        return Request(
            language=current_language(),
            client=automatic.saved_version(scope["library"]),
            offline=True,
            champion=scope.get("champion"),
            map=scope.get("map"),
            media=True,
        )
    request = game_request(scope)
    if stamp != scope_stamp(prepare(request), evidence):
        raise error("source_changed")
    return request


def preview_request(item):
    number, source = media_position(item)
    return replace(
        checked_request(item["scope"], item["stamp"]),
        select_ids=[number],
        source=source,
    )


def scope_key(args, stamp):
    # 同一 WAD 内可能有多个声明范围，不能凭原件缓存跨范围选择位置。
    return (
        stamp,
        args.champion,
        args.map,
        tuple(args.skin_ids),
        args.category,
        args.lobby,
        args.locale,
        args.client if args.offline else None,
    )
