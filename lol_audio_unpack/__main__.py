"""V4 命令行入口。"""

import json
import sys
from pathlib import Path

from .cli_language import cli_language
from .cli_parser import (
    add_audio_locale,
    cli_hints,
    command_imports,
    command_parser,
    translator,
)
from .formats import DEFAULT_SAMPLE_FORMAT, EXPORT_FORMATS, SAMPLE_FORMATS


def argument_parser(language=None):
    language = language or cli_language()
    text = translator(language)
    parser = command_parser(
        language,
        prog=None if __name__ == "__main__" else "lau",
        description=text(
            "在本地客户端或媒体库中查找、试听和导出英雄及地图音频。",
            "Find, play and export champion and map audio from a local client or library.",
        ),
        epilog=text(
            "示例\n"
            "  %(prog)s CLIENT Yasuo --locale zh_CN --search 大招\n"
            "  %(prog)s CLIENT Yasuo --locale zh_CN --media --export Clips\n\n"
            "提示和新导出的自动命名默认跟随系统语言。\n"
            "设置环境变量 LAU_CLI_LANG=zh 或 en 可固定语言，auto 恢复自动选择。\n"
            "--locale 只选择游戏音频包。",
            "Examples\n"
            "  %(prog)s CLIENT Yasuo --locale en_US --search ultimate\n"
            "  %(prog)s CLIENT Yasuo --locale en_US --media --export Clips\n\n"
            "Messages and generated export names follow the system language.\n"
            "Set LAU_CLI_LANG to zh or en to override it, or auto to follow the system.\n"
            "--locale selects the game audio pack independently.",
        ),
    )
    _add_sources(parser, text)
    _add_queries(parser, text)
    _add_delivery(parser, text)
    _add_tasks(parser, text)
    return parser


def _add_sources(parser, text):
    parser.add_argument(
        "client",
        type=Path,
        metavar="CLIENT",
        help=text(
            "英雄联盟客户端根目录或 Game 子目录，离线时传入媒体库目录",
            "League of Legends root or Game folder, or a library folder with --offline",
        ),
    )
    parser.add_argument(
        "champion",
        nargs="?",
        metavar="CHAMPION",
        help=text("英雄内部名，例如 Yasuo", "Internal champion name, e.g. Yasuo"),
    )
    parser.add_argument(
        "--map", type=int, help=text("地图编号，0 表示 Common", "Map ID, 0 for Common")
    )
    parser.add_argument(
        "--skin",
        type=int,
        action="append",
        dest="skin_ids",
        metavar="SKIN",
        help=text(
            "皮肤序号，默认 0，浏览媒体时可重复",
            "Skin number (default 0). Repeat to browse several skins",
        ),
    )
    parser.add_argument(
        "--all-skins",
        action="store_true",
        help=text(
            "处理该英雄全部皮肤，包括各阶段和炫彩",
            "Include all skins, stages and chromas for this champion",
        ),
    )
    parser.add_argument(
        "--ownership",
        action="store_true",
        help=text(
            "核对英雄全部声明并列出所查容器归属",
            "Check all skin declarations and list container owners",
        ),
    )
    parser.add_argument(
        "--target",
        action="append",
        help=text(
            "批量目标，可重复，例如 Kayle:67、Yasuo:* 或 map:11",
            "Batch target, e.g. Kayle:67, Yasuo:* or map:11. Repeat for more targets",
        ),
    )
    parser.add_argument(
        "--all-champions",
        action="store_true",
        help=text(
            "处理 --champions 列出的全部英雄及其皮肤，包括已核实的经典模式英雄",
            "All champions listed by --champions and their skins, including verified Classic champions",
        ),
    )
    add_audio_locale(parser, text)
    parser.add_argument(
        "--all-maps",
        action="store_true",
        help=text(
            "处理本地 Common 和所有编号地图，可同时指定 --all-champions",
            "Include Common and all numbered maps. Can be combined with --all-champions",
        ),
    )
    parser.add_argument(
        "--category",
        help=text(
            "限定 BIN 中的原始分类名", "Limit results to a raw BIN category name"
        ),
    )


def _add_queries(parser, text):
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--champions",
        nargs="?",
        const="",
        metavar="KEYWORD",
        help=text("查本地英雄名单", "Search the local champion roster"),
    )
    mode.add_argument(
        "--skins",
        action="store_true",
        help=text(
            "列出英雄皮肤、各阶段和炫彩", "List champion skins, stages and chromas"
        ),
    )
    mode.add_argument(
        "--search",
        metavar="SKILL",
        help=text(
            "按技能键、常用称呼或本地技能名查找事件",
            "Find events by ability key, common term or local ability name",
        ),
    )
    mode.add_argument(
        "--events",
        nargs="?",
        const="",
        metavar="KEYWORD",
        help=text(
            "列出原始事件名，可按子串筛选",
            "List raw event names, optionally filtered by substring",
        ),
    )
    mode.add_argument(
        "--event", help=text("精确原始事件名", "Match an exact raw event name")
    )
    mode.add_argument(
        "--media",
        action="store_true",
        help=text("直接浏览声明中的媒体", "Browse the declared media directly"),
    )
    parser.add_argument(
        "--select",
        dest="select_ids",
        metavar="SELECT",
        type=int,
        action="append",
        default=[],
        help=text("媒体 ID，批量时可重复", "Media ID. Repeat for a batch"),
    )
    parser.add_argument(
        "--source",
        help=text(
            "同号时选择 locations 中的 source",
            "Select a source from locations when a media ID has multiple matches",
        ),
    )
    parser.add_argument(
        "--lobby",
        action="store_true",
        help=text(
            "附加英雄选用、禁用语音和选人音效，可用 --category Lobby 单独查询",
            "Include pick and ban lines and champion select effects. Add --category Lobby for these alone",
        ),
    )


def _add_delivery(parser, text):
    parser.add_argument(
        "--wem",
        type=Path,
        help=text(
            "保存原始 WEM，大厅原件使用 .ogg 路径",
            "Save the original WEM. Use an .ogg path for lobby audio",
        ),
    )
    parser.add_argument(
        "--pcm",
        action="store_true",
        help=text(
            "解码首块 PCM，不播放", "Decode the first PCM block without playing it"
        ),
    )
    parser.add_argument(
        "--play",
        action="store_true",
        help=text(
            "通过默认设备同步试听所选一条，Linux 需要 aplay",
            "Play one selection on the default device and wait until it finishes. Linux requires aplay",
        ),
    )
    parser.add_argument(
        "--wav", type=Path, help=text("导出完整 WAV", "Export a complete WAV file")
    )
    parser.add_argument(
        "--sample-format",
        "--wav-format",
        choices=SAMPLE_FORMATS,
        default=DEFAULT_SAMPLE_FORMAT,
        help=text(
            "WAV 采样格式，默认 %(default)s", "WAV sample format (default %(default)s)"
        ),
    )
    parser.add_argument(
        "--group-type",
        action="store_true",
        help=text("独立导出时按音频类型分目录", "Group exported files by audio type"),
    )
    parser.add_argument(
        "--group-event",
        action="store_true",
        help=text("独立导出时按事件分目录", "Group exported files by event"),
    )
    parser.add_argument(
        "--hardlink",
        action="store_true",
        help=text(
            "同卷原件使用硬链接，原地改写也会影响库内原件",
            "Hard-link originals on the same volume. Editing them in place also changes the library copy",
        ),
    )
    parser.add_argument(
        "--filename",
        help=text(
            "单条独立导出的文件名，自动补齐格式后缀",
            "Name a single export. The extension is added automatically",
        ),
    )
    parser.add_argument(
        "--export",
        nargs="?",
        type=Path,
        const=True,
        help=text(
            "导出音频，省略目录时使用默认输出根目录下的 exports",
            "Export audio. Omit the directory to use exports under the default storage folder",
        ),
    )
    parser.add_argument(
        "--format",
        choices=EXPORT_FORMATS,
        help=text(
            "批量导出原件、WAV 或两者，默认原件",
            "Export originals, WAV or both (default originals)",
        ),
    )


def _add_tasks(parser, text):
    task = parser.add_mutually_exclusive_group()
    task.add_argument(
        "--collect",
        type=Path,
        help=text(
            "将原始音频和事件清单保存到本地媒体库",
            "Save original audio and event lists to a local library",
        ),
    )
    task.add_argument(
        "--audit",
        action="store_true",
        help=text(
            "只检查声明、事件关系和媒体目录，不写出音频",
            "Check declarations, event links and media without writing audio",
        ),
    )
    task.add_argument(
        "--compare",
        type=Path,
        help=text(
            "与本地媒体库中相同范围的原始音频和事件核对",
            "Compare original audio and events with the same selection in a library",
        ),
    )
    task.add_argument(
        "--offline",
        action="store_true",
        help=text(
            "只读取本地媒体库，无需游戏客户端",
            "Read only the local library, without a game client",
        ),
    )
    parser.add_argument(
        "--jobs",
        type=int,
        help=text(
            "入库和核对时的摘要计算线程数，默认 1",
            "Hashing threads for --collect or --compare (default 1)",
        ),
    )
    parser.add_argument(
        "--snapshot",
        help=text(
            "在本地媒体库中新增或读取指定名称的快照",
            "Create or read a named library snapshot",
        ),
    )
    parser.add_argument(
        "--summary",
        action="store_true",
        help=text(
            "仅输出批处理统计、状态和错误", "Show only batch counts, status and errors"
        ),
    )
    parser.add_argument(
        "--progress",
        action="store_true",
        help=text(
            "在标准错误逐行输出 JSON 进度",
            "Write one JSON progress object per line to standard error",
        ),
    )
    parser.add_argument(
        "--changes-only",
        action="store_true",
        help=text(
            "核对时只列变化与未核实项",
            "List only changed and unverified items when comparing",
        ),
    )


def print_progress(event):
    print(json.dumps(event, ensure_ascii=False), file=sys.stderr, flush=True)


def main():
    language = cli_language()
    text = translator(language)
    parser = argument_parser(language)
    values = vars(parser.parse_args())
    # 帮助与参数语法错误无需加载格式库。
    with command_imports(parser, text):
        from .app.run import Request, execute_request
        from .messages import error_fields, message

    progress = values.pop("progress")
    if values.get("export") is True:
        from .app.paths import layout

        try:
            values["export"] = Path(layout()["output"])
        except (OSError, ValueError) as exc:
            parser.error(error_fields(exc, language)["error"])
        values["organized"] = values["descriptive"] = True
    request = Request(**values, language=language, naming_language=language)
    if progress and not (request.batch or request.media):
        parser.error(message("summary_scope_invalid", language=language))
    if getattr(sys, "frozen", False):
        from .updates.service import launch

        launch(None if progress else language, cli=True)
    try:
        result = execute_request(
            request, print_progress if progress else None, cli=True
        )
    except ValueError as exc:
        parser.error(error_fields(exc, language)["error"])
    # 名单查询保留旧版 JSON 的空数组，其他查询使用单个 ID 或 null。
    if request.champions is not None or request.skins:
        result["request"]["select"] = []
    cli_hints(result, text)
    for row in result.get("targets", ()):
        cli_hints(row, text)
    print(json.dumps(result, ensure_ascii=False, default=str))
    return {"ok": 0, "partial": 3, "failed": 1, "cancelled": 130}[result["status"]]


if __name__ == "__main__":
    sys.exit(main())
