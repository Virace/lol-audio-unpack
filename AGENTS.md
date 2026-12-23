# Lol Audio Unpack V4 协作入口

本项目从“找到用户想听的声音，按需获取，按选择保存”出发，独立定义产品和底层行为。在仓库根目录用 `uv run --locked lau` 启动命令行，`uv run --locked lau-web` 启动本机声音工作台。用 `uv run --locked lau-dev` 调试，联调外部工作台时[显式传入源码路径](docs/development.md#调试与自动刷新)。这些命令由[开发依赖](tools/commands/pyproject.toml)注册。第三方 Python 包只交付 API，排除 CLI 和工作台。对应的模块入口、用法和已核对范围见 README。不要从包元数据推断已经存在的接口或兼容义务。

## 接手时

1. 确认当前 Git 根目录与工作区状态，保留用户改动。**只问开发进度、遗留问题或发版准备时**，通过下方解析器读 `agent-context/00_CURRENT.md`，只核对记录之后的提交、工作区变化和相关新证据。就地更新有变化的条目，没有变化直接答复。无需安装依赖、逐份翻旧计划或重跑已验证场景。用户要求复测、相关输入变化或证据冲突时再做针对性核查。
2. 实施时阅读 [开发规范](PROJECT_STANDARD.md) 和 [项目介绍](README.md)。按[开发环境与构建](docs/development.md#安装-python-依赖并启动-cli)安装 `uv.lock` 锁定的正式依赖，核实实际加载的原生扩展。联调本地依赖时显式传入路径，不要求相邻仓库。
3. 产品问题看 [PRODUCT.md](PRODUCT.md)，行为边界看 [PROJECT_CONSTRAINTS.md](PROJECT_CONSTRAINTS.md)，设计依据看 [PROJECT_DESIGN.md](PROJECT_DESIGN.md)。
4. 外部资料先读 `agent-context/00_CURRENT.md`，再按任务阅读对应专题。它是唯一的长期开发进度表。完成阶段、发现问题、改变决定或发布后同步更新，分清本地改动、已发布版本、验证环境和待办顺序。证据链接到专题记录，不在进度表逐轮追加日志。

## 定位外部资料

从实际项目根目录在 PowerShell 执行以下只读命令。

~~~powershell
python "$HOME/.agents/scripts/resolve_project_document_root.py" --project (Get-Location).Path
~~~

仅在返回的 `document_root` 内按相对路径读取。解析失败保留原始错误，不猜目录或借用其他项目资料。已有文档的定位不使用创建选项。外部资料用于维护者接手，不是产品运行时依赖。

| 相对路径 | 何时查阅 |
| --- | --- |
| `agent-context/00_CURRENT.md` | 查当前进度、已知问题、发版状态和下一步 |
| `README.md` | 找完整目录、设计专题与研究证据 |
| `agent-context/10_CONTEXT.md` | 理解项目来由、独立工具和优化目标 |
| `agent-context/20_DECISIONS.md` | 区分已确认边界与仍可重选的方案 |
| `agent-context/30_RUNBOOKS.md` | 核对真实文件、验证依据和适用范围 |
| `agent-context/40_WORKLOG.md` | 了解已完成工作和交接状态 |
| `specs/` | 查找、资源定位、版本、任务与交付的设计讨论 |
| `research/` | 实测数据、故障反例、参考实现及结论边界 |

## 维护原则

- 写代码前沿真实入口确认请求、来源、选择、输出和失败语义。新增或修改代码时执行[质量门禁](PROJECT_STANDARD.md#代码质量门禁)，检查现有模块能否承担新职责，避免并行实现同一规则。不要把中间资源处理推给用户。
- Python 改动运行 `uv run --locked python -B tools/quality.py --python-only`。跨仓联调或发布前先[安装工作台页面](docs/development.md#安装工作台页面)，运行 `uv run --locked python -B tools/quality.py` 核对 Python 和已安装成品。页面或契约变更在[工作台仓库](https://github.com/Virace/lol-audio-unpack-workbench)按其规范检查、构建、交接。发布前按[验证要求](PROJECT_STANDARD.md#验证)完成真实数据和入口复核。记录实际运行的检查、未通过项和证据边界。
- 同一次改动同步维护受影响的 README（含 [README.en.md](README.en.md)）、PROJECT_CONSTRAINTS、PROJECT_DESIGN、PROJECT_STANDARD 和 [V4 文档](docs/README.md)（含 [docs/en/](docs/en/README.md) 中对应的英文指南），核对新旧路径、CLI 示例与 Python 调用的实际行为。产品目标变化再更新 PRODUCT。打包与正式发布时按成品实测刷新中英 README 的安装与性能说明。
- 优先减少无用工作，保持原始身份、可解释来源、完整内容与用户选择。每项优化同时检查结果和成本。
- 项目可以独立从本地来源工作。`lau-web` 只接收显式校验的独立工作台包，换包后重启服务。`lau-dev --workbench` 的开发构建只用于当前进程，保留协议和页面校验，不覆盖安装。修改[共用词表与错误说明](docs/development.md#检索词与错误说明)后核对资源修订、独立导出和真实查询。保持无头服务和同源回环限制。命令行与工作台共用应用层和查找规则。外部存量文件兼容和原生实现留待单独决定。
- 正式打包按[固定多平台构建输入](docs/development.md#固定多平台构建输入)选一次兼容 Web，重跑沿用原记录。仅更新 full 须复用已核实的原 Server 和依赖，保留旧成品。前端发布不触发主仓发布。
- [文档站](docs/doc-site.md)沿用 V3 的 VitePress 主题，默认 V4。V4 复用仓库中英文 README、指南与截图，V3 资料留在 `docs/v3/`。网站和文档可独立推送和部署，无需发软件版本。按本次授权执行，明确要求只看本地时不推送、不部署。
- 调研或讨论不授权写代码。没有实际入口时不编造安装、运行、测试或发布说明。仓库文档保持简明，外部资料记录取舍与证据。
- 中英文 README 和面向用户的指南用日常说法写清怎么操作、能得到什么。少用项目内部术语，必须用时，先用读者熟悉的话解释含义，再引入术语。只保留影响操作或结果的提醒，省去反复限定和防御性说明。技术分析和设计文档按专业读者的需要展开。
