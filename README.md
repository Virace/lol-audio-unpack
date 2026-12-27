<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="./docs/images/orbit-dark.svg">
  <img src="./docs/images/orbit-light.svg" alt="Lol Audio Unpack 图标" width="144">
</picture>

# Lol Audio Unpack

[![最新发布版本](https://img.shields.io/github/v/release/Virace/lol-audio-unpack?include_prereleases&style=flat&logo=github&label=release)](https://github.com/Virace/lol-audio-unpack/releases)
[![平台: Windows | Linux | macOS](https://img.shields.io/badge/platform-Windows_%7C_Linux_%7C_macOS-4776f4?style=flat)](#下载便携包)
[![许可证: AGPL-3.0-only](https://img.shields.io/badge/license-AGPL--3.0--only-0B7285?style=flat)](LICENSE)
[![Ask DeepWiki](https://deepwiki.com/badge.svg)](https://deepwiki.com/Virace/lol-audio-unpack)

**简体中文** · [English](./README.en.md)

<!-- project-summary -->
**Lol Audio Unpack V4** 能从本地客户端或离线媒体库查找、试听和导出语音、音效与音乐。听一条语音无需先解包。在四位英雄的批量导出和转码实测中，V4 的处理速度约为 V3 的 **6.8 倍**。
<!-- /project-summary -->

</div>

![本机声音工作台（海克斯主题）：按英雄与技能查找、流式试听并导出音频](./docs/images/workbench-hextech.png)

## 目录

- [下载便携包](#下载便携包)
- [快速使用](#快速使用)
  - [本机声音工作台](#本机声音工作台)
  - [命令行](#命令行)
- [V3 与 V4 对比](#v3-与-v4-对比)
  - [功能与体验](#功能与体验)
  - [V3 与 V4 速度实测对比](#v3-与-v4-速度实测对比)
- [进阶与开发文档（Python API / 克隆仓库运行）](#进阶与开发文档)
- [维护者与感谢](#维护者与感谢)
- [许可证](#许可证)

## 下载便携包

推荐下载对应系统的**免安装便携包**。包里已有运行环境和音频解码库，无需安装 Python。

**[下载已发布的 V4 预览版](https://github.com/Virace/lol-audio-unpack/releases)** · [Gitee 镜像](https://gitee.com/x-item/lol-audio-unpack/releases) · [V3.11.1 稳定版](https://github.com/Virace/lol-audio-unpack/releases/tag/v3.11.1)

首次使用建议选 **`full`**。工作台页面已随包附带，断网也能查找、试听和导出，无需另装 Node.js。Gitee 稍后同步。此前的 macOS arm64 预览包已通过构建和依赖检查，独立工作台版仍待在 Mac 上构建并用真实客户端试听、导出。

> **用过 V3？建议在新目录重建媒体库。** 新库建好后，留好在用的 WAV、自己改过的文件和游戏里已经找不到的声音，其余不再需要的 V3 输出可以删除。[旧文件怎么处理？](docs/audio-and-output.md#如何处理-v3-输出目录)

| 操作系统 | 完整版（含图形工作台 + 命令行，推荐） | 纯命令行版（仅 CLI，体积更精简） | 解压后运行入口 |
| --- | --- | --- | --- |
| **Windows x64** | `lol-audio-unpack-<版本>-win-amd64-full.zip` | `lol-audio-unpack-<版本>-win-amd64-cli.zip` | `lau-web.exe` / `lau.exe` |
| **Linux x86_64** | `lol-audio-unpack-<版本>-linux-x86_64-full.tar.gz` | `lol-audio-unpack-<版本>-linux-x86_64-cli.tar.gz` | `./lau-web` / `./lau` |
| **macOS Apple Silicon** | `lol-audio-unpack-<版本>-macos-arm64-full.tar.gz` | `lol-audio-unpack-<版本>-macos-arm64-cli.tar.gz` | `./lau-web` / `./lau` |

同一版 LAU（Server）可能有多份完整版。只更新工作台（Web）时，新文件名会在 Server 版本后加 `-web-<版本>`。按发行页标注的 Web 版本选对应平台的 `full` 即可。只用命令行的用户无需重新下载。

本地试打的 Server `4.0.0-pre.2` 完整包在 Windows x64 上约 16.4 MiB（Web `1.2.0`）。此前的 Linux x86_64 完整包约 14.8 MiB（Web `1.0.0`）。此前在 Windows 下用国服 `16.24.8476386` 试听亚索语音，从启动服务到收到首段音频，完整包用时约 0.50 秒，源码运行约 0.79 秒。两者均取六轮中位数，不含页面渲染和声卡播放时间。

请将便携包解压到可写位置，桌面或下载目录都可以。配置默认在程序旁的 `config/`，媒体库和导出默认在 `output/`。当前源码将可重新下载的 CDN 数据单独保存在 `cache/riot-cdn/`。当前源码构建的便携包可随整个目录搬走，另选的目录需自行携带。使用 pre.1 时请先核对配置位置。可直接使用本地游戏客户端或已有媒体库。

## 快速使用

### 本机声音工作台

解压 `full` 完整版便携包后：

- **Windows**：双击 `lau-web.exe`（或在终端运行 `.\lau-web.exe`）；
- **Linux / macOS**：在解压目录执行 `./lau-web`。

~~~powershell
# 默认启动地址为 http://127.0.0.1:17632/（按 Ctrl+C 停止；可在设置中开启“下次启动时自动打开浏览器”）
.\lau-web.exe

# 也可传入客户端目录与游戏音频语言。端口被占用时加 --port 0 自动分配
.\lau-web.exe 'D:\Games\League of Legends' --locale zh_CN
~~~

打开终端提示的网址。右上角地球菜单切换简体中文和 English，首次使用按浏览器偏好选择。顶部客户端入口切换配音。英雄、皮肤、技能等名称默认跟随界面，点左栏语言按钮可改为跟随配音。导出名称可单独选，在确认页查看路径。缺少资料时保留当前来源原名并说明，已有文件不变。详见[语言和游戏资料](docs/workbench.md#界面语言和游戏音频)。

1. **选择来源**　首次打开选择游戏客户端目录（根目录、`Game` 子目录或 macOS 的 `League of Legends.app` 均可）、音频语言和存储位置。也可点**“打开已有媒体库”**离线使用。
   - 可以[从 Riot CDN 按需读取](docs/workbench.md#使用-riot-cdn-清单)，无需安装游戏。当前源码搭配 Web 1.3.0 可在线选版，也能填入 GAME 和 LCU 清单 ID 或选择文件。检测后选配音，就能按英雄和皮肤名找声音。只有 GAME 也能试听。在线选版或只填 ID 并保留默认地址时，工作台还会从当前媒体库和你打开过的游戏目录复用核验一致的内容。
2. **查找声音**：
   - 左栏选英雄、经典模式或地图。英文界面显示英雄正式名和称号，按 `Wukong`、`the Monkey King`、内部别名 `MonkeyKing` 或编号 `62` 都能找到孙悟空。中文界面还可以搜外号和拼音（如 `奥巴马`、`aobama`）。地图也能按模式名搜索（如 `极地大乱斗`）。
   - 两种界面都可以搜 `大招 语音`、`ultimate voice`、`初遇 亚索`、`VO:Laugh` 或装备名称。用 `id:1578307795` 跨对象查媒体编号（编号可能随游戏版本或音频语言变化）。
   - 试听和批量处理都能看图选皮肤。预览图上标出独立语音和音效，勾选多款即可同屏对照。默认隐藏无独立音频的款式与炫彩，普通与经典同款自动合并。[切换预览图或使用大图幻灯片](docs/workbench.md#皮肤选择)
3. **试听、收藏与导出**：
   - 点击任意条目边解码边播放（`↑` / `↓` 切换上下条，`Space` 播放或暂停），长音乐可直接点击波形跳到未播放位置，点爱心即可收藏并将原件存入本地媒体库；
   - 勾选需要的声音，右侧一键导出 **WAV（支持 PCM 16/24/32 位、Float）或原始 WEM / 大厅 OGG**，单条导出支持用台词命名并实时预览保存路径；
   - 切到**“批量处理”**可整批入库或导出音频（可选**“仅取独有音频”**自动剔除与原皮共用的内容）。
   - 导出时若有文件失败，已保存的文件会保留。可在当前任务中[只重试失败项](docs/workbench.md#批量处理与任务记录)。

工作台默认使用**海克斯**主题，喜欢**清爽**风格可以在“设置 → 工作台 → 外观”中切换并保存。

![本机声音工作台批量处理：普通与经典模式合并、仅取独有音频与 WAV 采样设置](./docs/images/workbench-batch.png)

更多界面图解、多皮肤对照、快捷键、区间循环与存储迁移见 [本机声音工作台使用指南](docs/workbench.md)。

---

### 命令行

解压 `cli` 或 `full` 便携包后直接调用 `lau.exe`（Linux / macOS 为 `./lau`）。`lau` 和 `lau-web` 的终端提示默认跟随系统。可在 PowerShell 设置 `$env:LAU_CLI_LANG = 'zh'` 或 `'en'`，用 `'auto'` 恢复自动选择。这也会固定 `lau` 自动生成的目录和文件名所用的语言。`--locale` 只选择游戏音频包。

脚本可读取 JSON 中的 `status`、`error_code` 和 `error_params` 判断结果，`error` 提供当前语言的说明。

~~~powershell
$client = 'D:\Games\League of Legends'

# ① 查英雄名单、皮肤列表与“大招”相关事件（只读）
.\lau.exe $client --locale zh_CN --champions 亚索
.\lau.exe $client 亚索 --locale zh_CN --skins
.\lau.exe $client 亚索 --locale zh_CN --search 大招

# ② 查看媒体 ID，选一条试听或导出（示例 ID 仅供参考，可能随游戏版本或音频语言变化）
.\lau.exe $client 亚索 --locale zh_CN --event Play_vo_Yasuo_YasuoR_cast3D
.\lau.exe $client 亚索 --locale zh_CN --event Play_vo_Yasuo_YasuoR_cast3D --select 1578307795 --play
.\lau.exe $client 亚索 --locale zh_CN --event Play_vo_Yasuo_YasuoR_cast3D --select 1578307795 --wav .\yasuo_r.wav

# ③ 批量导出：导出整个事件的所有候选，或一次导出多位英雄全皮肤与地图音频
.\lau.exe $client 亚索 --locale zh_CN --event Play_vo_Yasuo_YasuoR_cast3D --export .\Yasuo-R --format wav
.\lau.exe $client --locale zh_CN --target 'Annie:*' --target 'Teemo:*' --target map:11 --export .\Clips --format wav --group-type

# ④ 保存全部英雄、皮肤和本地地图，游戏更新后按同一范围比较
.\lau.exe $client --locale zh_CN --all-champions --all-maps --collect .\FullLibrary --summary --progress
.\lau.exe $client --locale zh_CN --all-champions --all-maps --compare .\FullLibrary --changes-only

# ⑤ 脱离游戏客户端，直接从离线媒体库检索并重新导出 WAV
.\lau.exe .\FullLibrary Yasuo --offline --skin 0 --search 大招
.\lau.exe .\FullLibrary Yasuo --offline --skin 0 --export .\Offline-Yasuo --format wav
~~~

第 ④ 步在当前源码中包括普通英雄、能从本版资料核实的经典模式英雄和 Common 公共资源。只想保存其中一种模式时，[按内部名指定目标](docs/audio-and-output.md#保存当前版本的音频)。想保留大厅选用、禁用语音和选人音效，给入库和比较两条命令都加上 `--lobby`。

英雄事件会同时查找英雄主包和当前配音包。比如厄加特初遇阿狸的语音事件还引用了音效，按类型导出时这些音效仍在 `SFX` 目录。

整库命令返回 `3` 表示部分完成。用当前源码核对国服 16.24 简中同版归档时，267 个目标的 303,742 个音频位置内容全部一致，仍有 6,224 条事件无法核实。比较时看 `totals` 下的 `content_counts` 和 `event_counts`，名单差异另见 `target_changes`。只看当前客户端的缺口请用 `--audit`。

V4 的第一个参数是客户端或媒体库目录，第二个是英雄。`--champions` 用于查英雄名单。更多示例见 [V3 与 V4 命令对照](docs/v3-v4.md#命令对照)。

完整参数说明、同 ID 多来源选择与退出码见 [命令行快速入门](docs/cli-package.md) 和 [CLI 参数与返回值](docs/api/cli_api.md)。

## V3 与 V4 对比

在 V3 中，哪怕你只想找一句“亚索开大招”的台词，首次按事件试听前也必须先选好对象、更新索引、提取音频并生成事件映射；单文件程序每次启动还要先解压到临时目录。

**V4 把“先听一条”和“存下一整套”彻底分开**：连上游戏客户端直接搜英雄或技能词，程序只追踪当前事件关联的资源并边解码边播放；挑中哪几条就只导出哪几条，需要长期存档或追踪补丁变化时，再整批去重入库并对比版本差异。

### 功能与体验

| 使用场景 | V3.11.1 | V4 |
| --- | --- | --- |
| **下载与启动** | 仅 Windows 单文件 `.exe`，每次启动需自解压至临时目录 | **Windows / Linux / macOS 三平台免安装便携包**：解压即用，启动与首次试听响应比直接跑 Python 源码更快 |
| **首次找一句台词** | 先更新索引 → 提取音频 → 生成事件映射 → 再进总览试听 | **零前置解包**：直连客户端查找，工作台约 **0.29 秒**拿到第一段音频 |
| **交互界面** | PySide6 桌面界面（`unpack-gui`），需等提取任务完成后浏览 | **三栏本机浏览器工作台（`lau-web`）**：流式播放、长音乐点击波形直接跳到未播放位置，提供海克斯与清爽（浅/深色动态取色）双主题 |
| **检索方式** | 按对象名、编号与已生成的原始事件列表查找 | 支持**英雄外号与拼音**（如 `奥巴马`、`爱射`）、**自然技能与场景词**（`大招`、`初遇 亚索`）、装备名、原始事件名及 `id:媒体编号` |
| **皮肤与模式去重** | 普通英雄、经典模式与共用音频的皮肤需人工分辨或全量提取 | 默认折叠无独立音频的款式与炫彩，**普通与经典同款自动合并**，批量支持**“仅取独有音频”** |
| **多版本离线媒体库** | 全局内容池 + 分类目录硬链接 + 逐个目标反复合并的全库音频索引 | **SHA-256 全局原件去重**：多个游戏版本共用一份原始音频、各自独立保留事件关系；脱离客户端也能离线检索、试听和重新导出 |
| **游戏更新核对** | 无内置跨版本内容与事件关系比对 | 先用 `--collect` 保存当前版本，游戏更新后用 `--compare` 查看哪些音频和事件发生了变化 |

### V3 与 V4 速度实测对比

以下数据来自使用 `league-tools` 3.0.0 的 pre.2 开发版。当前源码已升级到 3.0.1，加入跨容器查找和静音识别，尚未重测这两组耗时。

**与 V3.11.1 对比**，一批音频从提取到转成 WAV，耗时从 **35.03 秒降到 5.16 秒**，速度约为原来的 **6.8 倍**。我们从新目录导出安妮、基兰、拉莫斯和特朗德尔的全皮肤音频，再把其中安妮的原件离线转成 WAV。

| 同一轮的两个步骤 | V3.11.1 | V4.0.0-pre.2 | 耗时减少 |
| --- | ---: | ---: | ---: |
| 导出 1,407 份 WEM | 22.27 秒 | 3.14 秒 | 85.9% |
| 离线转成 642 份 PCM16 WAV | 12.58 秒 | 2.00 秒 | 84.1% |
| **两步合计** | **35.03 秒** | **5.16 秒** | **85.3%** |

**与 pre.1 对比**，把命令行导出、离线转码、建库、重复入库、版本核对和工作台两次 WAV 导出各做一遍，七项合计从 **13.23 秒降到 12.66 秒**，少约 **4.3%**，四轮中有三轮更快。单独对常规英雄和本地地图做只读审计从 22.28 秒降到 11.67 秒。日常查找也更快，搜索亚索“大招”从 12.09 毫秒降到 9.64 毫秒。

两组对照在同一台 Windows 11 电脑上分别从源码运行，使用国服 `16.24.8476386`、`zh_CN`。批量任务交替测四轮，合计取每轮总用时的中位数。两代 WEM 内容一致，WAV 的声道、采样率和帧数相同，[整数采样可能不同](docs/audio-and-output.md#同一份音频在不同系统上导出)。[查看逐项结果和复测方法](docs/v3-v4.md#预览版综合实测)

**早期开发版的整库实测**中，V3.11.1 导出同一批 WEM 用了 24 分 21 秒，V4 用了 7 分 33 秒，另保留 4,658 份同 ID、不同来源的音频。pre.2 未重测整库写盘。更多[整库和便携包实测](docs/v3-v4.md#同一批音频)及[不同依赖的对比](docs/performance-comparison.md)见指南。

## 进阶与开发文档

克隆主仓后执行 `uv sync --locked` 安装依赖。Windows x64、Linux x86_64 和 macOS Apple Silicon 均可直接安装三个原生库的预编译包。用 [`lau-dev` 调试后端或联调前端](docs/development.md#调试与自动刷新)。从源码运行 `lau-web` 前，先[安装工作台静态包](docs/development.md#安装工作台页面)。当前源码提供 API 1.3，已用[工作台 v1.2.0](https://github.com/Virace/lol-audio-unpack-workbench/releases/tag/v1.2.0) 验证。运行 `lau` 和调用 Python API 无需工作台。

| 我想了解什么 | 对应文档 |
| --- | --- |
| 工作台界面图解、多皮肤对照、快捷键、收藏与存储迁移 | [本机声音工作台使用指南](docs/workbench.md) |
| 比较两代的命令、功能和处理速度 | [V3 与 V4 对比](docs/v3-v4.md) |
| V3、V4 通用包与 Rust 平台包的性能对比及优化拆分 | [三种配置实测对比](docs/performance-comparison.md) |
| 命令行查事件、选候选、试听与保存第一条语音 | [命令行快速入门](docs/cli-package.md) |
| 完整 CLI 参数组合、同 ID 多来源选择、JSON 字段与退出码 | [CLI 参数与返回值](docs/api/cli_api.md) |
| 保存原件、离线导出与游戏更新前后对比 | [媒体库、导出文件与版本](docs/audio-and-output.md) |
| **在 Python 脚本中调用 API（`Request` / `run`）** | [Python API 文档](docs/api/python_api.md) |
| **用 `uv` 运行、安装或回退工作台、构建便携包** | [克隆仓库与源码构建](docs/development.md) |
| 用“亚索大招”理解按需读取原理与内部模块分层 | [从“亚索大招”到一条语音](HOW_IT_WORKS.md) · [应用架构](docs/architecture.md) |
| 复现性能基准与 Python 3.15 采样分析 | [复测 V4 性能](docs/performance.md) |

全部文档索引见 [V4 文档目录](docs/README.md)。

## 维护者与感谢

由 [Virace](https://github.com/Virace) 维护，个人博客：[孤独的未知数](https://x-item.com)。

感谢 [bnk-extract](https://github.com/Morilli/bnk-extract)、[lol-file-parser](https://github.com/Pupix/lol-file-parser)、[CDTB](https://github.com/CommunityDragon/CDTB) 和 [vgmstream](https://github.com/vgmstream/vgmstream)。

## 许可证

本项目采用 [GNU Affero General Public License v3.0 only (`AGPL-3.0-only`)](LICENSE) 许可。

任何修改、分发本项目的衍生作品，或基于本项目逻辑通过网络对外提供服务，均须按相同 `AGPL-3.0-only` 协议完整公开对应源代码，禁止闭源集成。
