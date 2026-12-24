"""按需合并展示同一英雄的普通和经典款式，保留两侧完整的选择身份。"""

from contextlib import ExitStack

from ..app import Request
from ..app.layout import media_kind
from ..app.run import prepare
from ..lookup.catalog import Catalog
from ..lookup.exclusive import MediaIndex
from ..lookup.query import discover
from ..lookup.resources import Client
from ..messages import error
from . import cache
from .media_scope import game_request
from .sharing import shared_skins, skin_declarations


def _side(index, hero, skins, catalog):
    alias = hero["alias"]
    declarations = skin_declarations(index.client, alias, skins)
    positions = {}
    for number, (banks, _) in declarations.items():
        try:
            positions[number] = index.positions(path for _, path in banks)
        except ValueError, OSError, EOFError:
            # 单款缺资料时仍保留两种模式的入口，不能将未知当作共用。
            continue
    sharing = shared_skins(
        index.client, alias, skins, declarations=declarations, index=index
    )
    return (
        {
            "alias": alias,
            "skins": catalog.localized_skins(hero, skins),
            "sharing": sharing,
        },
        declarations,
        positions,
    )


def _compare(index, ordinary, classic, catalog):
    skins = catalog.skins(ordinary)
    variants = catalog.skins(classic)
    base, declared, media = _side(index, ordinary, skins, catalog)
    special, events, other = _side(index, classic, variants, catalog)
    complete = media.keys() == skins.keys()
    all_ordinary = set().union(*media.values())
    sharing = special["sharing"]
    links = []
    for n, skin in variants.items():
        prime = skin.linked_skin(skins)
        current, original = other.get(n), media.get(prime)
        same = events_same = independent = unique_positions = same_skin_positions = None
        if prime in declared and n in events:
            events_same = declared[prime][1] == events[n][1]
        if current is not None:
            try:
                if original is not None:
                    extra = index.difference(current, original)
                    same_skin_positions = len(current) - len(extra)
                    same = not extra and not index.difference(original, current)
                if complete:
                    unique = index.difference(current, all_ordinary)
                    unique_positions = len(unique)
                    independent = sorted(
                        {media_kind(index.clips[key].location) for key in unique}
                    )
            except ValueError, OSError, EOFError:
                complete = False
        if n not in sharing["shared"]:
            if independent is None:
                sharing["independent"].pop(n, None)
            else:
                sharing["independent"][n] = independent
        links.append(
            {
                "skin": n,
                "prime": prime,
                "same": same,
                "events_same": events_same,
                "independent": independent,
                "unique_positions": unique_positions,
                "same_skin_positions": same_skin_positions,
                "positions": len(current) if current is not None else None,
                "prime_positions": len(original) if original is not None else None,
            }
        )
    data = {"ordinary": base, "classic": special, "links": links}
    return data, complete and other.keys() == variants.keys()


def family(scope):
    return _load(scope, scope["champion"], scope["classic"])


def classic_sharing(scope):
    """经典专页也按普通版完整范围标注，已折叠的炫彩沿用主款标签。"""
    return _load(scope, None, scope["champion"])["classic"]["sharing"]


def _load(scope, champion, variant):
    """只读当前英雄，缓存键包含游戏版本、资料包、英雄 WAD 和语言包身份。"""
    if scope.get("offline") or not scope.get("locale") or not variant:
        raise error("family_scope_required")
    root = game_request(scope).client.resolve()
    with ExitStack() as stack:
        client = Client(stack)
        catalog = Catalog.for_source(client, root, scope["locale"])
        classic = catalog.find(variant)
        if not classic.get("prime_alias"):
            raise error("classic_champion_required")
        ordinary = catalog.find(
            champion if champion is not None else classic["prime_alias"]
        )
        if classic["prime_id"] != ordinary["id"]:
            raise error("family_unverified")
        args = prepare(
            Request(
                client=root,
                locale=scope["locale"],
                champion=ordinary["alias"],
                media=True,
            )
        )
        discover(args, client, {})
        key = (
            ordinary["alias"],
            classic["alias"],
            args.locale,
            tuple((str(path), stamp) for path, stamp in client.stamps.items()),
            catalog.name_stamps,
        )
        result = cache.families.get(key)
        if result is not None:
            client.check()
            return result
        result, complete = _compare(MediaIndex(client), ordinary, classic, catalog)
        client.check()
        if complete:
            cache.families.put(key, result)
        return result
