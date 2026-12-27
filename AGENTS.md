# Lol Audio Unpack V4 协作入口

本项目从“找到用户想听的声音，按需获取，按选择保存”出发，独立定义产品和底层行为。在仓库根目录用 `uv run --locked lau` 启动命令行，`uv run --locked lau-web` 启动本机声音工作台。用 `uv run --locked lau-dev` 调试，联调外部工作台时[显式传入源码路径](docs/development.md#调试与自动刷新)。这些命令由[开发依赖](tools/commands/pyproject.toml)注册。第三方 Python 包只交付 API，排除 CLI 和工作台。对应的模块入口、用法和已核对范围见 README。接口以当前契约和实际入口为准。

## 接手时

1. 确认仓库和工作树，保留已有改动。查询进度时只读接手摘要，按需核对后续提交和实际交付。
2. 实施时阅读 [开发规范](PROJECT_STANDARD.md) 和 [项目介绍](README.md)。运行本地功能时按[开发环境与构建](docs/development.md#安装-python-依赖并启动-cli)安装 `uv.lock` 锁定的正式依赖，核实实际加载的原生扩展。联调本地依赖时显式传入路径，不要求相邻仓库。
3. 产品问题看 [PRODUCT.md](PRODUCT.md)，行为边界看 [PROJECT_CONSTRAINTS.md](PROJECT_CONSTRAINTS.md)，设计依据看 [PROJECT_DESIGN.md](PROJECT_DESIGN.md)。
4. 接手看 `agent-context/00_CURRENT.md`，技术细节按需查专题。交付状态或决定有变化时就地更新，分清本地、已发布和待验。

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

## 文档改动与优化

- 任务内可纠正事实和用法。改变协作权限、产品边界、用户数据处理、公开契约或强制验收条件及例外，须有维护者明确决定。已确认的直接落实，不能用示例、测试或旧记录另立要求。
- 从实际输入、调用方、已交付版本与存量数据判断兼容范围。仅供内部迭代且已被取代的分支在授权内连同误导性说明一起清理。必要过渡写明保护对象和退出条件。
- 优化先查哪些工作可以省掉，核对重复处理、过期限制和失败保护。用同一真实输入及独立预期检查功能、异常和成本。保留原始身份、可解释来源、完整内容与用户选择。见[设计与性能复核](PROJECT_STANDARD.md#性能判断)。

## 维护原则

- 从真实入口核对来源、选择、输出与失败行为。检查命令见[代码质量门禁](PROJECT_STANDARD.md#代码质量门禁)。
- 修复本机与浏览器版共有的名单、定位、解析、筛选或交付问题时，用相同构建、配音和选择核对受影响的两端入口。按原事件、归属、播放引用、来源与原件内容比较，检查选择范围、异常及受影响的旧缓存。可复用同版证据，未验或有差异时注明输入、预期、实际结果与接收方。单端行为沿用各自契约。
- Python 改动运行 `uv run --locked python -B tools/quality.py --python-only`。跨仓联调或发布前先[安装工作台页面](docs/development.md#安装工作台页面)，运行 `uv run --locked python -B tools/quality.py` 核对 Python 和已安装成品。页面或契约变更在[工作台仓库](https://github.com/Virace/lol-audio-unpack-workbench)按其规范检查、构建、交接。发布前按[验证要求](PROJECT_STANDARD.md#验证)完成真实数据和入口复核。记录实际运行的检查、未通过项和证据边界。
- 原说明会误导使用或维护时，更新对应的项目说明及中英文指南。
- 接入工作台时按实际静态包、契约差异与 [HTTP 接入要求](PROJECT_STANDARD.md#工作台协议复核)核对，不以版本相同跳过检查。
- 项目可以独立从本地来源工作。`lau-web` 只接收显式校验的独立工作台包，换包后重启服务。`lau-dev --workbench` 的开发构建只用于当前进程，保留协议和页面校验，不覆盖安装。修改[共用词表与错误说明](docs/development.md#检索词与错误说明)后核对资源修订、独立导出和真实查询。保持无头服务和同源回环限制。命令行与工作台共用应用层和查找规则。原生实现留待单独决定。
- 正式打包按[固定多平台构建输入](docs/development.md#固定多平台构建输入)选定一次 Web 版本，重跑沿用原记录。仅更新 full 须复用已核实的原 Server 和依赖，保留旧成品。前端发布不触发主仓发布。
- [文档站](docs/doc-site.md)沿用 V3 的 VitePress 主题，默认 V4。V4 复用仓库中英文 README、指南与截图，V3 资料留在 `docs/v3/`。网站和文档可独立推送和部署，无需发软件版本。按本次授权执行，明确要求只看本地时不推送、不部署。
- 调研或讨论不授权写代码。没有实际入口时不编造安装、运行、测试或发布说明。仓库文档保持简明，外部资料记录取舍与证据。
- 中英文 README 和面向用户的指南用日常说法写清怎么操作、能得到什么。少用项目内部术语，必须用时，先用读者熟悉的话解释含义，再引入术语。只保留影响操作或结果的提醒，省去反复限定和防御性说明。技术分析和设计文档按专业读者的需要展开。
