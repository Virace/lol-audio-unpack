# Lol Audio Unpack V4 文档

[返回项目主页](../README.md) · [English](en/README.md) · [V4 发行记录](https://github.com/Virace/lol-audio-unpack/releases) · [V3 文档](v3/docs/README.md)

当前源码和新便携包用 `lau web` 启动工作台，`lau` 查看命令和版本。已有 pre.1 请看[旧脚本与升级](api/cli_api.md#旧脚本与升级)。从源码运行工作台时，先[安装配套页面](development.md#安装工作台页面)。命令行和 Python API 可单独运行，第三方 Python 安装包仅包含 API。

| 想做什么 | 文档 |
| --- | --- |
| 切换中英文界面、试听、收藏和批量导出 | [本机声音工作台使用指南](workbench.md) |
| 比较两代的用法、命令和处理速度 | [V3 与 V4 对比](v3-v4.md) |
| 对比 V3、V4 通用包与 Rust 平台包的性能 | [三种配置实测对比](performance-comparison.md) |
| 用命令行查找、试听并导出第一条语音 | [命令行快速入门](cli-package.md) |
| 查完整 CLI 参数、JSON 输出与退出码 | [CLI 参数与返回值](api/cli_api.md) |
| 保存原件、离线导出、对比游戏更新前后的变化 | [媒体库、导出文件与版本](audio-and-output.md) |
| 在 Python 脚本中调用搜索、解码和审计 | [Python API](api/python_api.md) |
| 准备开发环境、安装或回退工作台、打包便携版和 Python 库 | [开发环境与构建](development.md) |
| 追踪一次查找请求怎样变成可读音频 | [查找、解包与应用架构](architecture.md) · [从“亚索大招”到一条语音](../HOW_IT_WORKS.md) |
| 复测性能基准与 Python 3.15 采样 | [复测 V4 性能](performance.md) |
| 预览和更新双版本文档网站 | [文档网站维护](doc-site.md) |

## 先看你手里有什么

| 已知信息 | 下一步 |
| --- | --- |
| 英雄和技能 | 用 `lau search Yasuo 大招` 找原始事件，区分施放语音、音效和停止动作 |
| 原始事件名 | 用 `lau list media Yasuo --event 原名` 查播放候选，一个事件可能对应多条录音 |
| 音频类型或媒体 ID | 用 `lau list media Yasuo` 浏览音频，缺少事件关系时也能使用 |
| 没有本地游戏 | 用 `lau list versions` 查可用版本，按 `--cdn 版本号` 选择 |
| 一份 V4 媒体库 | 用 `--library 目录` 在已保存范围内查找、试听或重新导出 |

界面和命令行提示可用简体中文或英文，也影响新导出的自动命名。游戏音频包单独选择。事件名和媒体 ID 可能随游戏版本或音频语言变化，挑选具体台词仍以试听为准。

维护者可继续查阅[产品说明](../PRODUCT.md)、[数据约束](../PROJECT_CONSTRAINTS.md)、[设计说明](../PROJECT_DESIGN.md)和[开发规范](../PROJECT_STANDARD.md)。
