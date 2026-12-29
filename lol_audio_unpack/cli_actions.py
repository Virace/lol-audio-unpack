"""把终端选项绑定到一次来源会话。先检查请求，再打开所需的目录或清单。"""

import sys
from contextlib import ExitStack
from pathlib import Path

from .app import paths, preferences
from .app.request import Request, prepare
from .app.run import run_prepared
from .cli_help import CDN
from .formats import DEFAULT_SAMPLE_FORMAT
from .lookup.catalog import has_metadata
from .lookup.query import audio_locale, game_versions
from .lookup.resources import Client
from .messages import error, error_fields, message

_DISCOVERY = {"list locales", "list maps"}


def _path(value):
    return paths.command_path(value) if value else None


def _request(command, opts, language):
    exporting = command == "export"
    request = Request(
        client=Path(),
        unified=True,
        keep_ogg=True,
        language=language,
        naming_language=language,
        champion=opts.get("champion"),
        map=opts.get("map"),
        locale=opts.get("locale"),
        skin_ids=opts.get("skin", ()),
        ownership="ownership" in opts,
        target=opts.get("target"),
        all_champions="all" in opts or "all-champions" in opts,
        all_maps="all" in opts or "all-maps" in opts,
        category=opts.get("category"),
        champions=opts.get("keyword", "") if command == "list champions" else None,
        skins=command == "list skins",
        search=opts.get("keyword") if command == "search" else None,
        events=opts.get("contains", "") if command == "list events" else None,
        event=opts.get("event"),
        media=command == "list media" and "event" not in opts,
        select_ids=opts.get("select", ()),
        source=opts.get("location"),
        wem=_path(opts.get("wem")),
        wav=_path(opts.get("wav")),
        pcm="pcm" in opts,
        play="play" in opts,
        export=_path(opts.get("output", ".")) if exporting else None,
        format="wem" if opts.get("format") == "original" else opts.get("format"),
        sample_format=opts.get("sample-format", DEFAULT_SAMPLE_FORMAT),
        group_type="group-type" in opts,
        group_event="group-event" in opts,
        hardlink="hardlink" in opts,
        filename=opts.get("filename"),
        organized=exporting,
        descriptive=exporting,
        offline="library" in opts,
        collect=_path(opts.get("to")),
        compare=_path(opts.get("against")),
        audit=command == "audit",
        jobs=opts.get("jobs"),
        snapshot=opts.get("snapshot"),
        summary="summary" in opts,
        changes_only="changes-only" in opts,
    )
    return prepare(request)


def _export_defaults(args, opts, saved):
    if args.export:
        if args.offline and "output" not in opts:
            args.export = _path(saved["output"])
        if "format" not in opts:
            args.format = "wem" if saved["format"] == "original" else saved["format"]
        if args.hardlink and args.format == "wav":
            raise error("hardlink_originals_only")
        if "sample-format" in opts and args.format == "wem":
            raise error("sample_format_requires_decode")
    if "sample-format" not in opts and (
        args.wav or args.play or args.pcm or args.format in ("wav", "both")
    ):
        args.sample_format = saved["sample_format"]


def _local(opts, prefs, *, list_locales):
    raw = opts.get("game") or (prefs and prefs.values["game"])
    if raw is None:
        raise error("default_game_required")
    path = _path(raw)
    try:
        root = paths.client_root(path)
    except OSError, ValueError:
        raise error("game_path_invalid", path=str(path)) from None
    game = root / "Game"
    locales = paths.client_locales(game)
    locale = None
    if not list_locales:
        choice = opts.get("locale") or (prefs and prefs.locale_for(root))
        locale = audio_locale(choice, locales)
    with ExitStack() as stack:
        client = Client(stack)
        builds = game_versions(game, client)
        client.check()
    source = {
        "kind": "game",
        "path": root,
        "locale": locale,
        "locales": locales,
        "builds": builds,
    }
    if not has_metadata(root):
        source["limitations"] = [message("game_metadata_unavailable")]
    return root, source


def _list_maps(root, locale):
    from .app.target_checks import check_map
    from .app.tasks import map_numbers
    from .lookup.game_files import GamePath

    rows, issues = [], []
    for number in sorted(map_numbers(root)):
        try:
            check_map(root, number, locale)
        except (OSError, ValueError) as exc:
            issues.append({"map": number, **error_fields(exc)})
            continue
        row = {"number": number, "name": f"Map{number}" if number else "Common"}
        if isinstance(root, GamePath):
            from .web.manifest_sessions import map_wad_bytes

            if size := map_wad_bytes(
                root / "Game/DATA/FINAL/Maps/Shipping", number, locale
            ):
                row["wad_bytes"] = size
        rows.append(row)
    if not (rows or issues):
        raise error(
            "map_archives_missing", path=str(root / "Game/DATA/FINAL/Maps/Shipping")
        )
    return {
        "maps": rows,
        "status": ("partial" if rows else "failed") if issues else "ok",
        "issues": issues,
    }


def _bind(invocation, prefs, stack, progress, context):
    command, opts = invocation.command, invocation.options
    if "library" in opts:
        root = _path(opts["library"])
        context["source"] = {
            "kind": "library",
            "path": root,
            "limitations": [message("library_scope_only")],
        }
        if not root.is_dir():
            raise error("library_folder_required")
        return root, None
    if CDN.intersection(opts):
        from .cli_cdn import open_source

        kwargs = {
            k.replace("-", "_"): v for k, v in opts.items() if k in CDN or k == "locale"
        }
        source = stack.enter_context(
            open_source(
                **kwargs, list_locales=command == "list locales", on_progress=progress
            )
        )
        context["source"] = source.describe()
        return source.root, source
    root, context["source"] = _local(
        opts, prefs, list_locales=command == "list locales"
    )
    return root, None


def _preferences(invocation, args):
    opts = invocation.options
    keys = set()
    if "library" not in opts and not CDN.intersection(opts):
        if "game" not in opts:
            keys.add("game")
        if "locale" not in opts and invocation.command != "list locales":
            keys.update(("game", "locale", "previous_clients"))
    if args and args.export:
        if args.offline and "output" not in opts:
            keys.add("output")
        if "format" not in opts:
            keys.add("format")
    if (
        args
        and "sample-format" not in opts
        and (args.wav or args.pcm or args.play or args.format in ("wav", "both"))
    ):
        keys.add("sample_format")
    if keys:
        return preferences.read_keys(
            keys, sample_for_export="format" in keys and "sample-format" not in opts
        )
    return None


def execute(invocation, language, progress, interactive, context):
    """context 在失败时也能说明已确认的来源和阶段，未选定时不伪造默认来源。"""
    command, opts = invocation.command, invocation.options
    if command == "list versions":
        from .cli_cdn import versions

        context["stage"] = "source"
        return versions(on_progress=progress)
    args = None if command in _DISCOVERY else _request(command, opts, language)
    context["stage"] = "preferences"
    prefs = _preferences(invocation, args)
    if args and prefs:
        context["stage"] = "arguments"
        _export_defaults(args, opts, prefs.values)
    context["stage"] = "source"
    with ExitStack() as stack:
        root, cdn = _bind(invocation, prefs, stack, progress, context)
        source = context["source"]
        if interactive and source.get("limitations"):
            if progress:
                progress.finish()
            for notice in source["limitations"]:
                print(notice, file=sys.stderr, flush=True)
        if command == "list locales":
            return {"status": "ok", "locales": source["locales"]}
        if command == "list maps":
            return _list_maps(root, source["locale"])
        args.client, args.locale = root, source.get("locale")
        context["stage"] = "preflight"
        if cdn and not (args.skins or args.champions is not None):
            if interactive and progress:
                progress.finish()
            cdn.confirm(
                args,
                allow_large_download="allow-large-download" in opts,
                interactive=interactive,
            )
        if args.export and not args.offline and "output" not in opts:
            # 确认大流量时另一窗口可能已切库。成品和原件在交付前一起取值并固定。
            storage = stack.enter_context(paths.storage_session())
            args.export = Path(storage["output"])
        if getattr(sys, "frozen", False):
            from .updates.service import launch

            launch(
                language if interactive and not progress and not args.summary else None,
                cli=True,
            )
        context["stage"] = "execute"
        try:
            result = run_prepared(args, progress, cli=True)
        finally:
            if cdn:
                source.update(cdn.describe())
        if args.offline:
            source.update(
                locale=result.get("locale"), builds=result.get("versions", {})
            )
        request = result["request"]
        if request.get("format") == "wem":
            request["format"] = "original"
        if cdn:
            request.update(
                {k.replace("-", "_"): v for k, v in opts.items() if k in CDN}
            )
        return result
