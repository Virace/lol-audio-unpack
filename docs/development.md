# 克隆仓库运行、开发环境与构建

[文档目录](README.md) · [命令行入门](cli-package.md) · [工作台使用](workbench.md) · [性能复测](performance.md)

本文面向克隆仓库通过 `uv` 运行、修改代码或打包分发的开发者。普通用户直接下载免安装便携包即可，见 [README](../README.md#下载便携包)。

## 克隆仓库与源码目录

V4 要求 **Python 3.15+**（默认标准 CPython），使用 [uv](https://docs.astral.sh/uv/getting-started/installation/) 管理环境与启动入口。

待配套的 `league-tools` 与 `pyvgmstream` 新版正式发布并移除 [`pyproject.toml`](../pyproject.toml) 中的本地路径覆盖后，直接克隆主仓即可用 `uv` 同步运行；当前联调阶段 `uv.lock` 引用相邻的两个本地开发库，目录结构如下：

~~~text
工作目录/
├── lol-audio-unpack/       主仓，在这里执行下文命令
├── league-tools/           解析 WAD、BIN、BNK 和 WPK，追踪事件引用
└── pyvgmstream/            解码音频，克隆时带 --recurse-submodules 备齐 vendor/vgmstream
~~~

## 安装 Python 依赖并启动 CLI

若从源码编译原生解码扩展，在 Windows x64 上打开启用了 MSVC、Windows SDK、CMake 和 Ninja 的 Visual Studio x64 开发者 PowerShell（Linux / macOS 需先安装 `libvorbis` 开发库），进入主仓根目录执行：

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

前后端共用两份 UTF-8 JSON 词表：

- 英雄外号与拼音：[hero_keywords.json](../lol_audio_unpack/web/hero_keywords.json)
- 常用动作、装备别名与地图活动词：[search_terms.json](../lol_audio_unpack/web/search_terms.json)

修改词表后，需重新运行 `npm --prefix frontend run build`，重启工作台服务并刷新页面。

## 质量检查

在主仓根目录执行 [tools/quality.py](../tools/quality.py)：

| 修改范围 | 检查命令 |
| --- | --- |
| 仅 Python | `uv run --locked python -B tools/quality.py --python-only` |
| 仅前端或词表 | `npm --prefix frontend run check` 和 `npm --prefix frontend run build` |
| 跨端或发布前 | `uv run --locked python -B tools/quality.py`，另运行 `npm --prefix frontend run build` |

更多代码约束、验证要求和性能基准方法见 [PROJECT_STANDARD.md](../PROJECT_STANDARD.md) 与 [性能复测](performance.md)。

## 构建免安装便携包

项目通过 [`cx_Freeze`](../tools/package_app.py) 构建命令行版（`cli`）和完整版（`full`）免安装便携包，保留多进程批量解码池并随包附带项目及依赖许可证。完整版构建需要 Node.js / npm（脚本会在独立临时目录中干净安装并构建前端，不改动开发工作区）；Linux 与 macOS 需先安装 `libvorbis` 开发库（详见 [release-build.yml](../.github/workflows/release-build.yml)）。

在主仓根目录执行：

~~~powershell
uv sync --locked --group package
uv run --no-sync python -B tools/package_app.py
~~~

- 默认同时生成 `cli` 与 `full` 两个便携包（Windows 为 `.zip`，Linux / macOS 为 `.tar.gz`），输出至 `dist/`。
- 只构建单个变体可加 `--variant cli` 或 `--variant full`；按发版标签命名时加 `--release-tag v4.0.0-pre.1`。
- 推送版本标签（如 `v4.0.0-pre.1`）时，GitHub Actions 会通过 [release-build.yml](../.github/workflows/release-build.yml) 自动构建 `win-amd64`、`linux-x86_64` 和 `macos-arm64` 共 6 个便携包。

## 作为第三方 Python 库分发

在主仓根目录运行 `uv build` 或 `uv build --wheel` 生成的 wheel 和源码分发包**仅包含 Python API**（排除顶层 `__main__.py` 和整个 `web/`），构建时无需编译前端。

在独立的 Python 3.15 环境中安装时，需同时安装配套的 `lol-audio-unpack`、`league-tools` 和 `pyvgmstream` 三个 wheel（单独安装可能解析到同号旧发行包）。调用方式见 [Python API](api/python_api.md)。
