"""两个命令的参数语法与选项提示。"""

import argparse
import sys
from contextlib import contextmanager
from importlib.util import module_from_spec

# CPython 3.15 argparse 的 gettext 模板。替换模板时，用户提供的值尚未插入。
_ZH = {
    "usage: ": "用法：",
    "%(heading)s:": "%(heading)s：",
    "positional arguments": "位置参数",
    "options": "选项",
    "show this help message and exit": "显示帮助并退出",
    "%(prog)s: error: %(message)s\n": "%(prog)s 参数错误：%(message)s\n",
    "argument %(argument_name)s: %(message)s": "参数 %(argument_name)s：%(message)s",
    "the following arguments are required: %s": "缺少必填参数 %s",
    "unrecognized arguments: %s": "无法识别的参数 %s",
    "ambiguous option: %(option)s could match %(matches)s": (
        "选项 %(option)s 不明确，可能匹配 %(matches)s"
    ),
    "not allowed with argument %s": "不能与 %s 同时使用",
    "expected one argument": "需要一个值",
    "expected at most one argument": "最多提供一个值",
    "ignored explicit argument %r": "不接受指定的值 %r",
    "invalid %(type)s value: %(value)r": "%(value)r 不是有效的 %(type)s 值",
    "invalid choice: %(value)r (choose from %(choices)s)": (
        "选项值 %(value)r 无效，可选 %(choices)s"
    ),
    "invalid choice: %(value)r, maybe you meant %(closest)r? (choose from %(choices)s)": (
        "选项值 %(value)r 无效，你想用的是 %(closest)r 吗？可选 %(choices)s"
    ),
}


def translator(language: str):
    """同一个命令的参数说明、补充提示和启动信息共用已解析的语言。"""

    def text(zh: str, en: str) -> str:
        return zh if language == "zh" else en

    return text


def command_parser(language: str, *, prog: str | None, description: str, epilog: str):
    """让 argparse 内置文案随本次命令变化，不影响其他解析器或全局区域设置。"""
    # argparse 在模块内调用 gettext，不接受实例级翻译。沿用标准库加载器，
    # 仅在这份独立命名空间内指定翻译，源码和便携包都不要求存在 .py 文件。
    spec = argparse.__spec__
    local = module_from_spec(spec)
    spec.loader.exec_module(local)
    messages = _ZH if language == "zh" else {}
    local._ = lambda key: messages.get(key, key)
    return local.ArgumentParser(
        prog=prog,
        description=description,
        epilog=epilog,
        formatter_class=local.RawDescriptionHelpFormatter,
    )


def add_audio_locale(parser, text):
    """两个命令同名的 --locale 始终指游戏内音频包。"""
    parser.add_argument(
        "--locale",
        help=text(
            "游戏音频语言，例如 zh_CN。只有一个语言包时自动选择",
            "Game audio language, e.g. en_US. Selected automatically if only one pack is available",
        ),
    )


@contextmanager
def command_imports(parser, text):
    """只保护语法检查后的模块加载。请求开始后的异常仍由应用层报告。"""
    try:
        yield
    except ImportError, OSError:
        if getattr(sys, "frozen", False):
            hint = text(
                "无法加载运行所需的文件，请重新完整解压便携包。",
                "Required files could not be loaded. Extract the entire portable package again.",
            )
        else:
            hint = text(
                "无法加载程序依赖，请在项目根目录运行 uv sync --locked 并使用项目环境。",
                "Could not load the dependencies. Run uv sync --locked in the project root and use the project environment.",
            )
        parser.exit(1, hint + "\n")


_CHOICE_HINTS = {
    "champions": (
        "请用 --champions 查内部名。",
        "Use --champions to look up internal names.",
    ),
    "locale": ("请用 --locale 指定音频包。", "Use --locale to select an audio pack."),
    "category": (
        "请用 --category 限定声明。",
        "Use --category to narrow down the declarations.",
    ),
    "source": (
        "请用 --source 指定候选中的 source。",
        "Pass a candidate's source value to --source.",
    ),
    "skin": ("可用 --skin 限定皮肤。", "Use --skin to specify a skin."),
}
_UNAVAILABLE_OPTIONS = {
    "audio_locale_unavailable": "locale",
    "media_source_unavailable": "source",
    "category_unavailable": "category",
}


def cli_hints(row, text, *, unified=False):
    """在结果说明后补上可用参数。choice 仍只表示需要用户选择的字段。"""
    field = row.get("choice") or _UNAVAILABLE_OPTIONS.get(row.get("error_code"))
    if unified and field == "source":
        # 全部失败时首个问题也出现在 issues 中，分开给提示以免重复列出整组位置。
        row["hint"] = text(
            "请用一个 --select ID 和 --location 指定候选中的完整 source。",
            "Use one --select ID and pass a candidate's full source to --location.",
        )
    elif field in _CHOICE_HINTS:
        row["error"] += text("", " ") + text(*_CHOICE_HINTS[field])
    search = row.get("search", {})
    if search.get("status") in ("unknown", "no_match"):
        search["hint"] += text(
            "可用 --events 列出事件或按原名片段查找。",
            " Use --events to list events or search by part of a raw name.",
        )
