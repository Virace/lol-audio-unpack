# 克隆仓库运行、开发环境与构建

[文档目录](README.md) · [命令行入门](cli-package.md) · [工作台使用](workbench.md) · [性能复测](performance.md)

本文面向克隆仓库通过 `uv` 运行、修改代码或打包分发的开发者。普通用户直接下载免安装便携包即可，见 [README](../README.md#下载便携包)。

## 克隆仓库与源码目录

V4 要求 **Python 3.15+**（默认标准 CPython），使用 [uv](https://docs.astral.sh/uv/getting-started/installation/) 管理环境与启动入口。

当前 [`pyproject.toml`](../pyproject.toml) 和 `uv.lock` 引用同级源码。请分别检出 [league-tools v3.0.0](https://github.com/Virace/league-tools/tree/v3.0.0) 和 [pyvgmstream v0.3.0](https://github.com/Virace/pyvgmstream/tree/v0.3.0)。[发布构建](../.github/workflows/release-build.yml)固定这两个标签对应的提交。按下列结构准备目录。

~~~text
工作目录/
├── lol-audio-unpack/       主仓，在这里执行下文命令
├── league-tools/           解析 WAD、BIN、BNK 和 WPK，追踪事件引用
└── pyvgmstream/            解码音频，克隆时带 --recurse-submodules 备齐 vendor/vgmstream
~~~

## 安装 Python 依赖并启动 CLI

从同级源码构建两个原生扩展需要 Rust 稳定版（含 Cargo）、C/C++ 工具链和 CMake 3.20+。`league-tools` 3.0 使用 Rust 解析游戏资源，uv 会按库的构建配置安装 Maturin。`pyvgmstream` 从 `vendor/xiph` 中的源码包静态编译 Ogg 和 Vorbis，无需系统解码库。Linux 准备 build-essential 和 binutils，macOS 准备 Xcode Command Line Tools。在这两个平台可直接运行下面的 `uv` 命令。Windows x64 在启用了 MSVC、Windows SDK、CMake 和 Ninja 的 Visual Studio x64 开发者 PowerShell 中进入主仓根目录执行以下命令。

~~~powershell
$env:CMAKE_GENERATOR = 'Ninja'
uv sync --locked
uv run --locked lau --help
~~~

开发环境会通过 [tools/commands](../tools/commands/pyproject.toml) 自动注册两个启动命令：

- `uv run --locked lau ...`：启动命令行（等价于 `python -m lol_audio_unpack`）
- `uv run --locked lau-web`：启动本机声音工作台（需先完成下方前端构建，等价于 `python -m lol_audio_unpack.web`）

`uv.lock` 只记录本地路径，不会锁定两个同级库里未提交的源码改动。修改 `league-tools` 或 `pyvgmstream` 后，对相应包重新执行：

~~~powershell
uv sync --locked --reinstall-package league-tools
uv sync --locked --reinstall-package pyvgmstream
~~~

> [!NOTE]
> 单用 `--refresh-package` 可能保留已安装的同号旧代码，请使用 `--reinstall-package`。

## 构建工作台前端

**只使用命令行或 Python API 时，无需安装 Node.js 或构建前端。**

工作台前端位于 [frontend](../frontend)（入口 [index.html](../frontend/index.html)，源码 [src](../frontend/src)），已验证 **Node.js 24** 和 **npm 11**。首次克隆后构建并启动工作台：

~~~powershell
npm --prefix frontend ci
npm --prefix frontend run build
uv run --locked lau-web
~~~

`build` 会先检查 TypeScript 类型，再输出到 `lol_audio_unpack/web/dist`。开发时可另开终端执行监听构建，保存后刷新页面：

~~~powershell
npm --prefix frontend run watch
~~~

前后端共用以下 UTF-8 JSON 资源。

- 英雄外号与拼音：[hero_keywords.json](../lol_audio_unpack/web/hero_keywords.json)
- 常用动作、装备别名与地图活动词：[search_terms.json](../lol_audio_unpack/web/search_terms.json)
- 技能词和分类名称见 [skill_terms.json](../lol_audio_unpack/lookup/skill_terms.json) 与 [labels.json](../lol_audio_unpack/lookup/labels.json)。自动命名也使用分类名称。
- 错误码、参数模板和提示见 [i18n](../lol_audio_unpack/i18n)。[workbench](../lol_audio_unpack/i18n/workbench) 子目录只由工作台使用。两种语言的占位符保持一致。

修改这些资源后，重新运行 `npm --prefix frontend run build`，重启工作台服务并刷新页面。可在 PowerShell 设置 `$env:LAU_CLI_LANG = 'en'`、`'zh'` 或 `'auto'` 核对两个命令的帮助、参数报错和实际查询。网页用右上角的语言菜单单独切换。

## 质量检查

在主仓根目录执行 [tools/quality.py](../tools/quality.py)：

| 修改范围 | 检查命令 |
| --- | --- |
| 仅 Python | `uv run --locked python -B tools/quality.py --python-only` |
| 仅前端或词表 | `npm --prefix frontend run check` 和 `npm --prefix frontend run build` |
| 跨端或发布前 | `uv run --locked python -B tools/quality.py`，另运行 `npm --prefix frontend run build` |

更多代码约束、验证要求和性能基准方法见 [PROJECT_STANDARD.md](../PROJECT_STANDARD.md) 与 [性能复测](performance.md)。

## 构建免安装便携包

项目通过 [`cx_Freeze`](../tools/package_app.py) 构建命令行版（`cli`）和完整版（`full`）免安装便携包，保留多进程批量解码池并随包附带项目及依赖许可证。完整版构建需要 Node.js / npm，脚本会在独立临时目录中安装依赖并构建前端。Linux 打包时用 `readelf`，macOS 在[发布构建](../.github/workflows/release-build.yml)中用 `otool`，检查解码扩展是否意外链接了外部 Vorbis 或 Ogg。

在主仓根目录执行：

~~~powershell
uv sync --locked --group package
uv run --no-sync python -B tools/package_app.py
~~~

- 默认同时生成 `cli` 与 `full` 两个便携包（Windows 为 `.zip`，Linux / macOS 为 `.tar.gz`），输出至 `dist/`。
- 只构建单个变体可加 `--variant cli` 或 `--variant full`。按发版标签命名时加 `--release-tag v4.0.0-pre.2`。便携包使用 `4.0.0-pre.2`，Python 包和锁文件中的规范版本号为 `4.0.0rc2`。
- 推送版本标签时，GitHub Actions 会通过 [release-build.yml](../.github/workflows/release-build.yml) 自动构建 `win-amd64`、`linux-x86_64` 和 `macos-arm64` 共 6 个便携包。

## 作为第三方 Python 库分发

在主仓根目录运行 `uv build` 或 `uv build --wheel`。wheel 和源码分发包**仅包含 Python API**，带上共用错误说明、技能词和分类名称，排除顶层 `__main__.py`、`cli_*.py`、`web/` 和 `i18n/workbench/`。构建时无需编译前端。

在独立的 Python 3.15 环境中验证时，同时安装配套的 `lol-audio-unpack`、`league-tools` 和 `pyvgmstream` 三个 wheel。两个依赖都要选匹配系统和架构的原生包。调用方式见 [Python API](api/python_api.md)。
