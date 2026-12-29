"""只按词法和操作判定入口，不探测目录或加载偏好。两套新语法共用一次校验。"""

import re
from dataclasses import dataclass, field
from difflib import get_close_matches
from pathlib import Path

from .cli_checks import SUBJECTS, conflict, validate
from .cli_help import (
    ACTIONS,
    ALIASES,
    BATCH,
    CDN,
    COMMANDS,
    COMMON,
    OPTIONS,
    QUERY,
    SINGLE,
    SUBCOMMANDS,
)

_REPEAT = {"target", "skin", "select"}
_NUMBERS = {"map", "skin", "select", "port", "jobs"}
_FILES = {"game", "library", "output", "to", "against", "wav", "wem"}


@dataclass
class Invocation:
    command: str
    options: dict = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)
    help: bool = False
    legacy: bool = False
    pure: bool = False


def _option(token):
    name = token.partition("=")[0][2:] if token.startswith("--") else ""
    return ALIASES.get(name, name)


def _prefix(argv):
    """仅跳过可前置的公共项。遇到纯参数动作后，后继词不再识别为命令。"""
    index = 0
    while index < len(argv) and (key := _option(argv[index])) in COMMON:
        takes_value = OPTIONS[key][0] and "=" not in argv[index]
        index += 1
        if takes_value:
            if index >= len(argv) or argv[index].startswith("-"):
                break
            index += 1
    return index


def _entry(argv, text):
    index = _prefix(argv)
    if index == len(argv) or argv[index].startswith("-"):
        return Invocation("", pure=True), argv
    name = argv[index]
    if name not in COMMANDS:
        # 裸目录可继续用旧写法。拼写接近命令时用 ./DIR 消歧，不能因拼错就写入。
        guess = (
            get_close_matches(name, COMMANDS, n=1, cutoff=0.78)
            if Path(name).name == name
            else []
        )
        if not guess and not any(
            _option(arg)
            in (CDN | {"game", "library", "json", "output", "champion", "all"})
            for arg in argv
        ):
            return Invocation("", legacy=True), argv
        problem = text(
            f"未知命令 {name}。请用 lau --help 查看命令。",
            f"Unknown command {name}. See lau --help.",
        )
        if guess:
            problem += text(
                f" 可用 lau {guess[0]}，同名目录请写 ./{name}。",
                f" Try lau {guess[0]}, or ./{name} for a folder.",
            )
        return Invocation("", problems=[problem]), []
    rest = argv[index + 1 :]
    if name == "help":
        target = (
            "help" if len(rest) == 1 and rest[0] in ("-h", "--help") else " ".join(rest)
        )
        if not target or target in COMMANDS or target in SUBCOMMANDS:
            return Invocation(target, help=True), []
        return Invocation(
            "",
            problems=[
                text(f"没有此帮助页 {target}。", f"Unknown help topic {target}.")
            ],
        ), []
    if name in {"list", "config"}:
        if not rest or rest[0] in ("-h", "--help"):
            return Invocation(name, help=True), []
        name += " " + rest[0]
        rest = rest[1:]
        if name not in SUBCOMMANDS:
            return Invocation(
                "",
                problems=[text(f"未知子命令 {name}。", f"Unknown subcommand {name}.")],
            ), []
    return Invocation(name), [*argv[:index], *rest]


def _read_value(args, key, token, index, argv, text):
    metavar = OPTIONS[key][0]
    flag, equal, value = token.partition("=")
    if not metavar:
        if equal:
            args.problems.append(text(f"{flag} 不接受值。", f"{flag} takes no value."))
        return True, index
    if not equal:
        following = argv[index] if index < len(argv) else None
        if following is None or (
            following.startswith("-") and not re.fullmatch(r"-\d+", following)
        ):
            if metavar.startswith("["):
                return (True if key == "export" else ""), index
            args.problems.append(
                text(f"{flag} 需要 {metavar}。", f"{flag} expects {metavar}.")
            )
            return None, index
        value = following
        index += 1
    if not value.strip() and key not in {"events", "champions", "contains"}:
        args.problems.append(text(f"{flag} 不能为空。", f"{flag} cannot be empty."))
        return None, index
    if key in _NUMBERS:
        if not re.fullmatch("[0-9]{1,20}", value):
            args.problems.append(
                text(
                    f"{flag} 需要非负整数。", f"{flag} expects a non-negative integer."
                )
            )
            return None, index
        return int(value), index
    if key in _FILES or key in {"export", "collect", "compare"}:
        return Path(value), index
    return value, index


def _read_options(args, argv, text):
    positionals = []
    seen = {}
    index = 0
    while index < len(argv):
        token = argv[index]
        index += 1
        if token == "--":
            positionals.extend(argv[index:])
            break
        if not token.startswith("-"):
            positionals.append(token)
            continue
        if token in ("-h", "--help"):
            args.help = True
            continue
        key = _option(token)
        if key not in OPTIONS:
            args.problems.append(
                text(
                    f"未知选项 {token}。请使用完整长选项。",
                    f"Unknown option {token}. Use a full option name.",
                )
            )
            continue
        value, index = _read_value(args, key, token, index, argv, text)
        if value is None:
            continue
        flag = token.partition("=")[0]
        if key in _REPEAT:
            args.options.setdefault(key, []).append(value)
        elif key in seen:
            previous = seen[key]
            label = flag if previous == flag else f"{previous} / {flag}"
            args.problems.append(
                text(f"{label} 只能指定一次。", f"Specify {label} only once.")
            )
        else:
            args.options[key] = value
        seen[key] = flag
    return positionals


def _set(args, key, value, text):
    if key in args.options:
        args.problems.append(
            text(
                f"位置参数和 --{key} 只能选一种。",
                f"Use a positional value or --{key}, not both.",
            )
        )
    else:
        args.options[key] = value


def _pure_action(args, text):
    opts = args.options
    actions = ACTIONS.intersection(opts)
    queries = QUERY.intersection(opts)
    if len(actions) > 1:
        conflict(args, actions, text)
    if len(queries) > 1:
        conflict(args, queries, text)
    action = min(actions, default=None)
    query = min(queries, default=None)
    if action:
        value = opts.pop(action)
        args.command = action
        if action == "export" and value is not True:
            if "output" in opts:
                conflict(args, {"export", "output"}, text)
            else:
                opts["output"] = value
        elif action in {"collect", "compare"}:
            _set(args, "to" if action == "collect" else "against", value, text)
    elif SINGLE.intersection(opts):
        args.command = "single"
    elif query:
        args.command = (
            "search"
            if query == "search"
            else "list " + ("media" if query == "event" else query)
        )
    elif BATCH.intersection(opts):
        args.command = "list media"
    elif "select" in opts:
        args.problems.append(
            text(
                "--select 需要操作，请加 --pcm、--play、--wem、--wav 或 --export。",
                "Add --pcm, --play, --wem, --wav or --export to use --select.",
            )
        )
        return
    else:
        args.problems.append(
            text(
                "请指定操作，例如 --media、--export 或 --play --select ID。",
                "Specify an action such as --media, --export or --play --select ID.",
            )
        )
        return
    if (
        query
        and (action or args.command == "single")
        and (action == "web" or query not in {"media", "event"})
    ):
        conflict(args, {action or "select", query}, text)
    if query and query != "event":
        value = opts.pop(query)
        if query == "events":
            _set(args, "contains", value, text)
        elif query in {"search", "champions"}:
            opts["keyword"] = value


def _positionals(args, values, text):
    command = args.command
    if args.pure and values:
        args.problems.append(
            text(
                "纯参数写法请用 --champion 指定英雄，不接位置参数。",
                "Use --champion in option-only mode. Remove positional arguments.",
            )
        )
        return
    if command.startswith("config "):
        if values:
            args.options["key"] = values.pop(0)
        if command == "config set" and values:
            args.options["value"] = values.pop(0)
    elif command == "web" and values:
        _set(args, "game", Path(values.pop(0)), text)
    elif command == "list champions" and values:
        args.options["keyword"] = values.pop(0)
    elif command in SUBJECTS:
        if command == "search" and values:
            args.options["keyword"] = values.pop()
        if values:
            _set(args, "champion", values.pop(0), text)
    if values:
        args.problems.append(
            text(
                f"多余的位置参数 {' '.join(values)}。",
                f"Unexpected arguments {' '.join(values)}.",
            )
        )


def parse(argv, text) -> Invocation:
    if not argv:
        return Invocation("", help=True)
    args, remaining = _entry(argv, text)
    if args.legacy or args.help or args.problems:
        return args
    values = _read_options(args, remaining, text)
    if args.help:
        if args.pure and (ACTIONS | QUERY | SINGLE).intersection(args.options):
            _pure_action(args, text)
            if args.command == "single":
                args.command = "list media"
        return args
    if args.pure:
        reserved = {"contains", "to", "against"}.intersection(args.options)
        if reserved:
            names = " ".join(f"--{k}" for k in sorted(reserved))
            args.problems.append(
                text(
                    f"{names} 只适用于相应子命令。", f"Use {names} with its subcommand."
                )
            )
        _pure_action(args, text)
    _positionals(args, values, text)
    validate(args, text)
    return args
