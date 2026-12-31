# 命令行快速入门：从零查到并导出第一条语音

[文档目录](README.md) · [参数与 JSON](api/cli_api.md) · [媒体库与版本](audio-and-output.md) · [开发环境与源码构建](development.md) · [English](en/cli-package.md)

## 准备运行入口

下文用 Windows PowerShell 和国服 16.24 简体中文客户端查找亚索大招台词。先运行 `.\lau.exe` 查看版本和帮助。已发布的 pre.1 使用[旧路径写法](api/cli_api.md#旧脚本与升级)。以下示例适用于当前源码和新构建的便携包。

- Windows 在解压目录运行 `.\lau.exe`，Linux / macOS 换用 `./lau`。
- 从源码运行时，按[开发环境与构建](development.md)安装依赖，再把 `.\lau.exe` 换成 `uv run --locked lau`。命令行可单独运行。第三方 Python 包只提供 [Python API](api/python_api.md)。

命令帮助和错误说明默认跟随系统。要固定成简体中文，在当前 PowerShell 窗口执行 `$env:LAU_CLI_LANG = 'zh'`。改成 `'en'` 使用英文，`'auto'` 恢复自动选择。这个设置也影响 `lau` 自动生成的导出名称。`--locale zh_CN` 单独选择游戏的中文音频包。

## 先查事件

将 `$client` 换成游戏根目录、`Game` 子目录或 macOS 的 `League of Legends.app`。可以先用 `list locales` 确认已安装的配音。这些查询不会保存音频。

~~~powershell
$client = 'D:\Games\League of Legends'
$gameArgs = @('--game', $client, '--locale', 'zh_CN')
.\lau.exe list locales --game $client
.\lau.exe list champions 亚索 @gameArgs
.\lau.exe list skins Yasuo @gameArgs

# 原皮是 --skin 0。省略 --skin 会搜索所有皮肤。
$hits = .\lau.exe search Yasuo 大招 --skin 0 @gameArgs --json | ConvertFrom-Json
$hits.search
$hits.events | Format-Table name, category
~~~

`list skins` 每行显示可直接使用的 `--skin` 序号。在 JSON 里取 `skins[].skin`。例如亚索原皮的完整 ID 是 157000，命令里填 0。`search` 可用 `大招`、`R`、`ult`、`ultimate` 或当前客户端提供的技能名。

在这份客户端里，`search.slot` 为 `R`，识别出的技能名是“狂风绝息斩”。匹配到的 6 条事件包含 1 条施放语音、4 条播放音效和 1 条停止动作。想听台词就选以 `Play_vo_` 开头的那一条。切换游戏版本或皮肤时，请以自己实际查到的完整事件原名为准。

已知内部名但缺少英雄资料时，可以按事件原名片段查找，例如 `.\lau.exe list events Yasuo --skin 0 --contains YasuoR @gameArgs`。没有安装游戏时，先用 `.\lau.exe list versions` 查可选版本，再把 `$gameArgs` 中的 `'--game', $client` 换成 `'--cdn', '16.24'` 等实际可用的版本。见[来源与配音](api/cli_api.md#来源与配音)。

## 再选一条候选

同一个事件在游戏里可能关联多段录音。传入 `--event` 查看该事件关联的全部候选媒体 ID。

~~~powershell
$voice = $gameArgs + @('--champion', 'Yasuo', '--skin', '0', '--event', 'Play_vo_Yasuo_YasuoR_cast3D')
$result = .\lau.exe @voice --json | ConvertFrom-Json
$result.status
$result.candidates | Format-List id, locations
~~~

从上面的结果中选一个 ID（示例 ID 仅供参考，可能随游戏版本或音频语言变化）。确认它只有一个来源后，用 `--pcm` 查看音频参数。这一步不会播放或保存音频。

~~~powershell
$id = 1578307795
$picked = @($result.candidates | Where-Object id -eq $id)
if ($result.status -ne 'ok' -or $picked.Count -ne 1 -or $picked[0].locations.Count -ne 1) {
    throw '请先核对返回的状态、候选 ID 和具体来源'
}
$one = $voice + @('--select', $id)
$probe = .\lau.exe @one --pcm --json | ConvertFrom-Json
$probe.pcm
~~~

该样本返回单声道、`44,100 Hz`、`PCM16`，首块 `4,096` 帧。若同一媒体 ID 出现在多个音频包中（`locations` 不止一项），请按 [同 ID 多来源示例](api/cli_api.md#同号媒体) 传入 `--location` 明确指定。

## 试听或保存

**从游戏或 CDN 试听、另存或导出时，媒体库也会保存原件。** 便携包默认存到程序旁的 `output/`。要换库的位置，请在工作台设置存储位置。`--output` 只改这次导出的位置。

~~~powershell
# 直接通过系统音频设备试听
.\lau.exe @one --play

# 保存游戏原始 WEM（大厅音频请使用 .ogg 后缀）
.\lau.exe @one --wem ".\$id.wem"

# 解码并保存为通用 WAV 文件
.\lau.exe @one --wav ".\$id.wav"
~~~

`--play` 会先在内存中解码完整 WAV 再同步播放（Windows 使用默认音频设备，Linux 需要安装 `aplay`，macOS 调用系统自带的 `afplay`），播放超长背景音乐时等待时间与内存占用会相应增加。拿去剪辑软件使用时直接用 `--wav` 即可。单条保存要求目标父目录已存在，遇到同名文件会保留原文件并报错，不会静默覆盖。

导出整条事件时省去 `--select`。以下两条命令效果相同，选一条即可。

~~~powershell
.\lau.exe export Yasuo --skin 0 --event Play_vo_Yasuo_YasuoR_cast3D @gameArgs --output .\Yasuo-R --format wav
.\lau.exe @voice --export .\Yasuo-R --format wav
~~~

目录导出默认保留原件，`--format wav` 只把 WEM 转为 WAV。要把一条大厅 OGG 转为 WAV，请选定位置后用 `--wav 文件名.wav`。

[参数、配置和更新](api/cli_api.md) · [整库保存、离线导出与版本比较](audio-and-output.md)
