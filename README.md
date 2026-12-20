<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="./frontend/public/orbit-dark.svg">
  <img src="./frontend/public/orbit-light.svg" alt="Lol Audio Unpack 图标" width="144">
</picture>

# Lol Audio Unpack

[![最新发布版本](https://img.shields.io/github/v/release/Virace/lol-audio-unpack?include_prereleases&style=flat&logo=github&label=release)](https://github.com/Virace/lol-audio-unpack/releases)
[![平台: Windows | Linux | macOS](https://img.shields.io/badge/platform-Windows_%7C_Linux_%7C_macOS-4776f4?style=flat)](#下载便携包)
[![许可证: AGPL-3.0-only](https://img.shields.io/badge/license-AGPL--3.0--only-0B7285?style=flat)](LICENSE)
[![Ask DeepWiki](https://deepwiki.com/badge.svg)](https://deepwiki.com/Virace/lol-audio-unpack)

**简体中文** · [English](./README.en.md)

<!-- project-summary -->
**V4 全新版本**：从英雄联盟本地客户端或离线媒体库按需查找、流式试听并导出语音、音效与音乐——找一条声音无需先解包整个游戏，相比 V3 批量导出与整库处理**提速 3～7.5 倍**。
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

推荐直接下载对应系统的**免安装便携包**（内置运行环境与音频解码库，无需安装 Python，实测启动与首次试听响应比直接运行 Python 源码更快）。

**[下载 V4 预览版](https://github.com/Virace/lol-audio-unpack/releases/tag/v4.0.0-pre.1)** · [全部版本](https://github.com/Virace/lol-audio-unpack/releases) · [Gitee 镜像](https://gitee.com/x-item/lol-audio-unpack/releases) · [V3.11.1 稳定版](https://github.com/Virace/lol-audio-unpack/releases/tag/v3.11.1)

首次使用建议选 `full`。Gitee 稍后同步。macOS arm64 已通过构建和依赖检查，真实客户端的试听与导出仍待验证。

> **用过 V3？建议在新目录重建媒体库。** V4 无法直接导入旧输出目录。新库建好后，留好在用的 WAV、自己改过的文件和游戏里已经找不到的声音，其余不再需要的 V3 输出可以删除。[旧文件怎么处理？](docs/audio-and-output.md#如何处理-v3-输出目录)

| 操作系统 | 完整版（含图形工作台 + 命令行，推荐） | 纯命令行版（仅 CLI，体积更精简） | 解压后运行入口 |
| --- | --- | --- | --- |
| **Windows x64** | `lol-audio-unpack-<版本>-win-amd64-full.zip` | `lol-audio-unpack-<版本>-win-amd64-cli.zip` | `lau-web.exe` / `lau.exe` |
| **Linux x86_64** | `lol-audio-unpack-<版本>-linux-x86_64-full.tar.gz` | `lol-audio-unpack-<版本>-linux-x86_64-cli.tar.gz` | `./lau-web` / `./lau` |
| **macOS Apple Silicon** | `lol-audio-unpack-<版本>-macos-arm64-full.tar.gz` | `lol-audio-unpack-<版本>-macos-arm64-cli.tar.gz` | `./lau-web` / `./lau` |

将压缩包解压到任意有写权限的目录即可使用；配置与默认媒体库自动保存在程序目录旁的 `config/` 与 `output/` 下（若放在 Windows C 盘，首次使用时需手动选择存储位置）。可直接使用本地游戏客户端或已有媒体库。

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

打开终端提示的网址。工作台默认跟随浏览器，点右上角的地球图标可切换**简体中文**、**English** 或恢复自动选择。界面语言也决定新导出的自动目录名和文件名。游戏音频语言单独选择，已有文件保持原样。换语言再次导出可能多出一份文件。

1. **选择来源**：首次打开选择游戏客户端目录（根目录、`Game` 子目录或 macOS 的 `League of Legends.app` 均可）、音频语言和存储位置；未安装游戏时也可直接点**“打开已有媒体库”**纯离线使用。
2. **查找声音**：
   - 左栏选英雄、经典模式或地图，支持**外号、拼音与模式名**（如搜 `奥巴马`、`爱射`、`aobama`、`极地大乱斗`）；
   - 两种界面都可以搜 `大招 语音`、`ultimate voice`、`初遇 亚索`、`VO:Laugh` 或装备名称。用 `id:1578307795` 跨对象查媒体编号（编号可能随游戏版本或音频语言变化）。
   - 皮肤列表默认隐藏无独立音频的款式与炫彩，支持多皮肤勾选同屏对照；普通与经典同款自动合并。
3. **试听、收藏与导出**：
   - 点击任意条目边解码边播放（`↑` / `↓` 切换上下条，`Space` 播放或暂停），长音乐可直接点击波形跳到未播放位置，点爱心即可收藏并将原件存入本地媒体库；
   - 勾选需要的声音，右侧一键导出 **WAV（支持 PCM 16/24/32 位、Float）或原始 WEM / 大厅 OGG**，单条导出支持用台词命名并实时预览保存路径；
   - 切到**“批量处理”**可整批入库或导出音频（可选**“仅取独有音频”**自动剔除与原皮共用的内容）。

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

# ④ 保存全客户端音频，游戏更新后对比音频与事件变化
.\lau.exe $client --locale zh_CN --all-champions --all-maps --collect .\FullLibrary --summary --progress
.\lau.exe $client --locale zh_CN --all-champions --all-maps --compare .\FullLibrary --changes-only

# ⑤ 脱离游戏客户端，直接从离线媒体库检索并重新导出 WAV
.\lau.exe .\FullLibrary Yasuo --offline --skin 0 --search 大招
.\lau.exe .\FullLibrary Yasuo --offline --skin 0 --export .\Offline-Yasuo --format wav
~~~

整库命令返回 `3` 表示部分完成。国服 16.24 的同版对比中，256,431 个音频位置的内容全部一致，仍有 6,012 条事件无法核实。可在结果的 `totals` 中分别查看 `content_counts` 和 `event_counts`。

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

以下为同一台机器上的开发版实测结果（国服 `16.24.8476386` `zh_CN`，Windows 11 x64，Ryzen 9 3950X，64 GiB 内存，NVMe 读取客户端 / SATA SSD 写出）。表中转码用的是 `pyvgmstream` 0.1.2。当前 V4 使用 0.2.0，已[统一 Windows 和 Linux 上的 Wwise Vorbis 导出](docs/audio-and-output.md#同一份音频在不同系统上导出)，整数采样可能和旧版不同。

| 任务场景 | V3.11.1 | V4 | 相比 V3 提升幅度与核验结果 |
| --- | ---: | ---: | --- |
| **首次查找和试听亚索大招语音** | 需先走索引、提取与映射 | **便携包 CLI 查到候选 0.19 秒**<br>**工作台收到首段音频 0.29 秒** | **免除前置解包**，选中一条就能试听 |
| **四英雄全皮肤导出 1,407 份 WEM**（新目录起步） | 21.78 秒<br>*（已有索引 9.92 秒）* | **2.91 秒** | **快 7.5 倍（节省 86.6%）**；对比已有索引的 V3 仍**快 3.4 倍**，且同时自动留存离线原件 |
| **安妮离线转码 642 份 PCM16 WAV** | 11.56 秒 | **1.86～1.92 秒** | **快 6.0 倍（节省 83%～84%）**，声道、采样率、帧数与全部 PCM 逐项一致 |
| **整库导出独立 WEM**（173 位英雄 9,323 款皮肤 + 6 个地图目标） | 24 分 21 秒<br>*（251,773 份）* | **7 分 33 秒**<br>*（Rust 扩展包 **7 分 20 秒**）* | **快 3.2～3.3 倍（少等约 17 分钟，省 69%～70%）**；V4 导出 256,431 份并自动入库，100% 覆盖 V3 全部导出文件，另多保留 4,658 条同 ID 多来源音频 |

V4 新增及大批量处理的同机实测耗时：

| V4 任务场景 | 实测耗时 | 说明 |
| --- | ---: | --- |
| **亚索全皮肤批量导出 2,510 份 WAV** | 客户端直出 **7.60 秒** / 离线库 **4.92～5.21 秒** | 自动启用多进程解码池；工作台按导出内容去重（合并为 2,390 份 WAV），首次 **8.41 秒**、同目录再次导出 **3.86 秒** |
| **首次将全客户端音频存入媒体库**（`--collect`） | **2 分 08 秒～2 分 16 秒** | 256,431 条音频引用全局去重后存为 **225,837 份原件**（省约 465 MiB）；同版本再次核对入库仅 **55.7～61.0 秒** |
| **对比客户端与媒体库**（`--compare`） | **51.07～56.81 秒** | 逐条核对 256,431 条音频引用与事件关联变化 |
| **只读审计全客户端对象与事件关系**（`--audit`） | **12.12～17.82 秒** | 检查 173 位英雄和 6 个地图目标的事件与音频，不写文件 |

完整测试环境、多轮统计口径与分段耗时归因见 [三种配置实测对比](docs/performance-comparison.md) 与 [V3 与 V4 对比](docs/v3-v4.md)。

## 进阶与开发文档

克隆仓库运行、从源码构建打包以及 Python API 集成面向开发者与脚本用户，均整理在独立文档中：

| 我想了解什么 | 对应文档 |
| --- | --- |
| 工作台界面图解、多皮肤对照、快捷键、收藏与存储迁移 | [本机声音工作台使用指南](docs/workbench.md) |
| 比较两代的命令、功能和处理速度 | [V3 与 V4 对比](docs/v3-v4.md) |
| V3、V4 通用包与 Rust 平台包的性能对比及优化拆分 | [三种配置实测对比](docs/performance-comparison.md) |
| 命令行查事件、选候选、试听与保存第一条语音 | [命令行快速入门](docs/cli-package.md) |
| 完整 CLI 参数组合、同 ID 多来源选择、JSON 字段与退出码 | [CLI 参数与返回值](docs/api/cli_api.md) |
| 保存原件、离线导出与游戏更新前后对比 | [媒体库、导出文件与版本](docs/audio-and-output.md) |
| **在 Python 脚本中调用 API（`Request` / `run`）** | [Python API 文档](docs/api/python_api.md) |
| **克隆仓库用 `uv` 运行、构建前端与本地打包便携包** | [克隆仓库与源码构建](docs/development.md) |
| 用“亚索大招”理解按需读取原理与内部模块分层 | [从“亚索大招”到一条语音](HOW_IT_WORKS.md) · [应用架构](docs/architecture.md) |
| 复现性能基准与 Python 3.15 采样分析 | [复测 V4 性能](docs/performance.md) |

全部文档索引见 [V4 文档目录](docs/README.md)。

## 维护者与感谢

由 [Virace](https://github.com/Virace) 维护，个人博客：[孤独的未知数](https://x-item.com)。

感谢 [bnk-extract](https://github.com/Morilli/bnk-extract)、[lol-file-parser](https://github.com/Pupix/lol-file-parser)、[CDTB](https://github.com/CommunityDragon/CDTB) 和 [vgmstream](https://github.com/vgmstream/vgmstream)。

## 许可证

本项目采用 [GNU Affero General Public License v3.0 only (`AGPL-3.0-only`)](LICENSE) 许可。

任何修改、分发本项目的衍生作品，或基于本项目逻辑通过网络对外提供服务，均须按相同 `AGPL-3.0-only` 协议完整公开对应源代码，禁止闭源集成。
