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
**Lol Audio Unpack V4** 能从本地客户端、Riot CDN 或离线媒体库查找、试听和导出语音、音效与音乐。听一条语音无需先解包。在四位英雄的批量导出和转码实测中，V4 的处理速度约为 V3 的 **6.8 倍**。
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

**已有 pre.1** 请选 `-full` 包，Windows 双击 `lau-web.exe`，命令行可用[旧路径写法](docs/api/cli_api.md#旧脚本与升级)。请到发行页手动下载更新。

**下表和示例适用于当前源码及按它构建的新包。** 每个平台一个压缩包，解压到可写目录即可。新包用 `lau web` 启动工作台，原来调用 `lau-web.exe` 的脚本请改为 `lau.exe web`。

> **用过 V3？建议在新目录重建媒体库。** 新库建好后，留好在用的 WAV、自己改过的文件和游戏里已经找不到的声音，其余不再需要的 V3 输出可以删除。[旧文件怎么处理？](docs/audio-and-output.md#如何处理-v3-输出目录)

| 操作系统 | 便携包 | 解压后运行入口 |
| --- | --- | --- |
| **Windows x64** | `lol-audio-unpack-<版本>-win-amd64.zip` | `lau.exe` / `lau-web.bat` |
| **Linux x86_64** | `lol-audio-unpack-<版本>-linux-x86_64.tar.gz` | `./lau-web` / `./lau` |
| **macOS Apple Silicon** | `lol-audio-unpack-<版本>-macos-arm64.tar.gz` | `./lau-web` / `./lau` |

便携包默认把配置放在程序旁的 `config/`、媒体库和导出放在 `output/`，可重新下载的 CDN 数据放在 `cache/riot-cdn/`。搬走整个目录可带走默认数据，自选目录需单独携带。升级前请先核对旧配置和媒体库的位置。

## 快速使用

### 本机声音工作台

Windows 双击 `lau-web.bat`，Linux / macOS 在解压目录运行 `./lau-web`。也可从终端启动，按 `Ctrl+C` 停止。默认端口 17632 已占用时加 `--port 0`。

~~~powershell
.\lau.exe web

# 临时预选客户端和配音，进入页面后仍可切换
.\lau.exe web --game 'D:\Games\League of Legends' --locale zh_CN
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

Windows 在解压目录运行 `.\lau.exe`，Linux / macOS 用 `./lau`，源码用 `uv run --locked lau`。直接运行可离线查看版本和帮助。下面用 PowerShell 从国服客户端查找亚索原皮的大招语音。

~~~powershell
$game = 'D:\Games\League of Legends'
$sourceArgs = @('--game', $game, '--locale', 'zh_CN')
.\lau.exe list skins Yasuo @sourceArgs
.\lau.exe search Yasuo 大招 --skin 0 @sourceArgs
.\lau.exe list media Yasuo --skin 0 --event Play_vo_Yasuo_YasuoR_cast3D @sourceArgs

# 用上一步查到的 ID 试听，编号可能随版本和配音变化
.\lau.exe --champion Yasuo --skin 0 --select 1578307795 --play @sourceArgs

# 以下两条等价，选一种导出整条事件
.\lau.exe export Yasuo --skin 0 --event Play_vo_Yasuo_YasuoR_cast3D --format wav --output .\Clips @sourceArgs
.\lau.exe --champion Yasuo --skin 0 --event Play_vo_Yasuo_YasuoR_cast3D --format wav --export .\Clips @sourceArgs
~~~

不指定皮肤会选整位英雄，包括所有皮肤和大厅声音。`--skin 0` 只选原皮，`--skin 1 --category Lobby` 同时选皮肤 1 和大厅。命令行未设格式时保留原件，选 `wav` 时只转换 WEM，大厅 OGG 保留原件。常规目录导出按格式合并内容完全相同的文件，按事件分目录时分别保存。试听、另存和导出都会把原件存进媒体库。

想记住本地目录和配音，运行 `.\lau.exe config set game $game --locale zh_CN`，以后可省略 `@sourceArgs`。没有安装游戏时用 `.\lau.exe list versions` 查看可选版本，再用 `--cdn 版本号` 选择。已有媒体库可用 `--library 路径` 离线读取。

新写法默认显示便于阅读的结果，脚本请加 `--json`。旧路径式脚本仍默认返回 JSON。返回 `3` 表示有部分结果未完成或未核实，需检查详情。

[命令行快速入门](docs/cli-package.md) · [参数、错误与升级](docs/api/cli_api.md) · [批量保存与版本比较](docs/audio-and-output.md#保存当前版本的音频)

## V3 与 V4 对比

在 V3 中，哪怕你只想找一句“亚索开大招”的台词，首次按事件试听前也必须先选好对象、更新索引、提取音频并生成事件映射；单文件程序每次启动还要先解压到临时目录。

**V4 把“先听一条”和“存下一整套”彻底分开**：连上游戏客户端直接搜英雄或技能词，程序只追踪当前事件关联的资源并边解码边播放；挑中哪几条就只导出哪几条，需要长期存档或追踪补丁变化时，再整批去重入库并对比版本差异。

### 功能与体验

| 使用场景 | V3.11.1 | V4 |
| --- | --- | --- |
| **下载与启动** | 仅 Windows 单文件 `.exe`，每次启动需自解压至临时目录 | **Windows / Linux / macOS 三平台免安装便携包**：解压即用，启动与首次试听响应比直接跑 Python 源码更快 |
| **首次找一句台词** | 先更新索引 → 提取音频 → 生成事件映射 → 再进总览试听 | **零前置解包**：直连客户端查找，工作台约 **0.29 秒**拿到第一段音频 |
| **交互界面** | PySide6 桌面界面（`unpack-gui`），需等提取任务完成后浏览 | **三栏本机浏览器工作台（`lau web`）**：流式播放、长音乐点击波形直接跳到未播放位置，提供海克斯与清爽（浅/深色动态取色）双主题 |
| **检索方式** | 按对象名、编号与已生成的原始事件列表查找 | 支持**英雄外号与拼音**（如 `奥巴马`、`爱射`）、**自然技能与场景词**（`大招`、`初遇 亚索`）、装备名、原始事件名及 `id:媒体编号` |
| **皮肤与模式去重** | 普通英雄、经典模式与共用音频的皮肤需人工分辨或全量提取 | 默认折叠无独立音频的款式与炫彩，**普通与经典同款自动合并**，批量支持**“仅取独有音频”** |
| **多版本离线媒体库** | 全局内容池 + 分类目录硬链接 + 逐个目标反复合并的全库音频索引 | **SHA-256 全局原件去重**：多个游戏版本共用一份原始音频、各自独立保留事件关系；脱离客户端也能离线检索、试听和重新导出 |
| **游戏更新核对** | 无内置跨版本内容与事件关系比对 | 先用 `collect` 保存当前版本，游戏更新后用 `compare` 查看哪些音频和事件发生了变化 |

### V3 与 V4 速度实测对比

以下数据来自使用 `league-tools` 3.0.0 的 pre.2 开发版。当前源码已升级到 3.0.1，加入跨容器查找和静音识别，尚未重测这两组耗时。

**与 V3.11.1 对比**，一批音频从提取到转成 WAV，耗时从 **35.03 秒降到 5.16 秒**，速度约为原来的 **6.8 倍**。我们从新目录导出安妮、基兰、拉莫斯和特朗德尔的全皮肤音频，再把其中安妮的原件离线转成 WAV。

| 同一轮的两个步骤 | V3.11.1 | V4.0.0-pre.2 | 耗时减少 |
| --- | ---: | ---: | ---: |
| 导出 1,407 份 WEM | 22.27 秒 | 3.14 秒 | 85.9% |
| 离线转成 642 份 PCM16 WAV | 12.58 秒 | 2.00 秒 | 84.1% |
| **两步合计** | **35.03 秒** | **5.16 秒** | **85.3%** |

**早期开发版与 pre.1 对比**，把命令行导出、离线转码、建库、重复入库、版本核对和工作台两次 WAV 导出各做一遍，七项合计从 **13.23 秒降到 12.66 秒**，少约 **4.3%**，四轮中有三轮更快。单独对常规英雄和本地地图做只读审计从 22.28 秒降到 11.67 秒。日常查找也更快，搜索亚索“大招”从 12.09 毫秒降到 9.64 毫秒。

两组对照在同一台 Windows 11 电脑上分别从源码运行，使用国服 `16.24.8476386`、`zh_CN`。批量任务交替测四轮，合计取每轮总用时的中位数。两代 WEM 内容一致，WAV 的声道、采样率和帧数相同，[整数采样可能不同](docs/audio-and-output.md#同一份音频在不同系统上导出)。[查看逐项结果和复测方法](docs/v3-v4.md#预览版综合实测)

**早期开发版的整库实测**中，V3.11.1 导出同一批 WEM 用了 24 分 21 秒，V4 用了 7 分 33 秒，另保留 4,658 份同 ID、不同来源的音频。pre.2 未重测整库写盘。更多[整库和便携包实测](docs/v3-v4.md#同一批音频)及[不同依赖的对比](docs/performance-comparison.md)见指南。

## 进阶与开发文档

克隆主仓后执行 `uv sync --locked` 安装依赖。Windows x64、Linux x86_64 和 macOS Apple Silicon 均可直接安装三个原生库的预编译包。用 [`lau-dev` 调试后端或联调前端](docs/development.md#调试与自动刷新)。从源码运行 `lau web` 前，先[安装工作台静态包](docs/development.md#安装工作台页面)。当前源码提供 API 1.3，已用[工作台 v1.2.0](https://github.com/Virace/lol-audio-unpack-workbench/releases/tag/v1.2.0) 验证。运行 `lau` 和调用 Python API 无需工作台。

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
