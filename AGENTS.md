# Lol Audio Unpack V4 协作入口

本项目从“找到用户想听的声音，按需获取，按选择保存”出发，独立定义产品和底层行为。在仓库根目录用 `uv run --locked lau` 启动命令行，`uv run --locked lau-web` 启动本机声音工作台。两个命令由[开发依赖](tools/commands/pyproject.toml)注册。第三方 Python 包只交付 API，排除 CLI 和工作台。对应的模块入口、用法和已核对范围见 README。不要从包元数据推断已经存在的接口或兼容义务。

## 接手时

1. 确认当前 Git 根目录与工作区状态，保留用户改动。阅读 [开发规范](PROJECT_STANDARD.md) 和 [项目介绍](README.md)。联调时核实两个同级库的实际源码与安装内容，早期同号发行包曾缺少开发接口。库变化后按[开发环境与构建](docs/development.md#安装-python-依赖并启动-cli)重新安装受影响的包。
2. 产品问题看 [PRODUCT.md](PRODUCT.md)，行为边界看 [PROJECT_CONSTRAINTS.md](PROJECT_CONSTRAINTS.md)，设计依据看 [PROJECT_DESIGN.md](PROJECT_DESIGN.md)。
3. 通过下方解析器定位本项目的外部资料，先读 `agent-context/00_CURRENT.md`，再按任务阅读对应专题。用户最新决定优先，实验结果只在原观察范围内有效。

## 定位外部资料

从实际项目根目录在 PowerShell 执行以下只读命令。

~~~powershell
python "$HOME/.agents/scripts/resolve_project_document_root.py" --project (Get-Location).Path
~~~

仅在返回的 `document_root` 内按相对路径读取。解析失败保留原始错误，不猜目录或借用其他项目资料。已有文档的定位不使用创建选项。外部资料用于维护者接手，不是产品运行时依赖。

| 相对路径 | 何时查阅 |
| --- | --- |
| `README.md` | 找完整目录、设计专题与研究证据 |
| `agent-context/10_CONTEXT.md` | 理解项目来由、独立工具和优化目标 |
| `agent-context/20_DECISIONS.md` | 区分已确认边界与仍可重选的方案 |
| `agent-context/30_RUNBOOKS.md` | 核对真实文件、验证依据和适用范围 |
| `agent-context/40_WORKLOG.md` | 了解已完成工作和交接状态 |
| `specs/` | 查找、资源定位、版本、任务与交付的设计讨论 |
| `research/` | 实测数据、故障反例、参考实现及结论边界 |

## 维护原则

- 写代码前沿真实入口确认请求、来源、选择、输出和失败语义。新增或修改代码时执行[质量门禁](PROJECT_STANDARD.md#代码质量门禁)，检查现有模块能否承担新职责，避免并行实现同一规则。不要把中间资源处理推给用户。
- Python 改动运行 `uv run --locked python -B tools/quality.py --python-only`，只改前端运行 `npm --prefix frontend run check`。跨端改动或发布前运行 `uv run --locked python -B tools/quality.py`，发布前按[验证要求](PROJECT_STANDARD.md#验证)完成真实数据和入口复核。记录实际运行的检查、未通过项和证据边界。
- 同一次改动同步维护受影响的 README（含 [README.en.md](README.en.md)）、PROJECT_CONSTRAINTS、PROJECT_DESIGN、PROJECT_STANDARD 和 [V4 文档](docs/README.md)（含 [docs/en/](docs/en/README.md) 中对应的英文指南），核对新旧路径、CLI 示例与 Python 调用的实际行为。产品目标变化再更新 PRODUCT。打包与正式发布时按成品实测刷新中英 README 的安装与性能说明。
- 优先减少无用工作，保持原始身份、可解释来源、完整内容与用户选择。每项优化同时检查结果和成本。
- 项目可以独立从本地来源工作。工作台沿用维护者确认的紧凑三栏、清爽与海克斯双主题。修改 [frontend](frontend) 或[共用词表与错误说明](docs/development.md#构建工作台前端)后在仓库根目录运行 `npm --prefix frontend run build`，Python 仅从 `lol_audio_unpack/web/dist` 提供页面资源。两套主题共用组件、交互和数据（React、React Aria 与 Motion），操作图标使用本地 SVG，不依赖外部图标字体或整套样式组件库。命令行与工作台共用应用层和查找规则。外部存量文件兼容和原生实现留待单独决定。
- [文档站](docs/doc-site.md)沿用 V3 的 VitePress 主题，默认 V4。V4 复用仓库中英文 README、指南与截图，V3 资料留在 `docs/v3/`。网站和文档可独立推送和部署，无需发软件版本。按本次授权执行，明确要求只看本地时不推送、不部署。
- 调研或讨论不授权写代码。没有实际入口时不编造安装、运行、测试或发布说明。仓库文档保持简明，外部资料记录取舍与证据。
- 中英文 README 和面向用户的指南用日常说法写清怎么操作、能得到什么。少用项目内部术语，必须用时，先用读者熟悉的话解释含义，再引入术语。只保留影响操作或结果的提醒，省去反复限定和防御性说明。技术分析和设计文档按专业读者的需要展开。
