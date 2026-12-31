# CLI 参数、返回值和退出码

[文档目录](../README.md) · [安装与第一条语音](../cli-package.md) · [Python API](python_api.md) · [English](../en/api/cli_api.md)

当前源码和新包使用下列命令。Windows 在解压目录把 `lau` 换成 `.\lau.exe`，Linux / macOS 用 `./lau`，源码用 `uv run --locked lau`。已发布的 pre.1 见[旧脚本与升级](#旧脚本与升级)。

直接运行 `lau`、`lau -h` 或 `lau --help`，可离线查看本机程序和工作台版本及命令。构建含修订号时一并显示。`lau help export` 与 `lau export --help` 等价。以下两条导出命令也等价，任选一种。

~~~powershell
$client = 'D:\Games\League of Legends'
lau export Annie --game $client --locale zh_CN --skin 1 --output .\Clips --format wav
lau --game $client --locale zh_CN --champion Annie --skin 1 --export .\Clips --format wav
~~~

公共选项可放在命令前或完整命令后，专用选项放在命令后。请写全选项名。`--skin`、`--target` 和适用的 `--select` 可重复，其余选项只给一次。英雄位置参数和 `--champion` 二选一。纯参数写法可用 `--export --output 目录`，不要在两处都填目录。

## 提示语言

`lau` 和 `lau web` 每次启动时读取 `LAU_CLI_LANG`。PowerShell 用 `$env:LAU_CLI_LANG = 'en'`，Bash 或 zsh 用 `export LAU_CLI_LANG=en`。可选 `zh`（简体中文）、`en`（英文）、`auto`（自动）。未设置、空值和其他值都按自动处理。

Windows 按用户显示语言顺序选择，macOS 按系统偏好语言顺序选择。Linux 取 `LC_ALL`、`LC_MESSAGES`、`LANG` 的首个非空值。在有效的常规区域下先查 `LANGUAGE` 列表，再查该消息区域。`C`、`C.UTF-8`、`POSIX` 和缺少有效区域时使用英文。各平台按顺序匹配首个 `zh` 或 `en` 变体，无匹配时使用英文。

提示语言也用于自动命名。`--filename`、`--wav`、`--wem` 指定的名称和路径保持原意。[网页语言](../workbench.md#界面语言和游戏音频)单独选择。`--locale` 只选配音，`metadata_locale` 记录实际使用的资料包。

## 来源与配音

一次只选一种来源。省略时，终端音频命令使用已确认的本地游戏。工作台上次打开的 CDN 或媒体库不会替换它。

- **本地游戏**　用 `--game 目录` 指向游戏根目录、`Game`、`LeagueClient` 或 macOS 的 `League of Legends.app`。先运行 `lau list locales --game $client` 查看可用配音。只有一种时可自动选择，有多种且未保存选择时加 `--locale zh_CN`。
- **在线版本**　用 `lau list versions` 查正式服版本和 PBE，再运行 `lau list locales --cdn 16.24` 或 `lau list locales --cdn pbe`。请换成列表中可用的版本。刷新失败时若使用上次的正式服记录，结果会标明 `stale`。
- **手动清单**　用 `--game-manifest`，需要完整名单和大厅声音时再加 `--lcu-manifest`。两者各填 16 位十六进制 ID 或不超过 64 MiB 的非空清单文件，可混用。同名文件加 `./` 前缀。两份清单的主次版本须相同，显式给出的 LCU 有误会停止。仅有 GAME 时可按内部名查局内声音。
- **离线媒体库**　`--library 目录` 只读已保存内容，沿用库内配音。多版本时按 `error_params.available` 改传具体版本目录，多目标时指定英雄内部名或 `--map 编号`。详见[离线选择](../audio-and-output.md#离线选择)。

~~~powershell
lau list skins Annie --cdn 16.24 --locale zh_CN
lau list locales --game-manifest .\game.manifest --lcu-manifest .\lcu.manifest
lau list media Yasuo --library .\VoiceLibrary --skin 0
~~~

手动清单文件也可能需要联网取数据。`--bundle-url` 仅接受 Riot 官方 HTTPS 分片目录。在线选版或仅用 ID 且沿用默认地址时，可复用已核实的本地数据。`list maps` 只列地图。CDN 地图查询和导出可能产生大流量，WAD 声明大小和实际下载量可能不同。终端会提示确认，脚本、管道或 `--json` 需明确加 `--allow-large-download` 才能继续此类请求。

## 选范围

英雄可用内部名、编号或不含空格和标点的本地名称。遇到带空格或标点的名称，可以先用 `lau list champions 赏金` 等本地关键词查到内部名 `MissFortune`。`lau list skins Annie` 会显示可直接用的 `--skin` 序号，JSON 取 `skins[].skin`。例如安妮的皮肤 1 完整 ID 为 1001，选择时用 `--skin 1`。

| 传给 `lau export` 的参数 | 会导出什么 |
| --- | --- |
| `Annie` | 整位英雄，含原皮、其他皮肤、阶段、炫彩和一组大厅声音 |
| `Annie --skin 0` | 只选原皮 |
| `Annie --skin 1 --skin 2` | 皮肤 1 和 2，共用的位置只取一次。列出全部序号也不自动加大厅 |
| `Annie --category Lobby` | 只选选用语音、禁用语音和选人音效 |
| `Annie --skin 1 --category Lobby` | 皮肤 1 和一组大厅声音 |
| `--target Annie --target Yasuo:2 --target map:11` | 安妮整位、亚索皮肤 2 和地图 11。只含安妮的大厅声音 |
| `--all-champions --category Lobby` | 所有可识别英雄的大厅声音 |

`--category Lobby` 不能和地图、技能或局内事件合用。其他 `--category` 按返回的原始分类筛选，如 `Yasuo_Base_VO`。英雄的 `--ownership` 可查看哪些皮肤共用容器。`declared_by` 是完整皮肤 ID，`owner` 表示整理归属。

## 选择一种查询方式

`list` 和 `search` 只查询。下表省略开头的 `lau` 和来源选项。纯参数写法选一种查询，只有 `--media` 或 `--event` 可以直接搭配播放、另存或导出。

| 命令 | 纯参数写法 |
| --- | --- |
| `list locales`、`list maps` | `--locales`、`--maps` |
| `list champions [关键词]` | `--champions [关键词]` |
| `list skins Yasuo` | `--champion Yasuo --skins` |
| `search Yasuo 大招` | `--champion Yasuo --search 大招` |
| `list events Yasuo --contains YasuoR` | `--champion Yasuo --events YasuoR` |
| `list media Yasuo` | `--champion Yasuo --media` |
| `list media Yasuo --event 原名` | `--champion Yasuo --event 原名` |

技能和事件查询默认覆盖所有皮肤，用 `--skin 0` 限定原皮。`search` 接受技能键、被动、`passive`、大招、`ult`、`ultimate` 或本地技能名。`search.status` 为 `matched` 表示命中，`unknown` 表示未识别，`no_match` 表示已识别但没有匹配事件。命中依据见 `events[].evidence`。

列事件时可省略原名片段，匹配片段时忽略大小写。要找音频，请用 `--event` 传完整原名或直接列出媒体。指定事件只取关联声音。

## 同号媒体

查英雄时，`--category` 限定原始声明。事件引用的文件可能放在另一类音频里。比如国服 16.24 中文的厄加特原皮，按 `--event Play_vo_Urgot_FirstEncounter3DAhri` 能找到 1 份语音和 7 份音效。加上 `--category Urgot_Base_VO` 仍能找到这 8 份文件。

`candidates[].id` 是媒体 ID，`locations` 列出它在本次范围内的位置。国服 16.24 的地图 11 有一首音乐同时出现在普通和季节资源里。下面不限定分类，先列出四个位置，再按完整来源选普通版 WPK。

~~~powershell
$map = @('--game', $client, '--map', '11', '--locale', 'zh_CN', '--media')
$music = lau @map --json | ConvertFrom-Json
$locations = ($music.candidates | Where-Object id -eq 1033476362).locations
$locations | Format-Table bytes, source -Wrap
$source = 'Map11.wad.client/ASSETS/Sounds/Wwise2016/SFX/Shared/MUS_Map11_audio.wpk'
if ($source -cin $locations.source) {
    lau @map --select 1033476362 --location $source --pcm
}
~~~

仅浏览列表时，若存在同 ID 多来源，返回状态可能为 `partial`。单条播放或导出时请复制 `locations` 中的完整 `source` 路径传入 `--location`（兼容 `--source`）。若指定后仍无法唯一定位，命令会报错提示。大厅 OGG 按英雄编号归组，选择具体语音或音效同样需要指定位置。

## 播放与导出

单条操作先用 `--select ID` 定位，必要时加 `--event 原名` 和 `--location 完整位置`。单对象目录导出、快照和比较可重复 `--select`。不指定 ID 的目录导出保留全部选中位置。

- `--pcm` 只解码首块，最多 4,096 帧，返回采样参数，不播放或保存。
- `--play` 同步播放，Linux 需要 `aplay`，macOS 使用 `afplay`。`--wem 文件` 原样保存 WEM，大厅原件的文件名用 `.ogg`。`--wav 文件` 会将指定的 WEM 或 OGG 解码为完整 WAV。这三项可以合用，两条保存路径须不同，父目录须存在，不能覆盖已有文件。 例如，`--wem` 的文件已存在时会保留它，仍会尝试写入 `--wav` 的文件。只有一项成功时退出码为 `3`。
- `--sample-format` 也可写 `--wav-format`，用于播放、探测或转 WAV。可选 `pcm16`（默认）、`pcm24`、`pcm32`、`float`、`auto`（解码器原生格式）。保留原采样率，忽略内嵌循环标记。

目录导出用 `export` 或 `--export`，默认写入存储位置下的 `exports/`。`--output 目录` 临时换位置，仍按同一规则整理和命名。未设置格式偏好时，`--format original`（也接受 `wem`）保留原件。`wav` 把 WEM 转为 WAV，`both` 同时保留 WEM 和 WAV。**三种格式都只输出一份大厅 OGG 原件。**

同一次常规目录导出按格式合并内容完全相同的文件。两份不同的 WEM 可能转出相同的 WAV，选 `both` 时会保留两份 WEM 和一份 WAV。原件和事件关系都留在库中。已有的导出文件会保留。

`--group-type` 按类型分目录，`--group-event` 按事件分目录，同时指定时先分类型。同一声音关联多个事件时分别写出。单对象只导出一条时可用 `--filename 名称`，无需后缀，不可含路径。

原件默认导出独立副本。加 `--hardlink` 时，导出目录和媒体库必须在支持硬链接的同一卷上。原地修改硬链接会改动库内原件。切换副本和硬链接时，命令行会保留同名旧文件并报告冲突，即使两者内容相同。请用 `--output` 换目录，或为单条音频换个文件名。

从游戏或 CDN 试听、另存和导出会自动保存原件。见[媒体库和文件保护](../audio-and-output.md#哪些操作会写文件)。

## 批量目标和任务

`--target` 可重复，`Annie` 与 `'Annie:*'` 都选整位。按英雄合并选择，显式给错的皮肤编号仍会报告。单张地图用 `--map 编号`，`0` 是 Common。`--all` 等于 `--all-champions --all-maps`，包括普通与已核实的经典模式英雄、大厅和 Common。

批量目标、全选和单个对象三种写法各自使用。批量和全选不能加 `--skin`、`--event`、`--select`。只给批量目标会汇总媒体目录。导出必须指定范围。以下例子假设已保存游戏和配音。

~~~powershell
lau audit --target 'Kayle:*' --target Yasuo:0 --target map:11 --json --summary
lau collect Yasuo --skin 0 --to .\VoiceLibrary
lau compare Yasuo --skin 0 --against .\VoiceLibrary --changes-only
~~~

`audit` 只检查媒体和事件关联。`collect` 固定保存一份基线，`compare` 用相同范围比较，`--changes-only` 只列变化和未核实项，与 `--summary` 互斥。三项都用本地游戏，纯参数形式为 `--audit`、`--collect 库根`、`--compare 旧版目录`。

建库、比较和离线读取时可用 `--snapshot 名称` 指定快照。建库和比较的 `--jobs N` 只控制计算内容摘要的线程数（1 至 8），不控制 [WAV 转码](../architecture.md#保存和复用)。

## 配置和更新

~~~powershell
lau config get --show-origin --json
lau config set game $client --locale zh_CN
lau config set output .\Clips
lau config unset output
lau update --channel stable --json
~~~

`config get [键]` 查看生效值，`--show-origin` 显示来源。`config set 键 值` 保存，`config unset 键` 撤销。游戏目录和配音一起核验，每个目录记住自己的选择。单改 `locale` 需要已确认的游戏。`output` 设置导出目录，撤销后用存储位置下的 `exports/`。另可设置 `format`、`sample_format`、`web.open_browser`、`update.channel` 和 `update.auto_check`。开关填 `true` 或 `false`。

终端和工作台共用 `settings.json`。`--game`、`--locale` 和 `--output` 只对本次有效。相对路径按运行命令的位置解析。`lau web [目录]` 或 `lau --web` 启动工作台，临时选择和首次存储确认见[工作台指南](../workbench.md#启动与首次设置)。

`lau update` 联网核验并等待结果，提供手动下载链接。`--channel stable` 或 `--channel preview` 只影响本次检查，平时用保存的渠道，未设置时跟随安装渠道。切换渠道不改变下载线路。不会自动安装或降级，手动退回旧版前请先备份配置和媒体库。没有便携包安装信息的源码环境会提示无法检查。

## 读取结果

新命令默认显示可读文字，脚本请传 `--json`，按标识判断结果。发生错误时，`error` 提供当前语言的说明，`error_code` 标明原因，`error_params` 给出对应参数。批量操作还要检查各个 `targets[]` 及其 `export_errors[]`、`archive_errors[]` 等明细。请勿通过匹配提示文字判断错误。

| 原因 | 可用字段和下一步 |
| --- | --- |
| `audio_locale_required` | `choice="locale"`，从 `error_params.available` 里选一个传给 `--locale` |
| `audio_locale_unavailable` | 已指定的 `error_params.requested` 不可用，核对 `available`。没有缺选标记 |
| `media_source_required` | `choice="source"`，把候选位置的 `source` 传给 `--location` |
| `source_changed` | 来源发生变化，重新查询并核对选择 |
| `wav_stream_failed` | 无法写出完整 WAV。`error_params.expected` 是预计帧数。检查原件是否完整、音频是否超过 WAV 大小限制 |

加 `--json` 时，标准输出是一份最终结果。在 PowerShell 用 `ConvertFrom-Json` 解析，紧接着读取 `$LASTEXITCODE`。能识别 `--json` 的参数错误会给出 `stage` 和提示，无法解析时可能只有标准错误。

媒体目录和批量任务可加 `--summary` 查看摘要。只查单个事件或离线列媒体时，不能加 `--summary`、`--progress`。`--json --summary` 保留来源、统计、输出位置、耗时和 `exceptions` 下的异常总数、原因及最多 3 个示例。查逐项详情请去掉 `--summary`。交互终端会显示长任务进度。管道、重定向、`--json` 或 `--summary` 默认安静。`--progress` 显式开启逐行 JSON 进度，只写标准错误。

| 退出码 | `status` | 下一步 |
| ---: | --- | --- |
| 0 | `ok` | 根据任务读结果。技能查询另看 `search.status` |
| 1 | `failed` | 检查 `error`、范围、来源和输出位置 |
| 2 | 参数错误 | 查看标准错误的用法说明，可能没有结果 JSON |
| 3 | `partial` | 核对多来源、缺少的媒体、关系和已交付文件，保留可用结果 |
| 130 | `cancelled` | 检查已完成的目标和剩余数量 |

单个目标先看 `request`、`versions`、`locale`，再看查询或导出结果。多目标先看 `totals.statuses` 和 `totals.unstarted`，再查 `targets[]`。每个对象单独报告状态。

- 全选英雄或地图做 `compare` 时，名单不同会返回 `target_changes`。仅当前有的目标标为 `skipped`，只为两边共有的目标统计音频和事件变化。显式 `--target` 只核对指定目标。
- `positions` 统计音频引用条目数，`multiple_sources` 统计出现在多个容器来源中的媒体 ID 数（因此 `positions` 可能大于唯一 ID 数）。
- `batch.completed`、`written`、`reused`、`unavailable` 分别记录完成、新写、复用和不可用数量。导出按输出文件计，入库按引用条目计，`written_bytes` 只计新写入的音频字节。
- `unresolved` 表示查询仍有未决缺口。审计和入库还会报告 `relations`、`relation_issues` 和 `missing_media`；批量导出逐项失败见 `export_errors`。
- 限定 `--category` 或按 `--event` 选择部分候选时，找不到位置的播放引用仍会保留。多目标审计摘要的 `totals.relations.missing_media` 统计受影响的事件声明数。比较时对应事件计入 `event_counts.unverified`，即使原件全部相同也会返回 `3`。
- `query_wad_bytes` 和 `wad_bytes` 为查询阶段和请求结束时累计向 WAD 请求的字节数。`query_ms`、`pcm.ready_ms` 和 `total_ms` 都从应用开始执行时起算，不能直接相加；多目标的单项目耗时见 `targets[].ms`。

### 为什么审计返回 3

国服 16.24.8476386 简中运行上面的三目标审计，全部开始执行，`totals.unstarted` 为 0。去掉 `--summary` 查看明细，凯尔有 1,284 个位置，其中大厅 3 个。一个媒体 ID 有多个位置。亚索原皮的 221 个位置正常。地图 11 有 5,179 个位置，304 条事件未完整解析，7 条事件缺少音频。整体返回 `3`，可用部分仍保留。

## 旧脚本与升级

~~~powershell
lau $client Yasuo --locale zh_CN --search 大招
lau .\VoiceLibrary Yasuo --offline --skin 0 --events
~~~

- 路径开头的脚本继续默认返回 JSON。单英雄默认原皮，`--all-skins` 选全部皮肤，`--lobby` 另加大厅。`--export 目录` 仍按编号命名，省略目录时使用描述性名称。旧写法的 `wav` 或 `both` 仍会转换 OGG，摘要保留逐目标结果。
- 目录名恰好是命令时，用 `./web`、`./export` 或 `--game ./export`。Windows 新包把 `lau-web.exe` 换成 `lau-web.bat` 快捷入口，脚本请调用 `lau.exe web`。Linux / macOS 可用 `./lau web` 或 `./lau-web`。
- 升级前请核对旧配置和库的位置，先完成未结束的迁移。首次明确保存偏好时合并旧设置，收藏和任务历史单独保留。旧快照的皮肤或大厅范围不一致时，按提示或 `error_params.legacy_command` 复现原选择。
- 缺少音频包或目标无法识别会明确报错，其他能处理的目标仍会继续。部分完成返回 `3`，全部失败返回 `1`。公共写入失败（如磁盘已满）会停止后续任务。解决问题后用原命令重跑，先核对来源、配音和选择是否仍相同。

[命令表](../../lol_audio_unpack/cli_help.py) · [参数解析](../../lol_audio_unpack/cli_syntax.py) · [请求校验](../../lol_audio_unpack/app/request.py)
