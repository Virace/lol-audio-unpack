# 命令行快速入门：从零查到并导出第一条语音

[文档目录](README.md) · [参数与 JSON](api/cli_api.md) · [媒体库与版本](audio-and-output.md) · [开发环境与源码构建](development.md) · [English](en/cli-package.md)

## 准备运行入口

配置了发行公钥的便携包会在后台检查本体版本。有新版时，交互终端以黄色显示版本和下载地址，需手动下载。短命令不等联网，可能来不及提示。`--progress` 和重定向的错误流不显示更新提示。当前预览包还没有正式更新源，请从 Releases 获取新版本。

- **免安装便携包（推荐）**：从 Releases 下载对应系统的 `-cli` 或 `-full` 压缩包并解压。Windows 在解压目录直接运行 `.\lau.exe`，Linux / macOS 运行 `./lau`。
- **克隆仓库从源码运行**：按 [开发环境与构建](development.md) 安装 Python 3.15 与配套依赖后，将下文示例中的 `.\lau.exe` 替换为 `uv run --locked lau`（仅使用 CLI 无需安装 Node.js 或构建前端；第三方 Python 包 `lol-audio-unpack` 仅提供 [Python API](api/python_api.md)，不含命令行）。

下文以 Windows PowerShell 和国服 16.24 简体中文客户端为例，一步步查到亚索的大招台词并导出音频。

命令帮助和错误说明默认跟随系统。要固定成简体中文，在当前 PowerShell 窗口执行 `$env:LAU_CLI_LANG = 'zh'`。改成 `'en'` 使用英文，`'auto'` 恢复自动选择。这个设置也影响 `lau` 自动生成的导出名称。`--locale zh_CN` 单独选择游戏的中文音频包。

## 先查事件

把 `$client` 改成包含 `Game` 子目录的英雄联盟客户端根目录（也可直接传 `Game` 目录或 macOS 的 `League of Legends.app`）。下面的命令只读取本地英雄名单和事件声明，不会写出任何文件：

~~~powershell
$client = 'D:\Games\League of Legends'
$hero = @($client, '亚索', '--locale', 'zh_CN')

# 按关键词查本地英雄名单与内部名
.\lau.exe $client --locale zh_CN --champions 亚索

# 查看该英雄的皮肤与炫彩序号（默认查询 0 号原皮）
.\lau.exe @hero --skins

# 两种提示语言都可用 大招、R、ult、ultimate 或本地技能名
$hits = .\lau.exe @hero --search 大招 | ConvertFrom-Json
$hits.search
$hits.events | Format-Table name, category
~~~

在这份客户端里，`search.slot` 为 `R`，识别出的技能名是“狂风绝息斩”。匹配到的 6 条事件包含 1 条施放语音、4 条播放音效和 1 条停止动作。想听台词就选以 `Play_vo_` 开头的那一条；切换游戏版本或皮肤时，请以自己实际查到的完整事件原名为准。

若客户端缺少本地英雄资料包、但已知英文内部名，可直接按原始事件名子串筛选，例如：`.\lau.exe $client Yasuo --locale zh_CN --events YasuoR`（返回结果中的 `metadata_locale` 和 `locale` 分别表示文本资料语言与音频语言）。

## 再选一条候选

同一个事件在游戏里可能关联多段录音。传入 `--event` 查看该事件关联的全部候选媒体 ID：

~~~powershell
$voice = $hero + @('--event', 'Play_vo_Yasuo_YasuoR_cast3D')
$result = .\lau.exe @voice | ConvertFrom-Json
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
$probe = .\lau.exe @one --pcm | ConvertFrom-Json
$probe.pcm
~~~

该样本返回单声道、`44,100 Hz`、`PCM16`，首块 `4,096` 帧。若同一媒体 ID 出现在多个音频包中（`locations` 不止一项），请按 [同 ID 多来源示例](api/cli_api.md#同号媒体) 传入 `--source` 明确指定。

## 试听或保存

**从游戏客户端播放或导出时，媒体库也会保存原始音频。** 便携包默认使用程序旁的 `output/`。系统盘和个人目录都可用。搬走整个程序目录即可带走默认数据，另选的目录需自行携带。另选目录建库后离线导出见[保存当前版本的音频](audio-and-output.md#保存当前版本的音频)。

~~~powershell
# 直接通过系统音频设备试听
.\lau.exe @one --play

# 保存游戏原始 WEM（大厅音频请使用 .ogg 后缀）
.\lau.exe @one --wem ".\$id.wem"

# 解码并保存为通用 WAV 文件
.\lau.exe @one --wav ".\$id.wav"
~~~

`--play` 会先在内存中解码完整 WAV 再同步播放（Windows 使用默认音频设备，Linux 需要安装 `aplay`，macOS 调用系统自带的 `afplay`），播放超长背景音乐时等待时间与内存占用会相应增加。拿去剪辑软件使用时直接用 `--wav` 即可；单条保存要求目标父目录已存在，遇到同名文件会保留原文件并报错，不会静默覆盖。

如果不想逐条挑选，而是想把这条事件关联的全部候选语音一次性导出为 WAV，省去 `--select` 改用 `--export` 即可：

~~~powershell
.\lau.exe @voice --export .\Yasuo-R --format wav
~~~

更多多位英雄批量导出、整库备份、游戏更新差异对比与纯离线检索用法，请继续阅读 [CLI 参数与返回值](api/cli_api.md) 和 [媒体库、导出文件与版本](audio-and-output.md)。
