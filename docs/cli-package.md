# 命令行快速入门：从零查到并导出第一条语音

[文档目录](README.md) · [参数与 JSON](api/cli_api.md) · [Python API](api/python_api.md)

> [!TIP]
> **普通用户无需配置 Python 环境**：直接从 Releases 下载对应系统的 `-cli` 或 `-full` 免安装便携包，解压后将下文命令中的 `uv run --locked lau` 替换为解压目录中的 `.\lau.exe`（Linux / macOS 为 `./lau`），即可跳过下方的源码安装章节，直接从[先查事件](#先查事件)开始。

在源码仓库的默认开发环境里，`lau` 和 `python -m lol_audio_unpack` 进入同一个[命令行入口](../lol_audio_unpack/__main__.py)。`lau` 和 `lau-web` 由[开发依赖](../tools/commands/pyproject.toml)注册。

**只运行 CLI，跳过 Node.js、npm 和前端构建即可。** 第三方库 `lol-audio-unpack` 只提供 [Python API](api/python_api.md)，wheel 和源码分发包均不带命令行或工作台。

## 从工作副本安装

目前只克隆主仓还不够。[uv 锁文件](../uv.lock)引用两个相邻的本地开发库。同号发行包也可能缺少开发接口。请准备配套源码，目录关系如下。

~~~text
工作目录/
├── lol-audio-unpack/       主仓，在这里运行下文的命令
├── league-tools/           解析 WAD、BIN、BNK 和 WPK，追踪事件引用
└── pyvgmstream/            解码音频，需备齐 vendor/vgmstream 子模块
~~~

最低 Python 版本为 3.15。下面使用 Windows x64、标准 CPython 和 uv。从启用了 MSVC C++ 工具链、Windows SDK、CMake 和 Ninja 的 Visual Studio x64 开发者 PowerShell 进入主仓根目录。

~~~powershell
$env:CMAKE_GENERATOR = 'Ninja'
uv sync --locked
uv tree --locked --depth 2
uv run --locked lau --help
~~~

运行时直接依赖 `league-tools` 和 `pyvgmstream`，前者还依赖 `xxhash`。即使只查名字，安装时也会装解码库。单独安装主仓 wheel 可能解析到同号旧库。

锁文件记录本地目录，不能固定里面的源码。更新同级库后重新安装改过的包。例如碰到缺少 `WAD.find_entries` 或 `BNK.recovery_issues`，先确认使用了配套源码，再执行对应命令。

~~~powershell
uv sync --locked --reinstall-package league-tools
uv sync --locked --reinstall-package pyvgmstream
~~~

## 对比 league-tools 性能

[整条流程的对照](performance.md)覆盖实际写库、导出、离线转码和工作台。以下命令只测应用读路径。

从同级源码安装 league-tools 2.1.0 默认使用 Python。Windows x64 的加速 wheel 另带 `_native.pyd`。若要比较两种后端和旧版，先在同级库的 `dist` 准备好对应 wheel。下面的 PowerShell 示例在主仓根目录执行，给每个包使用独立的空目录，保留当前环境的解码器和其他依赖。

~~~powershell
$client = 'D:\Games\League of Legends'
$packages = foreach ($tag in '2.0.1-py3-none-any', '2.1.0-py3-none-any', '2.1.0-cp310-abi3-win_amd64') {
    $target = ".temp/league-tools-bench/$tag"
    uv pip install --no-deps --target $target "../league-tools/dist/league_tools-$tag.whl"
    if ($LASTEXITCODE) { throw "安装失败 $tag" }
    $target
}
uv run --locked python -B tools/benchmark_league_tools.py $client @packages --rounds 3 --full
~~~

[基准](../tools/benchmark_league_tools.py)需要亚索原皮 `Play_vo_Yasuo_YasuoR_cast3D` 和媒体 `1578307795`，默认 `--locale zh_CN`。去掉 `--full` 可仅测这个事件的首块 PCM 和工作台目录。每个包先预热一次，再轮换顺序，每轮每个包使用独立进程。JSON 的 `packages` 记录实际后端、读取量和各项中位数，`rounds` 按包下标记录每轮毫秒数。首次请求从应用已导入后测起，重复请求取后续 11 次的中位数。工作台测服务端含事件目录及重复访问，不含浏览器和网络。

`--full` 另测全英雄和地图只读审计。预热时比对全部媒体位置和事件关联，每轮核对响应与诊断，耗时和 WAD 请求字节单列。未能解析的事件统计在 `results.totals` 中。此项不读全部媒体正文，不写入媒体库。计时不含结果摘要校验。

## 先查事件

把路径改成包含 `Game` 的客户端根目录。示例用国服 16.24 的中文语音包和默认皮肤。运行下面的命令只查英雄资料和事件名。

~~~powershell
$client = 'D:\Games\League of Legends'
$hero = @($client, '亚索', '--locale', 'zh_CN')
uv run --locked lau $client --locale zh_CN --champions 亚索
uv run --locked lau @hero --skins
$hits = uv run --locked lau @hero --search 大招 | ConvertFrom-Json
$hits.search
$hits.events | Format-Table name, category
~~~

这份客户端里，`search.slot` 是 `R`，技能名为“狂风绝息斩”。找到的 6 条事件里有 1 条语音、4 条播放音效和 1 条停止音效。选名字以 `Play_vo_` 开头的那一条。换版本或皮肤时，以自己查到的完整原名为准。

如果缺少本地英雄资料包，已知内部名时可以尝试 `uv run --locked lau $client Yasuo --locale zh_CN --events YasuoR`。资料包里的文本语言和音频语言分别见 `metadata_locale` 和 `locale`。

## 再选一条候选

~~~powershell
$voice = $hero + @('--event', 'Play_vo_Yasuo_YasuoR_cast3D')
$result = uv run --locked lau @voice | ConvertFrom-Json
$result.status
$result.candidates | Format-List id, locations
~~~

这条事件在国服 16.24.8476386 上有三个候选。下面选择其中一个 ID，先确认来源唯一，再探测首块 PCM。探测不播放，也不写入媒体库。

~~~powershell
$id = 1578307795
$picked = @($result.candidates | Where-Object id -eq $id)
if ($result.status -ne 'ok' -or $picked.Count -ne 1 -or $picked[0].locations.Count -ne 1) {
    throw '请先核对返回的状态、候选 ID 和来源'
}
$one = $voice + @('--select', $id)
$probe = uv run --locked lau @one --pcm | ConvertFrom-Json
$probe.pcm
~~~

样本返回单声道、44,100 Hz、PCM16，首块 4,096 帧。有多个位置时，按[同号媒体示例](api/cli_api.md#同号媒体)查看来源，再明确指定 `--source`。

## 试听或保存

按需选一行执行。**从客户端播放或导出都会在本机媒体库保留所选原件。** 默认存储位置是程序旁的 `output` 目录，源码运行时在仓库根目录下。若程序在 C 盘且尚未配置存储位置，先用[指定目录建库再离线导出](audio-and-output.md#保存当前版本的音频)的方式。

~~~powershell
uv run --locked lau @one --play
uv run --locked lau @one --wem ".\$id.wem"
uv run --locked lau @one --wav ".\$id.wav"
~~~

`--play` 先在内存中解码完整 WAV，再同步播放。Windows 用默认音频设备，Linux 需要 `aplay`，macOS 用 `afplay` 播放临时 WAV。长音乐的等待时间和内存占用会增加。要剪辑可直接用 `--wav`，单条保存要求父目录存在，已有同名文件会保留并报错。

如果只想拿到这次施放的所有候选，省去 `--select`，直接导出整个事件。

~~~powershell
uv run --locked lau @voice --export .\Yasuo-R --format wav
~~~
