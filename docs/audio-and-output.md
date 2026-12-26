# 媒体库、导出文件与版本

[文档目录](README.md) · [CLI 参数](api/cli_api.md) · [存储实现](architecture.md#保存和复用) · [English](en/audio-and-output.md)

想把声音放进剪辑软件，用 `--wav` 或 `--export --format wav`。想在游戏更新以后重新取回原始音频，保留媒体库。还想知道同一批声音在两个版本之间变了什么，就先用 `--collect` 保存当前版本。

## 如何处理 V3 输出目录

**给 V4 选一个新目录，直接从游戏客户端重建媒体库。**

只想听几条，直接搜就行，收藏或导出时会把原件存进新库。想整批保存，在工作台选「批量处理 → 批量入库」。国服 16.24 的[开发版实测](performance-comparison.md#三种配置实测)中，命令行用 `--collect` 保存常规英雄全部皮肤和本地地图的原件约需 2 分钟。

**确认新库里有你需要的声音后，就可以删除不再使用的 V3 输出。** 先留好正在剪辑的 WAV、自己改过的文件，以及当前客户端已经没有的旧版声音。剪辑工程还在引用旧路径时，先在工程里重新关联文件，或保留原路径。

## 哪些操作会写文件

| 从客户端发起的请求 | 保留原件 | 额外输出 |
| --- | --- | --- |
| 只查名字、候选、媒体目录或单独用 `--pcm` | 否 | 终端结果 |
| `--audit`、`--compare` | 否 | 审计或核对结果 |
| `--play` | 增量保存 | 同步播放 |
| `--wem`、`--wav`、`--export` | 增量保存 | 所选原件或 WAV |
| `--collect 库根` | 保存到指定库 | 固定范围、版本和目标清单 |

日常试听、收藏与导出会自动向媒体库的增量记录（`versions/auto-*`）补齐使用过的原件（单目标结果的 `originals.version` 指向该目录）；`--collect` 则按指定范围建立完整的版本快照，专供跨版本 `--compare` 对比和批量归档。原件可能已入库而后续转码或导出失败，可分别查看 `originals`、`error`、`export_errors` 和 `batch`。`--offline` 只读取已入库的内容，无法补齐之前没保存过的音频。

## 同一份音频在不同系统上导出

工作台和命令行默认导出 PCM16 WAV。对单声道或立体声的 Wwise Vorbis WEM，使用相同原件和采样格式时，Windows x64 和 Linux x86_64 已实测得到逐字节相同的 WAV。选 `auto` 时，这类音频会输出 Float32。其他编码、多声道和 macOS arm64 尚未做同等验证。

V4 使用 `wwise-vorbis-v1` 规则处理这类音频。pyvgmstream 0.2.0 和 0.3.0 沿用同一规则。与 V3 相比，整数采样的取整方式可能不同。以前导出的 WAV 仍能播放和剪辑。需要逐字节对比时，请用 V4 从同一份原件重新导出到新目录。

## 导出路径使用哪种语言

工作台按**提交时的界面语言**生成通用标签。英雄、地图、皮肤等名称由**导出名称语言**决定，默认跟随界面，另可选配音对应的原名。游戏音频包决定录音和地区码目录。以国服亚索原皮肤的一条语音为例，保留目录、按类型分组且不加版本号时，路径从 `exports/` 算起如下（媒体 ID 可能随版本或音频语言变化）。

| 界面 | 导出名称 | 相对路径 |
| --- | --- | --- |
| 简体中文 | 简体中文 | `zh_CN/亚索/原皮肤/VO/R 技能 · Play_vo_Yasuo_YasuoR_cast3D - 1578307795.wav` |
| English | English | `zh_CN/Yasuo/Base Skin/VO/R Ability · Play_vo_Yasuo_YasuoR_cast3D - 1578307795.wav` |
| English | 简体中文 | `zh_CN/亚索/Base Skin/VO/R Ability · Play_vo_Yasuo_YasuoR_cast3D - 1578307795.wav` |

手填文件名、原始事件名、媒体编号、同号区分后缀和扩展名都不翻译。命令行的默认导出按[提示语言](api/cli_api.md#提示语言)自动命名，显式指定导出目录时仍按编号命名。脚本可用 `LAU_CLI_LANG` 固定语言。

一个英雄语音事件也可能用到音效。按事件查找时会在英雄主包和所选配音包里一起找。按类型导出时，语音仍在 `VO`，音效仍在 `SFX`。已有离线库只显示当时保存的关联，需要新关联时可从客户端用 `--collect` 和新 `--snapshot` 另存清单。

有些事件使用 Wwise 静音插件。这些静音分支没有对应的音频文件，审计时不计入缺失。事件里其他分支引用的声音仍可试听和导出。

切换语言不会移动文件或改写媒体库。新导出如果走到另一条路径，可能多保存一份成品。原件仍按内容复用。工作台重试和从记录重新执行时沿用原任务的命名语言。

## 保存当前版本的音频

下面只保存一条事件的全部候选，适合先试通流程。用自己的客户端路径替换示例，选择有写权限的库目录。首次使用新目录或空目录，父目录需存在。

~~~powershell
$client = 'D:\Games\League of Legends'
$voice = @($client, 'Yasuo', '--locale', 'zh_CN', '--event', 'Play_vo_Yasuo_YasuoR_cast3D')
$library = '.\VoiceLibrary'
$saved = uv run --locked lau @voice --collect $library | ConvertFrom-Json
$saved | Select-Object status, version_dir, collection, batch, relations, error
~~~

记下 `version_dir` 和 `collection`。前者标识这次版本和选择，后者指向已经完成的单个目标。多目标任务从 `targets[].collection` 取各自的目录。遇到 `partial` 时先看缺口，再决定如何使用已保存部分。

下面两条命令直接读取刚保存的音频。即使没有设置默认存储位置，也能指定目录导出 WAV。

~~~powershell
if (-not $saved.collection) { throw '该目标还没有可用的完整清单' }
uv run --locked lau $saved.collection --offline --events
uv run --locked lau $saved.collection --offline --export .\VoiceWav --format wav
~~~

想保存整套声音，可以换用更大的范围。全量处理会占用较多空间，先用审计查看本地的对象和位置数。

~~~powershell
$all = @($client, '--locale', 'zh_CN', '--all-champions', '--all-maps')
uv run --locked lau @all --audit --summary
uv run --locked lau @all --collect .\FullLibrary --summary --progress
~~~

当前源码的 `--all-champions` 会保存 `--champions` 列出的全部英雄，包括本版资料能核实的经典模式英雄。每个模式按自己的名单保存全部皮肤、阶段和炫彩。`--all-maps` 另选 Common 和本地编号地图。需要大厅选用、禁用语音和选人音效时，加上 `--lobby`，以后比较也带上它。

只想保存一种模式时，用内部名或编号指定目标。例如，下面只保存经典模式孙悟空的全部皮肤。普通模式用 `MonkeyKing:*`。

~~~powershell
uv run --locked lau $client --locale zh_CN --target 'Jade_Wukong:*' --collect .\ClassicLibrary --summary
~~~

`--target` 不能与 `--all-champions` 或 `--all-maps` 合用。只想保存几款皮肤可以使用 `--target Kayle:66 --target Kayle:67 --target Yasuo:0`。

## 离线选择

- 库内只有一个版本目录（无论是 `--collect` 保存的版本还是日常自动记录）时，可直接传库根目录；有多个版本时，请直接传对应的版本目录。多目标版本还需指定英雄内部名或 `--map`。
- 在已保存范围内可以按 `--skin`、`--events`、`--event` 或 `--media` 查找。离线 `--search` 可用“大招”、`ultimate` 或技能槽，不会回查游戏目录补足本地技能名。
- 不再传 `--locale`、`--category`、`--lobby`、`--ownership` 或 `--all-skins`。缺少已确认的事件关系时可直接查 `--media`。

例如上面的全量库只有一个版本时，可以运行以下命令。

~~~powershell
uv run --locked lau .\FullLibrary Yasuo --offline --skin 0 --search 大招
uv run --locked lau .\FullLibrary --map 11 --offline --media
~~~

## 核对更新和恢复任务

游戏更新后，用**相同的查询和选择**对比新旧版本。沿用前面的 `$voice` 和 `$saved`，或把 `$saved.version_dir` 换成上次记录的目录。

~~~powershell
if (-not $saved.version_dir) { throw '请先指定上次保存的版本目录' }
$diff = uv run --locked lau @voice --compare $saved.version_dir --changes-only | ConvertFrom-Json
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

`same` 和 `changed` 表示核实后内容相同或发生变化；`new` 和 `previous_only` 表示只在当前客户端或旧版记录其中一侧出现（内部容器路径改名也可能产生一对新增与旧版独有记录）；`unverified` 表示缺少足够依据完成核实。即使音频文件相同，关联的事件仍可能变动或待核实；若原本的事件名在新版本中已被移除，按该事件名精确查询会报错。需要长期追踪事件增删时，建议事先用 `--media` 配合 `--collect` 保存整款皮肤或整位英雄的音频。

`--compare` 只读不改写旧版文件。若要将新版音频也存入同一个媒体库，用相同范围再次执行 `--collect` 即可（相同原件自动共用）。任务中途打断后用原命令重跑，程序会核对已有内容并补齐剩余部分。

若在同一游戏版本重新入库时提示拒绝覆盖，或要保留热修前后的记录，用 `--snapshot` 另存一份清单，已有原件会复用。

快照名称限 1 至 64 个小写字母、数字、下划线或短横线，且以字母或数字开头；已有同名快照且内容冲突时会拒绝覆盖。

~~~powershell
uv run --locked lau @voice --collect $library --snapshot patch2
uv run --locked lau $library Yasuo --offline --snapshot patch2 --events
uv run --locked lau @voice --compare $library --snapshot patch2
~~~

## 在工作台添加客户端

在工作台选择游戏目录，输入或粘贴客户端的完整本机路径。填到 `Game` 子目录时，工作台会核实布局并回填客户端根目录。识别结果会出现在客户端列表中，显示区服、版本和已安装的音频语言。

选好语言后，首次点“进入工作台”，以后点“应用切换”。保存成功后就可以从列表切回，重启后也能用。每个目录记住上次确认的语言，版本和可用语言会重新检查。取消不会添加目录。磁盘没挂载时，暂时不可用的目录会隐藏，恢复后重新打开列表即可。

Windows 和 macOS 可用系统选择器或手填（macOS 选择器可直接选择 `League of Legends.app` 应用包）。Linux 点“输入其他目录…”添加路径，存储、另存和重跑同样可以手填。路径以运行 `lau-web` 的系统为准，例如服务运行在 WSL 时，D 盘上的目录通常写作 `/mnt/d/Games/League of Legends`。Linux 工作台不调用桌面文件管理器。

## 存储位置和备份

从源码运行且没有配置存储位置时，默认使用仓库根下的 `output`（便携包为程序目录旁的 `output`）。当前源码构建的便携包拒绝向系统卷和用户个人目录写入，包括 `LAU_CONFIG_DIR`、`--collect`、`--export`、`--wem` 和 `--wav` 指定的位置。只读客户端和离线输入库可以留在原处。从客户端直接 `--export` 到指定目录时，只是改变了导出文件的保存位置，后台仍需向默认媒体库登记原始音频。仅使用 CLI 时可按上文先用 `--collect` 指定新目录建库，再用 `--offline` 导出。

~~~text
output/
├── library/
│   ├── library.json          库标记
│   ├── objects/              共享的原始 WEM 和大厅 OGG
│   └── versions/             自动保存的记录、手动保存的版本和快照
└── exports/                  省略 --export 的目录参数时使用
~~~

显式传给 `--collect` 的是库根，`library.json` 直接出现在该目录。备份时等写入结束，复制整个库。只保留清单无法听到声音，只保留 `objects` 会失去对应的版本和关系。

独立文件可以另行整理。单条指定路径不覆盖已有文件，批量导出可复用核对一致的成品。不要原地编辑共享原件或通过 `--hardlink` 导出的硬链接。

“打开已有媒体库”只切换引用。在设置里更改存储位置会迁移已有媒体库，已导出的文件留在原处。工作台会先预览新位置，保存时再创建目录或迁移。

源码环境的目录偏好和已确认的客户端保存在 `config/v4-output.json`。可在启动前设置 `LAU_CONFIG_DIR` 指向完整、可写的本机配置目录，不能放在媒体库内。这个变量只选择配置目录。路径规则见 [paths.py](../lol_audio_unpack/app/paths.py)。
