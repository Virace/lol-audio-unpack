# 媒体库、导出文件与版本

[文档目录](README.md) · [CLI 参数](api/cli_api.md) · [存储实现](architecture.md#保存和复用) · [English](en/audio-and-output.md)

单条另存 WAV 用 `--wav 文件名.wav`，整批把 WEM 转为 WAV 用 `export --format wav`。想在游戏更新以后重新取回原始音频，保留媒体库。还想知道同一批声音在两个版本之间变了什么，就先用 `collect` 保存当前版本。

## 如何处理 V3 输出目录

**给 V4 选一个新目录，直接从游戏客户端重建媒体库。**

只想听几条，直接搜就行，收藏或导出时会把原件存进新库。想整批保存，在工作台选「批量处理 → 仅保存到媒体库」（旧版叫“批量入库”）。国服 16.24 的[开发版实测](performance-comparison.md#三种配置实测)中，命令行用 `--collect` 保存常规英雄全部皮肤和本地地图的原件约需 2 分钟。

**确认新库里有你需要的声音后，就可以删除不再使用的 V3 输出。** 先留好正在剪辑的 WAV、自己改过的文件，以及当前客户端已经没有的旧版声音。剪辑工程还在引用旧路径时，先在工程里重新关联文件，或保留原路径。

## 哪些操作会写文件

| 命令行操作 | 保存原件 | 其他结果 |
| --- | --- | --- |
| 查名字、事件、媒体，或单独用 `--pcm` | 否 | 终端结果 |
| `audit`、`compare` | 否 | 审计或核对结果 |
| `--play` | 增量保存 | 同步播放 |
| `--wem`、`--wav`、`export` | 增量保存 | 独立原件或 WAV |
| `collect --to 库根` | 保存到指定库 | 固定范围、版本和目标清单 |

从游戏或 CDN 试听、另存和导出会把用到的原件补进媒体库的 `versions/auto-*`。单目标 JSON 的 `originals.version` 指向该目录。工作台收藏也保存原件，试听是否保存取决于[自动保存设置](workbench.md#媒体库与收藏)。只有本地游戏的 `collect` 才按指定范围建立用于 `compare` 的固定快照。

转码或写文件失败时，原件可能已入库。可分别查看 `originals`、`error`、`export_errors` 和 `batch`。`--library` 只读取已保存的内容。

## 同一份音频在不同系统上导出

已保存的格式优先。没有偏好时，连接新版服务的本机工作台先选 WAV，命令行默认保留原件。目录导出的 `wav` 把 WEM 转成 WAV，`both` 同时保留两种文件。大厅 OGG 在这两种模式下仍只导出一份原件。要把一条 OGG 转成 WAV，选定[完整位置](api/cli_api.md#同号媒体)后用 `--wav 文件名.wav`。

转 WAV 时默认使用 PCM16。对单声道或立体声的 Wwise Vorbis WEM，使用相同原件和采样格式时，Windows x64 和 Linux x86_64 已实测得到逐字节相同的 WAV。选 `auto` 时，这类音频会输出 Float32。其他编码、多声道和 macOS arm64 尚未做同等验证。

V4 使用 `wwise-vorbis-v1` 规则处理这类音频。pyvgmstream 0.2.0 和 0.3.0 沿用同一规则。与 V3 相比，整数采样的取整方式可能不同。以前导出的 WAV 仍能播放和剪辑。需要逐字节对比时，请用 V4 从同一份原件重新导出到新目录。

## 导出路径使用哪种语言

工作台按**提交时的界面语言**生成通用标签。英雄、地图、皮肤等名称由**导出名称语言**决定，默认跟随界面，另可选配音对应的原名。游戏音频包决定录音和地区码目录。以国服亚索原皮肤的一条语音为例，保留目录、按类型分组且不加版本号时，路径从 `exports/` 算起如下（媒体 ID 可能随版本或音频语言变化）。

| 界面 | 导出名称 | 相对路径 |
| --- | --- | --- |
| 简体中文 | 简体中文 | `zh_CN/亚索/原皮肤/VO/R 技能 · Play_vo_Yasuo_YasuoR_cast3D - 1578307795.wav` |
| English | English | `zh_CN/Yasuo/Base Skin/VO/R Ability · Play_vo_Yasuo_YasuoR_cast3D - 1578307795.wav` |
| English | 简体中文 | `zh_CN/亚索/Base Skin/VO/R Ability · Play_vo_Yasuo_YasuoR_cast3D - 1578307795.wav` |

手填文件名、原始事件名、媒体编号、同号区分后缀和扩展名都不翻译。新命令按[提示语言](api/cli_api.md#提示语言)自动命名，显式指定导出目录时沿用同一规则。脚本可用 `LAU_CLI_LANG` 固定语言。

一个英雄语音事件也可能用到音效。按事件查找时会在英雄主包和所选配音包里一起找。按类型导出时，语音仍在 `VO`，音效仍在 `SFX`。已有离线库只显示当时保存的关联，需要新关联时可从客户端用 `collect` 和新 `--snapshot` 另存清单。

有些事件使用 Wwise 静音插件。这些静音分支没有对应的音频文件，审计时不计入缺失。事件里其他分支引用的声音仍可试听和导出。

切换语言不会移动文件或改写媒体库。新导出如果走到另一条路径，可能多保存一份成品。原件仍按内容复用。工作台重试和从记录重新执行时沿用原任务的命名语言。

## 保存当前版本的音频

下面用当前源码只保存亚索原皮一条事件的全部候选。使用新便携包时，把 `uv run --locked lau` 换成 `.\lau.exe`。用自己的客户端路径替换示例，选择有写权限的库目录。首次使用新目录或空目录，父目录需存在。

~~~powershell
$client = 'D:\Games\League of Legends'
$voice = @('Yasuo', '--game', $client, '--locale', 'zh_CN', '--skin', '0', '--event', 'Play_vo_Yasuo_YasuoR_cast3D')
$library = '.\VoiceLibrary'
$saved = uv run --locked lau collect @voice --to $library --json | ConvertFrom-Json
$saved | Select-Object status, version_dir, collection, batch, relations, error
~~~

记下 `version_dir` 和 `collection`。前者标识这次版本和选择，后者指向已经完成的单个目标。多目标任务从 `targets[].collection` 取各自的目录。遇到 `partial` 时先看缺口，再决定如何使用已保存部分。

下面两条命令直接读取刚保存的音频。即使没有设置默认存储位置，也能指定目录导出 WAV。

~~~powershell
if (-not $saved.collection) { throw '该目标还没有可用的完整清单' }
uv run --locked lau list events --library $saved.collection
uv run --locked lau export --library $saved.collection --output .\VoiceWav --format wav
~~~

想保存整套声音，可以换用更大的范围。全量处理会占用较多空间，先用审计查看本地的对象和位置数。

~~~powershell
$all = @('--game', $client, '--locale', 'zh_CN', '--all')
uv run --locked lau audit @all --summary
uv run --locked lau collect @all --to .\FullLibrary --json --summary --progress
~~~

`--all` 相当于 `--all-champions --all-maps`，包括普通和已核实的经典模式英雄、各款皮肤和阶段、炫彩、大厅声音，以及 Common 和编号地图。每个模式单独保存。

只选一种模式，用内部名或编号指定目标。例如下面保存经典模式孙悟空，普通模式用 `MonkeyKing`。

~~~powershell
uv run --locked lau collect --game $client --locale zh_CN --target Jade_Wukong --to .\ClassicLibrary --summary
~~~

只选几款皮肤用 `--target Kayle:66 --target Kayle:67 --target Yasuo:0`。这时不附带大厅声音。`--target` 不能与全选合用。

## 离线选择

`--library` 接受库根、版本目录或已完成的目标目录。已存入音频的 `auto-*` 也算版本。命名快照单独用 `--library 库根 --snapshot 名称` 打开。库内有多个版本时，命令会列出候选目录，脚本从 `error_params.available` 选一个传给 `--library`。同一版本有多个目标时，按候选指定英雄内部名或 `--map 编号`。只有一个目标时可以省略。

离线查询沿用已保存的配音和关系。可以按皮肤、技能键、事件和媒体筛选。`--category Lobby` 可单选已保存的大厅声音，也能与皮肤合选。只选皮肤不会带出大厅。其他原始分类、`--locale`、`--ownership`、批量目标和全选均不适用。缺少事件关系时直接用 `list media` 查看原件。

例如全量库只有一个版本时，可以运行以下命令。

~~~powershell
uv run --locked lau search Yasuo 大招 --library .\FullLibrary --skin 0
uv run --locked lau list media --library .\FullLibrary --map 11
~~~

## 核对更新和恢复任务

游戏更新后，用**相同的查询和选择**对比新旧版本。沿用前面的 `$voice` 和 `$saved`，或把 `$saved.version_dir` 换成上次记录的目录。

~~~powershell
if (-not $saved.version_dir) { throw '请先指定上次保存的版本目录' }
$diff = uv run --locked lau compare @voice --against $saved.version_dir --changes-only --json | ConvertFrom-Json
$diff | Select-Object status, content_counts, relation_counts, event_counts, error
$diff.changes
$diff.event_changes
~~~

| 要判断的变化 | 看哪些结果 |
| --- | --- |
| 原始音频变了吗 | `content_counts`、`changes[].content` 按 ID 和来源对照原件 |
| 同一位置关联的事件或皮肤变了吗 | `relation_counts`、`relations_changed` 和多皮肤下的 `skins_changed`。关系依据不全时可能为 `null` |
| 某个原始事件的动作和目标变了吗 | `event_counts`、`event_changes` 按事件名比较动作和目标 |
| 英雄或地图名单变了吗 | 全选范围内，`target_changes.previous_only` 列出旧库独有的目标，`current_only` 列出当前独有的目标。用 `--target` 点名时只核对指定目标 |

全选时，普通和经典模式分别核对。假如旧库只有 `Annie`，当前还多了 `Jade_Annie`，后者会列在 `current_only`，并在 `targets` 中标为 `skipped`。这次只比较 `Annie` 的音频和事件。名单变化会使核对结果为部分完成，旧快照保持原样。`--summary` 和 `--changes-only` 都会保留名单差异。

`same` 和 `changed` 表示核实后内容相同或发生变化；`new` 和 `previous_only` 表示只在当前客户端或旧版记录其中一侧出现（内部容器路径改名也可能产生一对新增与旧版独有记录）；`unverified` 表示缺少足够依据完成核实。即使音频文件相同，关联的事件仍可能变动或待核实；若原本的事件名在新版本中已被移除，按该事件名精确查询会报错。需要长期追踪事件增删时，建议事先用 `collect` 保存整款皮肤或整位英雄的音频。

`compare` 只读不改写旧版文件。若要将新版音频也存入同一个媒体库，用相同范围再次执行 `collect` 即可（相同原件自动共用）。旧快照若按另一种皮肤或大厅范围保存，请按提示使用[原路径写法](api/cli_api.md#旧脚本与升级)比较。

任务中断后，核对版本、配音、范围和目录，再用原命令重跑。程序会核对已有内容并补齐剩余部分。游戏已热修或默认选择已变时，同一行命令可能对应新的内容。

若在同一游戏版本重新入库时提示拒绝覆盖，或要保留热修前后的记录，用 `--snapshot` 另存一份清单，已有原件会复用。

快照名称限 1 至 64 个小写字母、数字、下划线或短横线，且以字母或数字开头；已有同名快照且内容冲突时会拒绝覆盖。

~~~powershell
uv run --locked lau collect @voice --to $library --snapshot patch2
uv run --locked lau list events Yasuo --library $library --snapshot patch2
uv run --locked lau compare @voice --against $library --snapshot patch2
~~~

## 在工作台添加客户端

在工作台选择游戏目录，输入或粘贴客户端的完整本机路径。填到 `Game` 子目录时，工作台会核实布局并回填客户端根目录。识别结果会出现在客户端列表中，显示区服、版本和已安装的音频语言。

选好语言后，首次点“进入工作台”，以后点“应用切换”。保存成功后就可以从列表切回，重启后也能用。每个目录记住上次确认的语言，版本和可用语言会重新检查。取消不会添加目录。磁盘没挂载时，暂时不可用的目录会隐藏，恢复后重新打开列表即可。

Windows 和 macOS 可用系统选择器或手填（macOS 选择器可直接选择 `League of Legends.app` 应用包）。Linux 点“输入其他目录…”添加路径，存储、另存和重跑同样可以手填。路径以运行 `lau web` 的系统为准，例如服务运行在 WSL 时，D 盘上的目录通常写作 `/mnt/d/Games/League of Legends`。Linux 工作台不调用桌面文件管理器。

## 存储位置和备份

便携包的存储位置默认是程序旁的 `output/`，源码默认用仓库根目录下的 `output/`。系统盘和个人目录都可用。`--output` 临时更换导出目录，`config set output 目录` 保存导出偏好，两者都不会移动原件库。需要单独建库时，用 `collect --to 库根` 保存本地版本，再用 `--library` 离线导出。

~~~text
output/
├── library/
│   ├── library.json          库标记
│   ├── objects/              共享的原始 WEM 和大厅 OGG
│   └── versions/             自动保存的记录、手动保存的版本和快照
└── exports/                  没有另选导出目录时使用
~~~

显式传给 `collect --to` 的是库根，`library.json` 直接出现在该目录。备份时等写入结束，复制整个库。只保留清单无法听到声音，只保留 `objects` 会失去对应的版本和关系。

独立文件可以另行整理。单条指定路径不覆盖已有文件。目录导出可复用核对一致的成品。命令行遇到同名文件内容不同，或在硬链接和独立副本之间切换时，会保留原文件并报告冲突。换个目录即可另存。不要原地编辑共享原件或通过 `--hardlink` 导出的硬链接。编辑副本后还原文件大小和修改时间可能让复用检查漏掉改动。

“打开已有媒体库”只切换引用。在设置里更改存储位置会迁移已有媒体库，已导出的文件留在原处。工作台会先预览新位置，保存时再创建目录或迁移。

终端和工作台共用 `config/settings.json`。`LAU_CONFIG_DIR` 可在启动前指定完整、可写的本机配置目录，不能放在媒体库内。升级前等现有迁移完成，再备份配置目录。首次明确保存时会合并可用的旧设置，收藏和历史仍在 `profile.sqlite3`，更新校验记录在 `v4-updates.sqlite3`。路径规则见 [paths.py](../lol_audio_unpack/app/paths.py)。
