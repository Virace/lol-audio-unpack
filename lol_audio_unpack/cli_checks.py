"""新语法的组合检查。只检查显式输入，依赖用户偏好或游戏内容的判断留给执行阶段。"""

import os
import re

from .cli_help import ALLOWED, BATCH, SINGLE
from .formats import SAMPLE_FORMATS

_FORMATS = {"original", "wem", "both", "wav"}
SUBJECTS = {
    "list skins",
    "list events",
    "list media",
    "search",
    "export",
    "collect",
    "compare",
    "audit",
}


def conflict(args, keys, text):
    label = " ".join(f"--{k}" for k in sorted(keys))
    args.problems.append(
        text(f"{label} 不能同时使用，请只选一种。", f"Choose just one of {label}.")
    )


def _check_source(args, text):
    opts = args.options
    origins = {"game", "library", "game-manifest", "cdn"}.intersection(opts)
    if len(origins) > 1:
        conflict(args, origins, text)
        if "cdn" in opts and "game-manifest" in opts:
            args.problems.append(
                text(
                    "在线选版可用 lau export Annie --cdn 16.24\n手动清单可用 lau export Annie --game-manifest ./game.manifest",
                    "Online patch example  lau export Annie --cdn 16.24\nManual manifest example  lau export Annie --game-manifest ./game.manifest",
                )
            )
    if "lcu-manifest" in opts and "game-manifest" not in opts:
        args.problems.append(
            text(
                "--lcu-manifest 需要 --game-manifest。",
                "--lcu-manifest requires --game-manifest.",
            )
        )
        if "cdn" in opts:
            conflict(args, {"cdn", "lcu-manifest"}, text)
    if "cdn" in opts and not re.fullmatch(
        r"(?:pbe|(?:0|[1-9]\d*)\.(?:0|[1-9]\d*))", opts["cdn"], re.ASCII
    ):
        args.problems.append(
            text(
                "--cdn 请指定主次版本号或 pbe，例如 16.24。",
                "Use a major.minor patch or pbe with --cdn, e.g. 16.24.",
            )
        )
    if not {"cdn", "game-manifest"}.intersection(opts):
        for name in {"bundle-url", "allow-large-download"}.intersection(opts):
            args.problems.append(
                text(
                    f"--{name} 需要 --cdn 或 --game-manifest。",
                    f"--{name} requires --cdn or --game-manifest.",
                )
            )
    elif "bundle-url" in opts and args.command != "web":
        from .web.riot_transport import bundle_base

        try:
            bundle_base(opts["bundle-url"])
        except ValueError:
            args.problems.append(
                text(
                    "--bundle-url 需要 Riot 官方 HTTPS 分片目录。",
                    "Use a Riot HTTPS bundle directory with --bundle-url.",
                )
            )
    if "library" in opts:
        forbidden = (BATCH | {"locale", "ownership"}).intersection(opts)
        if "category" in opts and opts["category"] != "Lobby":
            forbidden.add("category")
        if forbidden:
            conflict(args, forbidden | {"library"}, text)
    if "snapshot" in opts and not (
        args.command in {"collect", "compare"} or "library" in opts
    ):
        args.problems.append(
            text(
                "--snapshot 需要 collect、compare 或 --library。",
                "Use --snapshot with collect, compare or --library.",
            )
        )


def _check_target(args, text):
    from .app.request import parse_target
    from .messages import error_fields

    opts = args.options
    batch = BATCH.intersection(opts)
    individual = {
        "champion",
        "map",
        "skin",
        "select",
        "event",
        "location",
        "filename",
    }.intersection(opts)
    if batch and individual:
        conflict(args, batch | individual, text)
    if len(batch) > 1 and ("target" in batch or "all" in batch):
        conflict(args, batch, text)
    maps = bool({"map", "all-maps", "all"}.intersection(opts))
    for item in opts.get("target", ()):
        try:
            name, _ = parse_target(item)
            maps |= name == "map"
        except ValueError as exc:
            args.problems.append(f"--target {item}  " + error_fields(exc)["error"])
    if "map" in opts and (
        extras := {"champion", "skin", "ownership"}.intersection(opts)
    ):
        conflict(args, {"map"} | extras, text)
    if maps and batch and "ownership" in opts:
        conflict(args, batch | {"ownership"}, text)
    if "allow-large-download" in opts and not maps:
        args.problems.append(
            text(
                "--allow-large-download 只适用于 CDN 地图请求。",
                "Use --allow-large-download only with CDN map requests.",
            )
        )
    if opts.get("category") == "Lobby" and (
        maps or "event" in opts or args.command in {"search", "list events"}
    ):
        args.problems.append(
            text(
                "--category Lobby 只适用于英雄声音，不能限定地图、游戏事件或技能。",
                "--category Lobby requires champion audio without a map, game event or skill.",
            )
        )
    if not (batch or {"champion", "map", "library"}.intersection(opts)):
        if args.command in {"list skins", "search"}:
            args.problems.append(
                text(
                    "请用英雄名或 --champion 指定英雄。",
                    "Specify the champion by name or with --champion.",
                )
            )
        else:
            args.problems.append(
                text(
                    "请指定英雄、--map 编号或适用的 --all。",
                    "Select a champion, --map ID or, where supported, --all.",
                )
            )


def _check_delivery(args, text):
    opts = args.options
    if (
        "wem" in opts
        and "wav" in opts
        and os.path.normcase(os.path.abspath(opts["wem"]))
        == os.path.normcase(os.path.abspath(opts["wav"]))
    ):
        args.problems.append(
            text(
                "--wem 和 --wav 需要不同的输出路径。",
                "Use different paths for --wem and --wav.",
            )
        )
    ids = opts.get("select", [])
    if ids and args.command == "list media":
        args.problems.append(
            text(
                "--select 需要交付操作，例如 --pcm、--play 或 --export。",
                "Use --select with an action such as --pcm, --play or --export.",
            )
        )
    if opts.get("format") in {"original", "wem"} and "sample-format" in opts:
        args.problems.append(
            text(
                "--sample-format 需要 --format wav 或 both。",
                "Use --sample-format with --format wav or both.",
            )
        )
    if opts.get("format") == "wav" and "hardlink" in opts:
        args.problems.append(
            text(
                "--hardlink 只适用于 --format original 或 both。",
                "Use --hardlink with --format original or both.",
            )
        )
    if "location" in opts and len(ids) != 1:
        args.problems.append(
            text(
                "--location 需要一个 --select ID。",
                "--location requires exactly one --select ID.",
            )
        )
    if args.command == "single" and len(ids) != 1:
        args.problems.append(
            text(
                "试听、探测和另存需要一个 --select ID。",
                "Playback, probing and saving require one --select ID.",
            )
        )
    if "pcm" in opts and len(SINGLE.intersection(opts)) > 1:
        conflict(args, SINGLE.intersection(opts), text)
    if "filename" in opts and len(set(ids)) > 1:
        conflict(args, {"filename", "select"}, text)
    if "filename" in opts:
        from .app.layout import _filename
        from .messages import error_fields

        try:
            _filename(opts["filename"])
        except ValueError as exc:
            args.problems.append("--filename  " + error_fields(exc)["error"])
    if "changes-only" in opts and "summary" in opts:
        conflict(args, {"changes-only", "summary"}, text)
    if args.command == "list media" and ({"event", "library"}.intersection(opts)):
        bad = {"progress", "summary"}.intersection(opts)
        if bad:
            conflict(args, bad | {"event", "library"}.intersection(opts), text)
    if (
        "sample-format" in opts
        and args.command == "single"
        and not {"pcm", "wav", "play"}.intersection(opts)
    ):
        args.problems.append(
            text(
                "--sample-format 需要解码操作。",
                "--sample-format requires a decoding operation.",
            )
        )


def validate(args, text):
    opts = args.options
    name = args.command
    if name not in ALLOWED:
        return
    extra = opts.keys() - ALLOWED[name] - {"keyword", "key", "value"}
    if name == "list media":
        extra.discard("select")  # 下方给出具体的交付操作建议。
    if extra:
        flags = " ".join(f"--{key}" for key in sorted(extra))
        example = "lau " + ("list media" if name == "single" else name) + " --help"
        args.problems.append(
            text(
                f"此操作不支持 {flags}。可用 {example} 查看适用选项。",
                f"Unsupported options {flags}. See {example}.",
            )
        )
    _check_source(args, text)
    if name in SUBJECTS or name == "single":
        _check_target(args, text)
        _check_delivery(args, text)
    for key, values in (
        ("format", _FORMATS),
        ("sample-format", SAMPLE_FORMATS),
        ("channel", ("stable", "preview")),
    ):
        if key in opts and opts[key] not in values:
            choices = ", ".join(sorted(values))
            args.problems.append(
                text(f"--{key} 可用值为 {choices}。", f"--{key} accepts {choices}.")
            )
    if not 0 <= opts.get("port", 17632) <= 65535:
        args.problems.append(
            text("--port 范围为 0 至 65535。", "--port must be between 0 and 65535.")
        )
    if not 1 <= opts.get("jobs", 1) <= 8:
        args.problems.append(
            text("--jobs 范围为 1 至 8。", "--jobs must be between 1 and 8.")
        )
    if name == "search" and not opts.get("keyword", "").strip():
        args.problems.append(
            text(
                "请指定搜索词，例如 lau search Yasuo R。",
                "Provide a keyword, e.g. lau search Yasuo R.",
            )
        )
    if (
        required := {"collect": "to", "compare": "against"}.get(name)
    ) and required not in opts:
        args.problems.append(
            text(
                f"{name} 需要 --{required} 目录。",
                f"{name} requires --{required} DIR.",
            )
        )
