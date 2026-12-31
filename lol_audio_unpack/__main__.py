"""lau 的统一入口。语法、帮助与旧脚本分流先于加载业务依赖。"""

import sys
from time import perf_counter

from .cli_help import help_page
from .cli_language import cli_language
from .cli_output import Progress, emit, terminal
from .cli_parser import translator
from .cli_summary import failure_reason
from .cli_syntax import parse
from .messages import error_fields, using_language


def _config(command, options, context):
    from . import cli_config

    action = command.split()[1]
    kwargs = {k.replace("-", "_"): v for k, v in options.items() if k != "json"}
    cli_config.validate(action, **kwargs)
    context["stage"] = "preferences"
    return cli_config.execute(action, **kwargs)


def _execute(invocation, language, progress, interactive, context):
    command, opts = invocation.command, invocation.options
    if command.startswith("config "):
        return _config(command, opts, context)
    if command == "update":
        from . import cli_update

        context["stage"] = "update"
        return cli_update.execute(opts.get("channel"))
    from . import cli_actions

    return cli_actions.execute(invocation, language, progress, interactive, context)


def _run(invocation, language, text):
    opts = invocation.options
    request = {"command": invocation.command, **opts}
    context = {"stage": "arguments"}
    interactive = terminal() and "json" not in opts and "progress" not in opts
    progress = None
    if "progress" in opts or (
        interactive
        and "summary" not in opts
        and invocation.command
        in {"export", "collect", "compare", "audit", "list media"}
    ):
        progress = Progress("progress" in opts, text)
    started = perf_counter()
    try:
        result = _execute(invocation, language, progress, interactive, context)
    except KeyboardInterrupt:
        result = {"status": "cancelled"}
    except (ValueError, OSError, RuntimeError, EOFError, ImportError) as exc:
        result = {"status": "failed", **error_fields(exc)}
    finally:
        if progress:
            progress.finish()
    result.setdefault("request", request)
    result["request"]["command"] = invocation.command
    if "source" in context:
        result["source"] = context["source"]
    if result["status"] == "failed":
        failure_reason(result)
        result.setdefault("stage", context["stage"])
        if "hint" not in result:
            topic = (
                "list media" if invocation.command == "single" else invocation.command
            )
            result["hint"] = text(
                f"用 lau {topic} --help 查看可用写法。",
                f"See lau {topic} --help for valid options.",
            )
    if context["stage"] == "execute" or (
        "summary" in opts and context["stage"] != "arguments"
    ):
        result["total_ms"] = round((perf_counter() - started) * 1000, 3)
    code = emit(result, opts, text, interactive)
    return 2 if code == 1 and context["stage"] == "arguments" else code


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    language = cli_language()
    text = translator(language)
    with using_language(language):
        invocation = parse(argv, text)
        if invocation.legacy:
            from .cli_legacy import main as legacy

            return legacy(argv)
        if invocation.help:
            print(help_page(invocation.command, text))
            return 0
        if invocation.problems:
            result = {
                "status": "failed",
                "stage": "arguments",
                "request": {"command": invocation.command, **invocation.options},
                "error_code": "invalid_arguments",
                "error_params": {"problems": invocation.problems},
                "error": "\n".join(invocation.problems),
                "hint": text(
                    "用 lau --help 查看命令和示例。",
                    "See lau --help for commands and examples.",
                ),
            }
            emit(result, {"json"} if "--json" in argv else set(), text, False)
            return 2
        if invocation.command == "web":
            from .web.__main__ import start

            return start(
                **{k.replace("-", "_"): v for k, v in invocation.options.items()}
            )
        return _run(invocation, language, text)


if __name__ == "__main__":
    sys.exit(main())
