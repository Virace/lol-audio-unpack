# CLI 参数、返回值和退出码

[文档目录](../README.md) · [安装与第一条语音](../cli-package.md) · [Python API](python_api.md) · [English](../en/api/cli_api.md)

~~~text
lau 客户端目录 英雄 [范围] 查询方式 [选择] [操作]
lau 客户端目录 --map 编号 [范围] 查询方式 [选择] [操作]
lau 客户端目录 批量目标 [操作]
lau 库或版本或目标目录 [英雄 | --map 编号] --offline [查询方式] [选择] [导出]
~~~

下面以 PowerShell 为例说明参数组合。使用免安装便携包时将命令前缀 `uv run --locked lau` 替换为解压目录中的 `.\lau.exe`（Linux / macOS 为 `./lau`）即可。把 `$client` 设为包含 `Game` 的本机路径（也可直接传 `Game` 子目录或 macOS 的 `League of Legends.app`，程序会核对布局并定位根目录）。离线路径仍按库、版本或目标目录解释。查看当前版本支持的参数可用 `lau --help`。

## 提示语言

`lau` 和 `lau-web` 每次启动时读取 `LAU_CLI_LANG`。PowerShell 用 `$env:LAU_CLI_LANG = 'en'`，Bash 或 zsh 用 `export LAU_CLI_LANG=en`。可选 `zh`（简体中文）、`en`（英文）、`auto`（自动）。未设置、空值和其他值都按自动处理。

Windows 按用户显示语言顺序选择，macOS 按系统偏好语言顺序选择。Linux 取 `LC_ALL`、`LC_MESSAGES`、`LANG` 的首个非空值。在有效的常规区域下先查 `LANGUAGE` 列表，再查该消息区域。`C`、`C.UTF-8`、`POSIX` 和缺少有效区域时使用英文。各平台按顺序匹配首个 `zh` 或 `en` 变体，无匹配时使用英文。

提示语言也用于 `lau` 的自动命名。裸 `--export` 会生成描述性文件名，`--export 目录` 仍用媒体编号。`--filename`、`--wav`、`--wem` 指定的名称和路径保持原意。`lau-web` 的终端提示与[网页语言](../workbench.md#界面语言和游戏音频)相互独立。`--locale` 只选游戏音频包，`metadata_locale` 记录实际使用的资料包。

## 选范围

| 参数 | 作用和限制 |
| --- | --- |
| `英雄` | 英雄内部名、数字编号，或不含空格与标点的本地名称（如 `Yasuo`、`157`、`亚索`；带空格或符号的英文名如 `Miss Fortune` 请先用 `--champions` 查内部名）。经典模式英雄用独立编号或内部名，如 `Jade_Wukong` |
| `--map N` | 地图编号，`0` 为 Common。与英雄和皮肤互斥 |
| `--locale zh_CN` | 音频语言。只有一个语言包时自动选择，多个时显式指定。资料包可回退到 `default`，不会因此换音频语言 |
| `--skin N`、`--all-skins` | 传 `--skins` 结果里的 `skin` 序号，默认 0。媒体查询可重复指定。全选包括资料列出的各个阶段和炫彩 |
| `--ownership` | 查看英雄所有皮肤共用哪些音频包。容器的 `declared_by` 列出完整皮肤 ID，`owner` 表示整理归属，不扩大输出范围 |
| `--category 名称` | 限定原始分类，按返回的 `categories` 填写，如 `Yasuo_Base_VO` |
| `--lobby` | 英雄媒体查询附加大厅选用、禁用语音和音效。加 `--category Lobby` 只查大厅 |

## 选择一种查询方式

| 参数 | 返回内容 |
| --- | --- |
| `--champions [关键词]` | 查本地名单，省略关键词列出可用英雄。此时不传英雄位置参数 |
| `--skins` | 列出皮肤、各阶段和炫彩的序号、名称与父级。首阶段与主款同号时只列一次 |
| `--search 技能` | 按 Q、W、E、R、P、被动、passive、大招、终极技能、ult、ultimate 或本地技能名查找事件。多词名称如 `"Last Breath"` 需加引号且依赖本地资料。返回 `search` 和 `events` |
| `--events [子串]` | 按原名做忽略大小写的子串匹配，省略子串列出全部事件名 |
| `--event 原名` | 精确匹配事件名，按播放关系查 `candidates`。同名事件可用 `--category` 限定 |
| `--media` | 直接列出所选范围内的音频 |

`--events` 和 `--search` 只列出事件。使用 `--search` 时，看 `search.status` 区分 `matched`、未识别关键词 `unknown` 和已识别技能但没有匹配事件的 `no_match`。命中依据在 `events[].evidence`。要取声音，改用 `--event` 或 `--media`。

~~~powershell
$client = 'D:\Games\League of Legends'
uv run --locked lau $client Yasuo --locale zh_CN --events YasuoR
uv run --locked lau $client Kayle --locale zh_CN --skin 67 --ownership --media
uv run --locked lau $client Seraphine --locale zh_CN --skin 2 --skin 3 --media
uv run --locked lau $client Yasuo --locale zh_CN --lobby --category Lobby
~~~

## 同号媒体

查英雄时，`--category` 限定原始声明。事件引用的文件可能放在另一类音频里。比如国服 16.24 中文的厄加特原皮，按 `--event Play_vo_Urgot_FirstEncounter3DAhri` 能找到 1 份语音和 7 份音效。加上 `--category Urgot_Base_VO` 仍能找到这 8 份文件。

`candidates[].id` 是媒体 ID，`locations` 列出它在本次范围内的位置。国服 16.24 的地图 11 有一首音乐同时出现在普通和季节资源里。下面不限定分类，先列出四个位置，再按完整来源选普通版 WPK。

~~~powershell
$map = @($client, '--map', '11', '--locale', 'zh_CN', '--media')
$music = uv run --locked lau @map | ConvertFrom-Json
$locations = ($music.candidates | Where-Object id -eq 1033476362).locations
$locations | Format-Table bytes, source -Wrap
$source = 'Map11.wad.client/ASSETS/Sounds/Wwise2016/SFX/Shared/MUS_Map11_audio.wpk'
if ($source -cin $locations.source) {
    uv run --locked lau @map --select 1033476362 --source $source --pcm
}
~~~

仅浏览列表时，若存在同 ID 多来源，返回状态可能为 `partial`。单条播放或导出时请复制 `locations` 中的完整 `source` 路径传入 `--source`；若指定后仍无法唯一定位，命令会报错提示。大厅 OGG 按英雄编号归组，选择具体语音或音效同样需要传入 `--source`。

## 播放与导出

| 参数 | 用法 |
| --- | --- |
| `--select ID`、`--source 来源` | 单条播放或保存需要指定一个 ID（`--source` 仅在单选一个 ID 时使用）。单对象的批量导出、入库和版本核对可重复传多个 `--select`，省略则处理范围内全部音频 |
| `--wem 路径` | 原样保存单条 WEM（大厅原件同样用此参数，保存路径须以 `.ogg` 结尾） |
| `--pcm` | 解码首块（至多 4,096 帧）验证可读性，在 JSON 中返回采样参数和帧数，不输出 PCM 原始字节 |
| `--play`、`--wav 路径` | 用系统默认设备同步播放、写出完整 WAV，两者可同时使用。Linux 播放需 `aplay`，macOS 调用 `afplay`。同时保存原件与 WAV 时请提供不同路径 |
| `--sample-format` 或 `--wav-format` | 传 `pcm16`（默认）、`pcm24`、`pcm32`、`float` 或 `auto`（保持解码器原生格式）；忽略内嵌循环标记，保留原始采样率 |
| `--export [目录]` | 批量导出独立文件。省略目录时导出到默认 `exports/` 并使用描述性命名；指定目录时按媒体编号命名。不能与单条播放/保存、入库、审计或版本核对同时使用 |
| `--format wem`、`wav`、`both` | 仅搭配 `--export` 使用：默认导出原件（含大厅 OGG）、只导 WAV，或两者同时导出 |
| `--group-type`、`--group-event` | 批量导出时按音频类型、事件名分子目录（同时指定时先分类型再分事件）。一条音频关联多个事件会分别写出，无事件关联的归入“未关联事件” |
| `--filename 名称` | 单对象仅导出一条音频时自定义文件名（自动补齐格式后缀，不能包含目录分隔符） |
| `--hardlink` | 仅批量导出原件时可选，要求导出目录与媒体库位于同一磁盘分区。原地修改硬链接文件会一并改动媒体库原件，后续需要编辑文件时请保持默认复制 |

从游戏导出和播放会增量保存原件。路径、覆盖和备份规则见[媒体库说明](../audio-and-output.md)。命令行批量导出 `wav` 或 `both` 时，大目标可自动启用[独立解码进程](../architecture.md#保存和复用)。`--jobs` 不控制转码。

## 批量目标和任务

~~~powershell
uv run --locked lau $client --locale zh_CN --target 'Kayle:*' --target Yasuo:0 --target map:11 --audit --summary
uv run --locked lau $client --locale zh_CN --all-champions --all-maps --media --summary --progress
~~~

| 参数 | 作用和限制 |
| --- | --- |
| `--target 英雄:序号`、`--target '英雄:*'`、`--target map:编号` | 可重复。同一英雄的选择会合并。不能再加单对象、单条选择或全量选项 |
| `--all-champions`、`--all-maps` | 前者选 `--champions` 列出的所有英雄及全部皮肤，普通与已核实的经典模式各算一个目标。后者只选 Common 和本地编号地图。两者可以合用 |
| `--audit` | 检查事件、播放关系和音频目录，不能限定单个事件或 ID。不逐条解码 |
| `--collect 库根` | 保存固定范围的原件和关系，返回 `version_dir` 和每个已完成目标的 `collection` |
| `--compare 旧版目录` | 用相同选择对比新旧版本的音频和事件。`--changes-only` 只列变化及未核实项，不能与 `--summary` 合用 |
| `--offline` | 第一个路径改传已保存的库、版本或目标目录。可配单条播放/保存或批量导出，无需客户端 |
| `--snapshot 名称` | 在库根新增或指定同范围快照，适用于入库、离线和核对 |
| `--jobs N` | 只控制 `--collect` 和 `--compare` 的来源摘要作业数，1 至 8，默认 1。独立文件的读写由[批量处理](../architecture.md#保存和复用)另行调度 |
| `--summary` | 本地媒体目录或批量任务仅保留统计、状态和错误，省略明细 |
| `--progress` | 媒体目录或批量任务向标准错误逐行写 JSON 进度，标准输出仍是一份最终结果 |

审计、入库、核对和离线读取至多选一项。批量任务默认使用媒体范围。只列出多个目标、不指定操作时汇总目录。批量导出时，指定的独立目录下按目标分子目录。

## 读取结果

控制流程看英文标识。发生错误时，`error` 提供当前语言的说明，`error_code` 标明原因，`error_params` 给出对应参数。批量操作还要检查各个 `targets[]` 及其 `export_errors[]`、`archive_errors[]` 等明细。请勿通过匹配提示文字判断错误。

| 原因 | 可用字段和下一步 |
| --- | --- |
| `audio_locale_required` | `choice="locale"`，从 `error_params.available` 里选一个传给 `--locale` |
| `audio_locale_unavailable` | 已指定的 `error_params.requested` 不可用，核对 `available`。没有缺选标记 |
| `media_source_required` | `choice="source"`，把候选位置的 `source` 传给 `--source` |
| `source_changed` | 来源发生变化，重新查询并核对选择 |
| `wav_stream_failed` | 无法写出完整 WAV。`error_params.expected` 是预计帧数。检查原件是否完整、音频是否超过 WAV 大小限制 |

正常进入应用后，标准输出为一个 JSON 对象。在 PowerShell 中用 `ConvertFrom-Json` 解析，紧接着读取 `$LASTEXITCODE`。采集进度时分开两个输出流。

| 退出码 | `status` | 下一步 |
| ---: | --- | --- |
| 0 | `ok` | 根据任务读结果。技能查询另看 `search.status` |
| 1 | `failed` | 检查 `error`、范围、来源和输出位置 |
| 2 | 参数错误 | 查看标准错误的用法说明，可能没有结果 JSON |
| 3 | `partial` | 核对多来源、缺少的媒体、关系和已交付文件，保留可用结果 |
| 130 | `cancelled` | 检查已完成的目标和剩余数量 |

单个目标先看 `request`、`versions`、`locale`，再看查询或导出结果。多目标先看 `totals.statuses` 和 `totals.unstarted`，再查 `targets[]`。每个对象单独报告状态。

- 全选英雄或地图做 `--compare` 时，名单不同会返回 `target_changes`。仅当前有的目标标为 `skipped`，只为两边共有的目标统计音频和事件变化。显式 `--target` 只核对指定目标。
- `positions` 统计音频引用条目数，`multiple_sources` 统计出现在多个容器来源中的媒体 ID 数（因此 `positions` 可能大于唯一 ID 数）。
- `batch.completed`、`written`、`reused`、`unavailable` 分别记录完成、新写、复用和不可用数量。导出按输出文件计，入库按引用条目计，`written_bytes` 只计新写入的音频字节。
- `unresolved` 表示查询仍有未决缺口。审计和入库还会报告 `relations`、`relation_issues` 和 `missing_media`；批量导出逐项失败见 `export_errors`。
- 限定 `--category` 或按 `--event` 选择部分候选时，找不到位置的播放引用仍会保留。单目标审计摘要的 `relations.missing_media` 统计受影响的事件声明数。比较时对应事件计入 `event_counts.unverified`，即使原件全部相同也会返回 `3`。
- `query_wad_bytes` 和 `wad_bytes` 为查询阶段和请求结束时累计向 WAD 请求的字节数。`query_ms`、`pcm.ready_ms` 和 `total_ms` 都从应用开始执行时起算，不能直接相加；多目标的单项目耗时见 `targets[].ms`。

### 实例：为什么审计返回 3

上面的三目标审计在国服 16.24.8476386、`zh_CN` 返回了以下结果。三个目标都执行完毕，`totals.unstarted` 为 0。

| 目标 | 状态 | 媒体位置 | 多来源 ID | 未完整解析的事件 | 缺少音频的事件 |
| --- | --- | ---: | ---: | ---: | ---: |
| `Kayle:*` | `partial` | 1,281 | 1 | 0 | 0 |
| `Yasuo:0` | `ok` | 221 | 0 | 0 | 0 |
| `map:11` | `partial` | 5,179 | 303 | 304 | 15 |

凯尔有一个 ID 对应多个位置，单选时需要指定来源。地图 11 有些事件没能完整解析，还有些找不到对应的音频。三个目标的 `unavailable` 都是 0。要看具体事件，去掉 `--summary` 后重新运行 `--audit`。

参数定义见[命令行入口](../../lol_audio_unpack/__main__.py)，组合限制和默认值见[请求校验](../../lol_audio_unpack/app/request.py)。
