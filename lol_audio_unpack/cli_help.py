"""命令表、参数来源和帮助共用同一组可用选项。无需安装工作台或加载游戏依赖。"""

from .cli_version import header

# 选项以命令行拼写登记。空值表示开关，方括号表示旧脚本也支持的可省参数值。
OPTIONS = {
    "game": ("DIR", "本地游戏目录", "Local game folder"),
    "cdn": ("PATCH", "在线选版，例如 16.24 或 pbe", "Online patch, e.g. 16.24 or pbe"),
    "game-manifest": ("ID|FILE", "GAME 清单 ID 或文件", "GAME manifest ID or file"),
    "lcu-manifest": (
        "ID|FILE",
        "配套的 LCU 清单 ID 或文件",
        "Matching LCU manifest ID or file",
    ),
    "bundle-url": ("URL", "指定 Riot 分片下载目录", "Riot bundle download directory"),
    "allow-large-download": (
        "",
        "确认本次 CDN 地图大流量操作",
        "Confirm a large CDN map download for this run",
    ),
    "library": (
        "DIR",
        "离线读取已有媒体库或版本目录",
        "Read a saved library or version offline",
    ),
    "locale": ("CODE", "选择配音，例如 zh_CN", "Audio locale, e.g. en_US"),
    "champion": (
        "NAME",
        "指定一位英雄，也可用位置参数",
        "Champion instead of a positional name",
    ),
    "skin": (
        "N",
        "选指定皮肤，可重复。0 选原皮",
        "Pick a skin, repeatable. 0 is the base skin",
    ),
    "category": (
        "NAME",
        "Lobby 选英雄级声音，可与皮肤合选。其他值筛选原始分类",
        "Lobby adds champion select audio to explicit skins. Other values filter raw categories",
    ),
    "map": ("N", "指定地图，0 表示 Common", "Map number, 0 for Common"),
    "target": (
        "TARGET",
        "可重复，例如 Annie、Yasuo:2、map:11",
        "Repeat for Annie, Yasuo:2 or map:11",
    ),
    "all-champions": (
        "",
        "全部英雄、皮肤和选人音频",
        "All champions, skins and champion select audio",
    ),
    "all-maps": ("", "全部地图及 Common", "All maps including Common"),
    "all": (
        "",
        "全部英雄和地图，含选人音频及 Common",
        "All champions and maps, including champion select and Common",
    ),
    "ownership": ("", "核实英雄声音的皮肤归属", "Check which skins own each sound"),
    "event": ("NAME", "限定一个事件原名", "Use an exact event name"),
    "contains": ("TEXT", "按事件原名的片段筛选", "Filter raw event names by substring"),
    "select": (
        "ID",
        "选媒体编号。单对象导出、快照和比较可重复",
        "Media ID. Repeat for one target in export, collect or compare",
    ),
    "location": (
        "SOURCE",
        "同号时指定完整 source，兼容 --source",
        "Full source for an ambiguous ID, also --source",
    ),
    "output": ("DIR", "本次导出目录", "Export folder for this run"),
    "format": (
        "FORMAT",
        "original（默认，兼容 wem）、wav 或 both，OGG 保留原件",
        "original (default, also wem), wav or both. OGG stays original",
    ),
    "sample-format": (
        "TYPE",
        "pcm16（默认）、pcm24、pcm32、float 或 auto，兼容 --wav-format",
        "pcm16 (default), pcm24, pcm32, float or auto, also --wav-format",
    ),
    "group-type": ("", "按声音类型分目录", "Group by audio type"),
    "group-event": ("", "按事件分目录", "Group by event"),
    "hardlink": (
        "",
        "同卷原件使用硬链接，改写也会改变库中原件",
        "Hard-link originals on one volume. Edits also change library copies",
    ),
    "filename": (
        "NAME",
        "指定单条成品名称，不含路径",
        "Name a single export without a path",
    ),
    "snapshot": ("NAME", "指定命名快照", "Use a named snapshot"),
    "to": (
        "DIR",
        "保存快照的库根目录（必填）",
        "Archive root for this snapshot (required)",
    ),
    "against": (
        "DIR",
        "同范围比较基线（必填）",
        "Baseline with the same scope (required)",
    ),
    "jobs": ("N", "计算内容摘要的线程数，1 至 8", "Hashing threads, from 1 to 8"),
    "changes-only": (
        "",
        "只列变化和未核实项",
        "List changes and unverified entries only",
    ),
    "port": (
        "N",
        "监听端口，默认 17632，0 自动分配",
        "Loopback port, default 17632, 0 for automatic",
    ),
    "headless": (
        "",
        "仅开本机 API 和试听流，不打开浏览器",
        "Local API and playback only, without a browser",
    ),
    "show-origin": ("", "显示各项的取值来源", "Show where each value came from"),
    "channel": (
        "CHANNEL",
        "仅此次检查 stable 或 preview",
        "Check stable or preview for this run only",
    ),
    "json": ("", "输出一个 JSON 对象", "Print one JSON object"),
    "summary": ("", "仅输出摘要", "Summarize batch results"),
    "progress": (
        "",
        "向标准错误逐行输出 JSON 进度",
        "Write JSON progress lines to stderr",
    ),
    "web": ("", "启动工作台", "Start the workbench"),
    "locales": ("", "列出可用配音", "List audio locales"),
    "maps": ("", "列出地图", "List maps"),
    "champions": ("[TEXT]", "按关键词查可用英雄", "Find champions by keyword"),
    "skins": ("", "列出一位英雄的皮肤", "List skins for a champion"),
    "events": (
        "[TEXT]",
        "列出事件，可按原名片段筛选",
        "List events, optionally filtering by name",
    ),
    "media": ("", "列出媒体位置", "List media locations"),
    "search": ("TEXT", "按技能或关键词查事件", "Search events by ability or keyword"),
    "export": (
        "[DIR]",
        "导出到指定或默认目录",
        "Export to the specified or default folder",
    ),
    "collect": ("DIR", "保存版本快照", "Collect a snapshot"),
    "compare": ("DIR", "与基线比较", "Compare with a baseline"),
    "audit": ("", "只读检查资源和事件", "Audit media and event links"),
    "play": ("", "同步试听一条声音", "Play a single sound"),
    "pcm": ("", "只探测首块 PCM", "Probe the first PCM block"),
    "wem": (
        "FILE",
        "另存一份原件，OGG 使用 .ogg",
        "Save the original, using .ogg for OGG audio",
    ),
    "wav": ("FILE", "另存为 WAV", "Save as WAV"),
}

ALIASES = {"wav-format": "sample-format", "source": "location"}
LOCAL = {"game", "locale"}
CDN = {"cdn", "game-manifest", "lcu-manifest", "bundle-url"}
ONLINE = LOCAL | CDN
SOURCES = ONLINE | {"library"}
REPORT = {"json", "summary", "progress"}
OUTPUT = {
    "output",
    "format",
    "sample-format",
    "group-type",
    "group-event",
    "hardlink",
    "filename",
}
OBJECT = {"champion", "skin", "category", "ownership"}
BATCH = {"target", "all", "all-champions", "all-maps"}
PICK = {"select", "location"}
SINGLE = {"pcm", "play", "wav", "wem"}
QUERY = {"locales", "maps", "champions", "skins", "events", "event", "media", "search"}
ACTIONS = {"web", "collect", "compare", "audit", "export"}
COMMON = (
    SOURCES | REPORT | {"output", "format", "sample-format", "allow-large-download"}
)
_LOOKUP = SOURCES | OBJECT | {"snapshot", "json"}
_MEDIA = _LOOKUP | {"map", "allow-large-download"}
_ADVANCED = LOCAL | OBJECT | BATCH | REPORT | {"map"}
_BASELINE = _ADVANCED | PICK | {"event", "snapshot", "jobs"}
_STATS = _MEDIA | BATCH | REPORT | {"event"}

ALLOWED = {
    "web": ONLINE | {"port", "headless", "output"},
    "list versions": {"json"},
    "list locales": (ONLINE - {"locale"}) | {"json"},
    "list maps": ONLINE | {"json"},
    "list champions": ONLINE | {"json"},
    "list skins": ONLINE | {"champion", "json"},
    "list events": _MEDIA | {"contains"},
    "list media": _STATS,
    "search": _LOOKUP,
    "export": _STATS | OUTPUT | PICK,
    "collect": _BASELINE | {"to"},
    "compare": _BASELINE | {"against", "changes-only"},
    "audit": _ADVANCED,
    "single": _MEDIA | PICK | SINGLE | {"sample-format", "event"},
    "config get": {"show-origin", "json"},
    "config set": {"locale", "json"},
    "config unset": {"json"},
    "update": {"channel", "json"},
}

COMMANDS = {
    "web": ("启动本机声音工作台", "Start the local workbench"),
    "list": (
        "查看版本、配音、英雄、皮肤、地图、事件和音频",
        "List versions, locales, champions, skins, maps, events and media",
    ),
    "search": ("按技能或关键词查事件", "Find events by ability or keyword"),
    "export": (
        "提取音频，可将 WEM 转为 WAV",
        "Export audio and optionally convert WEM to WAV",
    ),
    "config": ("查看或修改默认配置", "View or change defaults"),
    "update": (
        "联网检查程序更新，提供下载链接",
        "Check for updates and show download links",
    ),
    "help": ("查看命令帮助", "Show command help"),
    "collect": ("保存版本快照", "Collect a version snapshot"),
    "compare": ("对比版本差异", "Compare versions"),
    "audit": ("检查音频资源和事件关联", "Audit media and event links"),
}
SUBCOMMANDS = {
    "list versions": ("列出正式服补丁和 PBE", "List live patches and PBE"),
    "list locales": ("列出当前来源的配音", "List available audio locales"),
    "list maps": ("列出地图编号和 Common", "List map IDs and Common"),
    "list champions": ("查可用英雄及内部名", "Look up champions and internal names"),
    "list skins": ("列出皮肤、阶段和炫彩", "List skins, stages and chromas"),
    "list events": ("按原名列出事件", "List events by raw name"),
    "list media": ("列出音频位置及同号来源", "List media locations and their sources"),
    "config get": ("查看默认配置", "Read defaults"),
    "config set": ("保存一项偏好", "Save a preference"),
    "config unset": ("撤销一项偏好", "Remove a preference"),
}
POSITIONALS = {
    "web": "[DIR]",
    "list champions": "[KEYWORD]",
    "list skins": "CHAMPION",
    "list events": "[CHAMPION]",
    "list media": "[CHAMPION]",
    "search": "[CHAMPION] KEYWORD",
    "export": "[CHAMPION]",
    "collect": "[CHAMPION] --to DIR",
    "compare": "[CHAMPION] --against DIR",
    "audit": "[CHAMPION]",
    "config get": "[KEY]",
    "config set": "KEY VALUE",
    "config unset": "KEY",
    "help": "[COMMAND ...]",
}
EXAMPLES = {
    "": [
        "web",
        "config get",
        "list skins Annie",
        "export Annie",
        "export Annie --skin 1 --category Lobby --format wav",
        "--game ./game --all --export ./audio",
    ],
    "web": [
        "web --game ./game --locale zh_CN --port 0",
        "web --game-manifest ./game.manifest --lcu-manifest ./lcu.manifest",
    ],
    "list versions": ["list versions --json"],
    "list locales": ["list locales --cdn 16.24"],
    "list maps": ["list maps --game ./game"],
    "list champions": ["list champions Yasuo"],
    "list skins": ["list skins Annie"],
    "list events": ["list events Yasuo --contains YasuoR"],
    "list media": [
        "list media Annie --category Lobby",
        "list media Yasuo --skin 0 --event Play_vo_Yasuo_YasuoR_cast3D",
        "--champion Yasuo --skin 0 --select 1578307795 --pcm",
    ],
    "search": ["search Yasuo R", "search Yasuo R --skin 1"],
    "export": [
        "export Annie",
        "export Annie --skin 1 --category Lobby --format wav",
        "export --target Annie --target Yasuo:2",
        "export --all --format both --output ./audio",
        "export Annie --game-manifest ./game.manifest --lcu-manifest ./lcu.manifest",
    ],
    "config get": ["config get --show-origin", "config get game --json"],
    "config set": ["config set game ./game --locale zh_CN", "config set format both"],
    "config unset": ["config unset output"],
    "update": ["update --channel stable --json"],
    "collect": ["collect Yasuo --to ./archive"],
    "compare": ["compare Yasuo --against ./archive --changes-only --json"],
    "audit": ["audit --target Kayle --target map:11 --summary"],
    "help": ["help export", "help list events"],
}


def _commands(text, names):
    return [f"  {name:<14} {text(*labels)}" for name, labels in names.items()]


def _options(text, keys):
    rows = []
    for name, (metavar, zh, en) in OPTIONS.items():
        if name in keys:
            flag = f"--{name} {metavar}".rstrip()
            rows.append(f"  {flag:<26} {text(zh, en)}")
    rows.append(f"  {'-h, --help':<26} {text('显示帮助', 'Show help')}")
    return rows


def help_page(command, text):
    lines = [header(text)]
    if not command:
        common = {
            k: v
            for k, v in COMMANDS.items()
            if k not in ("collect", "compare", "audit")
        }
        lines += [
            text("英雄联盟音频提取工具", "League of Legends audio extractor"),
            "",
            text(
                "用法  lau <命令> [参数] 或 lau [选项]",
                "Usage  lau <command> [options] or lau [options]",
            ),
            "",
            text("常用命令", "Commands"),
            *_commands(text, common),
            "",
            text("高级功能", "Advanced"),
            *_commands(text, {k: v for k, v in COMMANDS.items() if k not in common}),
            "",
            text("常用选项（按命令适用）", "Common options (where supported)"),
            *_options(
                text,
                (SOURCES | OBJECT | BATCH | REPORT | {"map", "output", "format"})
                - {"ownership", "target", "bundle-url"},
            ),
        ]
    elif command in {"list", "config"}:
        names = {
            k.split()[1]: v
            for k, v in SUBCOMMANDS.items()
            if k.startswith(command + " ")
        }
        lines += [
            "",
            f"lau {command} " + text("<命令> [选项]", "<command> [options]"),
            "",
            *_commands(text, names),
        ]
    else:
        description = (COMMANDS | SUBCOMMANDS)[command]
        line = f"lau {command} {POSITIONALS.get(command, '')}".rstrip()
        lines += [text(*description), "", line + text(" [选项]", " [options]"), ""]
        keys = ALLOWED.get(command, set())
        lines += _options(text, keys)
        if command == "list media":
            lines += [
                "",
                text(
                    "纯参数模式下另存、试听或探测",
                    "Save, play or probe in option-only mode",
                ),
                *_options(text, SINGLE | PICK | {"sample-format"})[:-1],
            ]
        if command in {"export", "list media", "collect", "compare", "audit"}:
            lines += [
                "",
                text(
                    "整位英雄包含全部皮肤和选人音频。指定皮肤后，加 --category Lobby 合选选人音频。",
                    "A champion includes all skins and champion select audio. With explicit skins add --category Lobby to include champion select.",
                ),
            ]
    if command.startswith("config"):
        lines += [
            "",
            text("配置键", "Keys"),
            "  game, locale, output, format, sample_format, web.open_browser,",
            "  update.channel, update.auto_check",
        ]
    if examples := EXAMPLES.get(command):
        lines += [
            "",
            text("示例", "Examples"),
            *(f"  lau {example}" for example in examples),
        ]
    if not command or command in ("list", "config"):
        lines += [
            "",
            text(
                "运行 lau <命令> --help 查看可用参数及示例。",
                "Use lau <command> --help for options and examples.",
            ),
        ]
    return "\n".join(lines)
