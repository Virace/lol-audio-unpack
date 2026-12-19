"""V4 命令行入口。"""

import argparse
import json
import sys
from pathlib import Path

from .formats import DEFAULT_SAMPLE_FORMAT, EXPORT_FORMATS, SAMPLE_FORMATS


def argument_parser():
    parser = argparse.ArgumentParser(
        prog=None if __name__ == "__main__" else "lau",
        description="从本地客户端查找英雄和地图音频",
    )
    parser.add_argument(
        "client", type=Path, help="英雄联盟客户端根目录或 Game 子目录，离线时传入库目录"
    )
    parser.add_argument("champion", nargs="?", help="英雄内部名")
    parser.add_argument("--map", type=int, help="地图编号，0 表示 Common")
    parser.add_argument(
        "--skin",
        type=int,
        action="append",
        dest="skin_ids",
        help="皮肤序号，默认 0，浏览媒体时可重复",
    )
    parser.add_argument(
        "--all-skins", action="store_true", help="处理该英雄全部皮肤和炫彩"
    )
    parser.add_argument(
        "--ownership", action="store_true", help="核对英雄全部声明并列出所查容器归属"
    )
    parser.add_argument(
        "--target",
        action="append",
        help="批量目标，可重复，例如 Kayle:67、Yasuo:* 或 map:11",
    )
    parser.add_argument(
        "--all-champions",
        action="store_true",
        help="本地名单和资源包共有的全部英雄及皮肤",
    )
    parser.add_argument("--locale", help="语言包名称，只有一个时自动选择")
    parser.add_argument(
        "--all-maps",
        action="store_true",
        help="处理本地 Common 和所有编号地图，可同时指定 --all-champions",
    )
    parser.add_argument("--category", help="限定 BIN 中的原始分类名")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--champions", nargs="?", const="", metavar="关键词", help="查本地英雄名单"
    )
    mode.add_argument("--skins", action="store_true", help="列出英雄皮肤与炫彩")
    mode.add_argument(
        "--search", metavar="技能", help="按技能槽、大招、被动或本地技能名查原始事件"
    )
    mode.add_argument(
        "--events",
        nargs="?",
        const="",
        metavar="关键词",
        help="列出原始事件名，可按子串筛选",
    )
    mode.add_argument("--event", help="精确原始事件名")
    mode.add_argument("--media", action="store_true", help="直接浏览声明中的媒体")
    parser.add_argument(
        "--select",
        dest="select_ids",
        metavar="SELECT",
        type=int,
        action="append",
        default=[],
        help="媒体 ID，批量时可重复",
    )
    parser.add_argument("--source", help="同号时选择 locations 中的 source")
    parser.add_argument(
        "--lobby",
        action="store_true",
        help="附加英雄选用、禁用语音和选人音效，可用 --category Lobby 单独查询",
    )
    parser.add_argument("--wem", type=Path, help="保存原始 WEM，大厅原件使用 .ogg 路径")
    parser.add_argument("--pcm", action="store_true", help="解码首块 PCM，不播放")
    parser.add_argument(
        "--play",
        action="store_true",
        help="通过默认设备同步试听所选一条，Linux 需要 aplay",
    )
    parser.add_argument("--wav", type=Path, help="导出完整 WAV")
    parser.add_argument(
        "--sample-format",
        "--wav-format",
        choices=SAMPLE_FORMATS,
        default=DEFAULT_SAMPLE_FORMAT,
        help="WAV 采样格式，默认 %(default)s",
    )
    parser.add_argument(
        "--group-type", action="store_true", help="独立导出时按音频类型分目录"
    )
    parser.add_argument(
        "--group-event", action="store_true", help="独立导出时按事件分目录"
    )
    parser.add_argument(
        "--hardlink",
        action="store_true",
        help="同卷原件使用硬链接，原地改写也会影响库内原件",
    )
    parser.add_argument("--filename", help="单条独立导出的文件名，自动补齐格式后缀")
    parser.add_argument(
        "--export",
        nargs="?",
        type=Path,
        const=True,
        help="导出音频，省略目录时使用默认输出根目录下的 exports",
    )
    parser.add_argument(
        "--format",
        choices=EXPORT_FORMATS,
        help="批量导出原件、WAV 或两者，默认原件",
    )
    task = parser.add_mutually_exclusive_group()
    task.add_argument(
        "--collect", type=Path, help="将原始音频和事件清单保存到本地媒体库"
    )
    task.add_argument(
        "--audit",
        action="store_true",
        help="只检查声明、事件关系和媒体目录，不写出音频",
    )
    task.add_argument(
        "--compare", type=Path, help="与本地媒体库中相同范围的原始音频和事件核对"
    )
    task.add_argument(
        "--offline", action="store_true", help="只读取本地媒体库，无需游戏客户端"
    )
    parser.add_argument("--jobs", type=int, help="入库和核对时的摘要计算线程数，默认 1")
    parser.add_argument("--snapshot", help="在本地媒体库中新增或读取指定名称的快照")
    parser.add_argument(
        "--summary", action="store_true", help="仅输出批处理统计、状态和错误"
    )
    parser.add_argument(
        "--progress", action="store_true", help="在标准错误逐行输出 JSON 进度"
    )
    parser.add_argument(
        "--changes-only", action="store_true", help="核对时只列变化与未核实项"
    )
    return parser


def print_progress(event):
    print(json.dumps(event, ensure_ascii=False), file=sys.stderr, flush=True)


def cli_hints(row):
    if field := row.pop("choice", None):
        hints = {
            "champions": "{}，请用 --champions 查内部名",
            "locale": "请用 --locale {}",
            "category": "{}，请用 --category 限定声明",
            "source": "{}，请用 --source 指定候选中的 source",
            "skin": "{}，媒体库中有多个皮肤时可用 --skin 限定",
        }
        row["error"] = "ValueError: " + hints[field].format(row["error"])
    if row.get("search", {}).get("status") == "unknown":
        row["search"]["hint"] = "可用技能槽、大招、被动或 --events 原名子串"


def main():
    parser = argument_parser()
    values = vars(parser.parse_args())
    # 帮助与参数语法错误无需加载格式库。
    from .app.run import Request, execute_request

    progress = values.pop("progress")
    if values.get("export") is True:
        from .app.paths import layout

        try:
            values["export"] = Path(layout()["output"])
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
        values["organized"] = values["descriptive"] = True
    request = Request(**values)
    if progress and not (request.batch or request.media):
        parser.error("--summary 和 --progress 适用于批量任务或媒体目录")
    try:
        result = execute_request(
            request, print_progress if progress else None, cli=True
        )
    except ValueError as exc:
        parser.error(str(exc))
    # 名单查询保留旧版 JSON 的空数组，其他查询使用单个 ID 或 null。
    if request.champions is not None or request.skins:
        result["request"]["select"] = []
    cli_hints(result)
    for row in result.get("targets", ()):
        cli_hints(row)
    print(json.dumps(result, ensure_ascii=False, default=str))
    return {"ok": 0, "partial": 3, "failed": 1, "cancelled": 130}[result["status"]]


if __name__ == "__main__":
    sys.exit(main())
