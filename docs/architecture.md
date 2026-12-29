# 查找、解包与应用架构

[文档目录](README.md) · [跟着查一条语音](cli-package.md) · [V3 与 V4 实测](v3-v4.md)

“亚索大招”是一条搜索线索。游戏文件里能直接查的是皮肤声明、原始事件名、事件哈希和媒体位置。V4 把这些线索逐步连起来，让一次请求可以停在用户需要的地方。

~~~text
命令行参数 ──────────────┐
Python 脚本 ─────────────┴─ Request → prepare → run / execute
                                            │
                       ┌────────────────────┴───────────────────┐
                       │                                        │
                 游戏客户端                                  离线媒体库
              本地名单 → 对象和语言                         版本、目标、范围
                       ↓                                        ↓
              WAD 目录 → BIN 声明 ──→ 原始事件列表         已保存的声明和位置
                       │                                        │
          ┌────────────┴───────────┐                            │
      按事件查                直接查媒体                        │
      BNK 的播放引用               │                            │
          └────────────┬───────────┘                            │
                   BNK / WPK 目录                               │
                       └────────────────────┬───────────────────┘
                                      ID 和来源位置
                                            ↓
                                 读取原件 → 按需解码或保存
~~~

图中是常规游戏内音频的路径。大厅另由 [lobby.py](../lol_audio_unpack/lookup/lobby.py) 在当前来源的客户端资料中按英雄和用途定位 OGG。下面沿一条真实请求看各层掌握哪些信息。

[命令行](../lol_audio_unpack/cli_cdn.py)和本机工作台均可从 Riot CDN 按需读取。GAME 提供对局声音和可选配音，配套的 LCU 提供英雄与皮肤资料、图片及大厅声音。两份清单分别映射到只读的 `Game/` 和 `Plugins/` 目录，按 WAD 所需区间读取分片。查找、试听、归档和导出继续沿用上图的游戏来源流程。用户主动查询在线版本、检测或使用清单时才访问 Riot。详见[会话和读取范围](../PROJECT_DESIGN.md#riot-cdn-清单)。

## 谁负责哪一步

| 层次 | 主要入口 | 负责的判断 |
| --- | --- | --- |
| 命令行 | [`__main__.py`](../lol_audio_unpack/__main__.py) · [`cli_syntax.py`](../lol_audio_unpack/cli_syntax.py) · [`cli_actions.py`](../lol_audio_unpack/cli_actions.py) · [`cli_output.py`](../lol_audio_unpack/cli_output.py) | 识别新命令与[旧路径式](../lol_audio_unpack/cli_legacy.py)，校验参数、绑定来源、输出结果和退出码 |
| 本机工作台 | [独立页面与 v1 契约](https://github.com/Virace/lol-audio-unpack-workbench) · [本机服务](../lol_audio_unpack/web/__main__.py) · [操作分发](../lol_audio_unpack/web/routes.py) | 页面负责搜索、选择与播放控制，LAU 核实来源、执行任务并保存结果 |
| 说明与错误 | [`messages.py`](../lol_audio_unpack/messages.py) · [`i18n`](../lol_audio_unpack/i18n) | 以稳定错误码和允许公开的参数生成当前请求语言的说明，后台任务与不同页面分别确定语言 |
| 应用层 | [`request.py`](../lol_audio_unpack/app/request.py) · [`run.py`](../lol_audio_unpack/app/run.py) · [`tasks.py`](../lol_audio_unpack/app/tasks.py) | 校验冲突、补全默认值、分发来源、合并目标、组织交付和失败处理 |
| 资源查找 | [`query.py`](../lol_audio_unpack/lookup/query.py) · [`resources.py`](../lol_audio_unpack/lookup/resources.py) | 限定资源包，得到候选位置和延迟读取方法，核对来源身份 |
| 事件分类与技能检索 | [`labels.py`](../lol_audio_unpack/lookup/labels.py) · [`search.py`](../lol_audio_unpack/lookup/search.py) · [`interactions.py`](../lol_audio_unpack/web/interactions.py) | `lol-audio-event-semantics` 识别原名中的动作、技能段和关联对象候选。LAU 核对本版英雄和皮肤，保留云顶地图的原有分类与分组 |
| 格式与解码 | `league-tools` · `pyvgmstream` | 前者读取游戏格式与 Wwise 对象关系，后者把选中原件解码为 PCM |
| 保存和核对 | [`automatic.py`](../lol_audio_unpack/app/automatic.py) · [`collection.py`](../lol_audio_unpack/app/collection.py) · [`comparison.py`](../lol_audio_unpack/app/comparison.py) · [`library.py`](../lol_audio_unpack/app/library.py) | 分别管理增量记录、`collect` 保存的版本、版本核对、共享原件及版本目录 |
| 播放与导出 | [`delivery.py`](../lol_audio_unpack/app/delivery.py) · [`layout.py`](../lol_audio_unpack/app/layout.py) · [`export.py`](../lol_audio_unpack/app/export.py) | 单条解码和播放、导出目录与文件名规则、批量写出和已有成品核对复用 |

子命令和纯参数写法经过同一套检查。终端和工作台通过 [`preferences.py`](../lol_audio_unpack/app/preferences.py) 读取共享设置，显式参数只对本次生效。工作台的[启动预选](../lol_audio_unpack/web/preselection.py)由每个窗口独立接受，后续可以在页面中切换来源。

[Python 调用](api/python_api.md)直接从应用层进入。`prepare` 复制请求后补全默认选择，`run` 组织执行，`execute` 为单个目标管理打开的资源。下层查找逻辑无需解析命令行，也不负责决定输出到哪个目录。

## 工作台如何取得声音

工作台仓库维护页面和业务 API。LAU 的便携包包含一份[已校验的离线页面](development.md#安装工作台页面)。启动时，浏览器从同一回环地址读取页面，调用 `POST /api/describe` 核对接口版本、能力和资源修订，再通过 `POST /api/resources` 取得对应的检索词、分类和错误说明。词表由 LAU 提供，页面更新与服务发版可以分开。仅启动 API 可用 `lau web --headless`，仍保留回环和同源校验。

1. 用户选择来源、音频语言和皮肤。页面请求目录时保留范围与凭据，按 `[id, source]` 关联事件和声音。同号的不同来源要分别展示，不能只用编号还原选择。
2. 试听时，本机适配器提交范围、目录凭据和所选位置，取得临时播放标识。浏览器通过 `GET /preview/{key}` 读取 WAV，用 HTTP Range 跳到指定位置。切换条目后释放旧标识。
3. 导出沿用选择时的位置，重新校验原件和输出参数。无需先试听，循环区间、倍速和音量都不改变成品。任务提交后由本机服务持有，页面断线重连时先查任务和历史，避免重复写入。

接入其他实现时，提供方声明支持的操作。只提供基础检索、播放和单条交付的实现，无需模拟本机配置目录、媒体库或批量任务。浏览器将文件交给下载管理器，仅表示下载已发起。目录写入看逐项结果，任务交付看最终状态。

## 搜索为什么可以停在事件名

以国服 16.24、`zh_CN`、亚索 0 号皮肤为例。

1. [英雄名单](../lol_audio_unpack/lookup/catalog.py)从本地 `rcp-be-lol-game-data` 读取英雄摘要，核对基础资源包，把“亚索”和编号 `157` 对应到 `Yasuo`。查皮肤和技能时读取英雄详情。列出经典模式英雄时也会读详情，核对它与普通英雄共用的资源包。全选沿用这份名单，按各自的内部名处理。若已知常规英雄内部名和准确事件，单皮肤查询可以跳过名单。
2. `discover` 定位 `Yasuo.wad.client` 和 `Yasuo.zh_CN.wad.client`。格式库在 WAD 目录中按路径哈希二分查找 `data/characters/yasuo/skins/skin0.bin`，无需先生成全客户端的持久索引。地图的查找范围还包含 Common。
3. [读取 BIN](../lol_audio_unpack/lookup/ownership.py) 得到分类、事件原名和哈希、对应声音库路径。`--events` 在此处按原名筛选。[技能查找](../lol_audio_unpack/lookup/search.py)用[通用词表](../lol_audio_unpack/lookup/skill_terms.json)把“大招”和 `ultimate` 对应到 R，也会匹配当前资料中的“狂风绝息斩”，再检查原名中的动作、主体和技能段。

例如 `Play_vo_Yasuo_YasuoR_cast3D` 的 `evidence` 包含 `Play`、`vo`、`Yasuo` 和 `YasuoR`。同一次搜索也会找到 `Stop_sfx_…`。要看每个事件能播放哪些录音，再用 `--event` 查询。

## 一个事件怎样找到三段声音

传入 `--event Play_vo_Yasuo_YasuoR_cast3D` 后，[EventIndex](../lol_audio_unpack/lookup/events.py) 在声明对应的事件 BNK 中按哈希查找。BNK 的 HIRC 区记录事件、动作和声音对象之间的引用。这个样本的路径如下。

~~~text
事件 1294425758
  └─ 播放动作 911390100
       └─ 目标 1064628579
            ├─ 声音对象 108449362 → 媒体 2132191535
            ├─ 声音对象 773576017 → 媒体 1578307795
            └─ 声音对象 917033320 → 媒体 1773897622
~~~

这些数字各有用途：查声明用原始事件名，选具体音频用最右侧的媒体 ID。三个候选都是该事件关联的音频，实际对局最终播放哪一条还取决于游戏内状态或随机规则。

- `league-tools` 的 `resolve_playback` 同时判断原始动作和播放分支。混合动作保留完整的 `resolution`，另用 `play_resolution` 给出播放分支。已支持的同库 `PlayEvent` 会继续追踪，纯停止动作不产生播放候选。
- 事件图只沿有依据的跨库动作查找。独立声明的事件库和音频库还要核对 Sound 引用与媒体目录。事件图给出媒体编号后，英雄的主 WAD 和当前配音 WAD 可以共同提供文件。先用原声明和配套库，再查同一皮肤的其他分类，最后只为未命中的编号查同英雄其他皮肤。补查遇到同号副本，需要核对完整内容。内容不同就保留缺口。
- 事件指向的音频缺失时，入库和审计结果会列出 `missing_media`。按分类缩小范围或只保存精确事件的部分候选时，保留在查询范围内未能定位的引用。解析不出播放关系时，查看 `relation_issues`。

## 解包实际读取什么

`--media` 先列出声明中的音频。浏览英雄时，如果源编号都在所选目录内，就可以等到需要事件关系时再逐条解析。缺少编号时，先核对哪些事件真正引用它，按需补齐位置。`--event` 只查播放候选的编号。单皮肤入口在需要其他皮肤时用该英雄的 BIN 路径查 WAD 目录，无需额外安装大厅资料。

WPK 自带文件目录。按事件查找时，`WPK.find_media` 只展开指定 ID 的记录，同号的多个位置都会保留。带内嵌媒体的 BNK 用 DIDX 记录位置，DATA 存放字节。查到位置后，`Clip` 先保留来源、长度、偏移和读取方法。单条操作通过 `select` 唯一确定位置，`Clip.read()` 才取出完整原件并校验长度。**只要原件就可以在解码前结束。**

对于这条语音，媒体 `1578307795` 位于 `Yasuo_Base_VO_audio.wpk`，长度 16,074 字节。中文资源包内部路径仍含 `VO/en_US`，判断语言要看实际选中的 WAD。解码时 `pyvgmstream` 从内存打开原件，先取至多 4,096 帧。完整 WAV 通过 `stream.write_wav(..., first_block=block)` 复用首块，沿同一条流读到结尾，并核对总帧数。

按需读取有几个边界。

- WAD 未压缩条目可以按范围读，分块压缩条目按块处理，某些压缩条目需要整条解压。旧版 Wwise 125 的换行错位可能要求扫描整个 DATA。无法唯一恢复时保留 `recovery_issue`。
- 多皮肤或归属核对会读同一英雄的其他皮肤声明。相同声明成组处理，共用媒体目录，保留各组皮肤范围。读取其他皮肤的声明不会把它的独有音频加入输出。
- 文件在查询期间可能被替换。`Client.check()` 复核文件身份、大小和修改时间等信息。请求结束后关闭媒体目录和 WAD，下一次 CLI 调用重新确定来源。

## 保存和复用

界面语言与音频包分开处理。工作台预览和写入都用 [`layout.py`](../lol_audio_unpack/app/layout.py) 计算路径。提交后命名语言及同号来源的区分依据随任务保留。重试和重跑按原选择核实成品。命名语言不参与媒体库版本、位置身份和解码缓存。详见[导出路径示例](audio-and-output.md#导出路径使用哪种语言)。

批量入库与核对按来源和偏移排列位置，由请求线程顺序读 WAD。多目标任务合并同一英雄的选择，逐目标处理，分别汇报成功和失败。单个目标内的[独立文件任务](../lol_audio_unpack/app/file_jobs.py)分组处理，每组至多 48 项或 32 MiB 原始输入，超限单条单独处理。写入和增量库回读最多 12 路。核对版本时，读取当前客户端的同时最多用 4 路核实旧库，每路依次回读一个原件的完整内容。当前侧的进度不代表两侧已核对完，缺件和损坏按原位置报告。内存还包含解析数据、解码器、结果及可能超限的单条输入。

请求线程按顺序登记成功的原件、汇总交付结果和发送进度。命令行和工作台合并重复内容时，先完成的线程不能抢占应由更早位置使用的文件名。独立导出的 WAV 各自打开解码器，合并时按顺序核对解码后的成品。取消或出错时等在途文件收尾，重跑时按保存的来源和当前文件状态核实可复用内容。[性能基准](performance.md)分别记录这些路径的耗时和产物。

新命令和工作台按原件类型规划目录导出。WEM 可转换为 WAV，大厅 OGG 只保留一份原件。单条另存 WAV、旧路径式和历史任务按原请求处理。

批量导出先查[已有成品记录](../lol_audio_unpack/app/export_cache.py)，仅核对本次计划的路径。来源和原件登记、文件身份及实际输出格式都吻合时，可以复用成品，避免再次读取音频正文或解码。记录缺失或文件身份变化时，按需核实摘要和内容。缓存不含音频，也不代替媒体库的原件校验。

命令行和工作台按剩余需要转码的 WEM 数量决定是否启用[解码进程池](../lol_audio_unpack/app/file_jobs.py)。单个目标首次达到 512 份时启动进程池，512 到 1,023 份最多用 4 个进程，更多时最多用 8 个。至少留一个逻辑处理器给主进程，后续目标复用同一进程池。可用逻辑处理器不足三个时不启用进程池。本地批量同时包含 OGG 时，其余 WEM 仍可并行转换。工作台勾选导出按实际提交的目标组计算，已复用成品不占名额。Riot CDN、试听以及直接调用 Python API 都在当前进程内解码。

命令行和工作台共用 [`Products`](../lol_audio_unpack/app/products.py) 写入成品。解码子进程只接收 WEM 内容和解码选项，不接触输出路径。PCM 在 2 MiB 以内时，子进程回传完整 WAV 和摘要，超出时由请求端分块解码写入。每组待合并的 PCM 至多 96 MiB，另计原件、进程和传输缓冲。主进程核对来源，按请求顺序决定名称和写入位置。工作台自动命名遇到不同内容时按规则避让，手填名称和命令行目录导出遇到冲突时报错。

同一个库把原始内容和来源记录分开保存。原件按 SHA-256 分目录，已有目标还要比较完整内容。两个 ID 可以共用相同的原件，同一个 ID 也可以有多个不同的来源和内容。写库时同组内指向同一份原件的位置依次处理，避免首次发布和并发回读相撞，每个位置仍单独核实和登记。

| 写入路径 | 怎样再次找到这条声音 |
| --- | --- |
| 日常增量保存（`auto-*`） | 原件写入后，自动版本目录的 `media.sqlite3` 登记目标、来源位置和对应的事件关系 |
| `collect` 保存的版本 | 版本目录的 `targets.json` 记录范围，每个目标先写 `selection.json`，原件全部落盘后写入 `collection.json` |
| 离线读取（`--library` / 工作台媒体库） | 按版本和目标还原清单，根据已保存的关系筛选条目；读取原件时核对长度与 SHA-256 摘要 |

[清单](../lol_audio_unpack/app/manifest.py)只记录选中的位置。任务中断后可以重跑，已保存的英雄和地图仍可单独读取。游戏更新后，用 [`compare` 查看变化](audio-and-output.md#核对更新和恢复任务)。
