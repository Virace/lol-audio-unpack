# 复测 V4 性能

[文档目录](README.md) · [V3 和 V4 的实测](v3-v4.md) · [开发环境与构建](development.md) · [基准脚本](../tools/performance/)

按[开发环境与构建](development.md)安装源码和两个配套库。以下命令从仓库根目录运行，使用 Windows x64、标准 CPython 3.15 和本地国服客户端，语言为 `zh_CN`。每组需要空的新路径。程序会保留原件、导出、配置和逐轮记录，**不要指向工作中的媒体库或个人导出目录**。分组串行运行，勿同时构建、迁移或运行另一组基准。记录操作系统、CPU、输入和输出卷、客户端构建及三个项目的修订和未提交改动。

V4 从 `pyvgmstream` 0.2.0 起使用 `wwise-vorbis-v1`。安妮、亚索的 PCM16 基准由[独立原生程序 wem-reference](https://github.com/Virace/pyvgmstream/tree/v0.2.0/docs/wav-reproduction)从已核实的原件生成，忽略循环。V3 保留历史 Windows 摘要。发现不符时先核对原件、解码规则和逐帧差异，不能用被测程序的输出替换预期。

~~~powershell
$client = 'D:\Games\League of Legends'  # 含 Game 的目录
$run = '.temp/performance-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
$bench = 'tools/performance'
uv run --locked python -B "$bench/run.py" $client "$run/v4" --rounds 4
uv run --locked python -B "$bench/analyze.py" "$run/v4"
uv run --locked python -B "$bench/interactive.py" $client "$run/interactive" --rounds 8
uv run --locked python -B "$bench/loopback.py" $client "$run/http" --rounds 8
uv run --locked python -B "$bench/run.py" $client "$run/workbench" --tasks web web-wav web-large --rounds 4
uv run --locked python -B "$bench/analyze.py" "$run/workbench"
~~~

## 任务与计时范围

- `run.py` 默认跑 `--tasks export library`。每个版本先预热一轮，正式轮轮换起始版本，所有轮都用新目录。普通 CLI 墙钟从启动独立 Python 进程前测到其退出。测试期间不清空系统文件缓存，使用新输出目录不等同于冷盘测试。
- `export` 从客户端导出 Annie、Zilean、Rammus、Trundle 全皮肤各类游戏内 WEM，再从**该轮已取得的原件**离线输出 Annie 的 PCM16 WAV。V4 同时保留增量媒体库记录。两代按英雄、媒体 ID、重数和完整内容核对 WEM。对已归档的两个 16.24 构建，WAV 逐代核对完整 PCM 摘要，跨代比较编号、重数、声道、采样率、位宽和帧数。其他构建仍要求两侧全部内容一致，换版后需先独立核实新样本。
- `library` 依次执行首次 `--collect` 建库、同版重跑与本次基线核对。检查新写、复用、不可用、内容和事件，不单凭成功退出码代替文件校验。V4 允许有明确诊断的部分完成，但媒体文件不得缺失。
- `--tasks web` 单独测工作台批量保存和导出，各测首次和同目录再次执行。计时包括工作台绑定来源和执行请求，排除进程启动、HTTP 和浏览器。工作台按内容合并重复项，最终文件数与 CLI 普通导出可能不同。
- `--tasks web-wav web-large` 从客户端分别取安妮、亚索全部游戏内音频条目，以 PCM16 批量导出并合并相同内容，再向同一目录重复导出。可只选一项或与 `web` 同组运行。与服务使用相同的批量执行入口，含实际解码进程的创建与收回。检查增量库原件、实际导出文件和每条明细，展开合并引用逐条核验。安妮的完整 PCM 集合及重复次数与 V4 CLI 共用独立摘要。亚索按媒体 ID 核对文件头、全部 PCM 和整份文件，与 `large-wav` 共用完整摘要。四轮含预热的单版本亚索测试需预留约 5 GB 空间。
- `--tasks large-wav` 对亚索全皮肤先从客户端直出 PCM16 WAV，再从同轮已取得的本地媒体库离线导出到新目录。逐项核实来源、原件、音频参数、完整 PCM 与文件，分别记录客户端直出与离线库导出两项耗时。16.24.8476386 的 2,510 份 WAV 每份输出目录合计约 896 MB，包含预热的四轮单版本需要约 10 GB。此组用于验证大批量多进程解码的收益与启动开销。
- `interactive.py` 另测 CLI 启动、亚索原皮目录、参数探测、搜索、客户端直连与离线库试听、跳转、保存单条原件和本地库检索，样本使用媒体 `1578307795`。每轮使用独立进程、配置和库。应用内部若干计时从同一执行起点累计，不能直接相加。试听首块指交给服务端写回调的 PCM 数据，不含声卡实际出声延迟。
- `loopback.py` 需要先[安装配套工作台页面](development.md#安装工作台页面)，比较时记录 Server 与 Web 版本。每轮从新配置启动独立工作台进程，使用 127.0.0.1 的自动端口。依次取首页、目录、试听标识、首个 4,096 帧 PCM16、整条 WAV 和跳转区间，释放标识后复查目录，重新登记并再次试听同一条，核对完整 WAV 一致，最后关闭本轮私有进程。分别计单次 HTTP 请求与启动至首块的累计时间。首页只取 HTML，不运行页面脚本，也不计浏览器握手、词表加载或声卡延迟。
- `environment.json` 记录各版本实际代码来源和加载的扩展，`runs.jsonl` 记录各轮耗时及结果，`verified.json` 只在全组核验通过后生成。用 `analyze.py` 生成一次 `analysis.json`。中位数、最小值、最大值、绝对中位差（MAD）不含轮号 0。两列中位数之差与逐轮配对差的中位数分开记录。正的节省量表示右侧版本更快。对照应先核对工作量，再看差值能否跨轮复现和占整次耗时多少。不同组的最快轮不能拼成一次流程。

## 综合耗时

对照[预览版实测](v3-v4.md#预览版综合实测)时，用 `run.py` 在同一轮测完要比较的任务。每个版本分别加载对应的源码和依赖，核对 `environment.json` 中的实际路径。先确认 `verified.json` 已生成，再按 `runs.jsonl` 中的版本和正式轮号分组。每项取一次 `seconds`，逐轮相加后取中位数。耗时降幅为 1 减去新旧中位数之比，加速比为旧中位数除以新中位数。

| 比较范围 | 运行参数 | 每轮计入的任务 |
| --- | --- | --- |
| V3 与 V4 共用的导出流程 | `--tasks export indexed` | `wem` 和 `wav`。已有索引时用 `indexed` 替代 V3 的 `wem` |
| 两个 V4 版本的七项批量任务 | `--tasks export library web-wav` | `wem`、`wav`、`first`、`repeat`、`compare`、`web_wav`、`web_wav_hit` |

CLI 计时已含进程启动，工作台计时已含解码任务。不要再加内部阶段计时或单独测得的内存转码时间。估算每轮另做一次全量审计的开销时，将独立测试中同号正式轮的审计毫秒数换成秒，再与该轮七项用时相加。单独标明这是组合估算。

## V3 对照与整库

另备 `v3.11.1` 源码和它自己的解释器、匹配的旧依赖。V3 直接运行其模块入口，不要求它安装 V4 或 Python 3.15。V3 基准会在本轮子目录内创建文件，不复用个人索引。路径按实际位置替换。

~~~powershell
$v3 = @('--v3-src', 'D:\V3\src', '--v3-python', 'D:\V3\.venv\Scripts\python.exe')
uv run --locked python -B "$bench/run.py" $client "$run/pair" --tasks export indexed --rounds 4 @v3
uv run --locked python -B "$bench/analyze.py" "$run/pair"
~~~

V3 四英雄运行 `update extract`，不取大厅，不过滤音频类型，跳过事件。另以同一轮的输入索引在新输出目录仅跑 `extract`，索引复制不计时。V4 无需这一步。离线转码都从准备好的原件开始。两代解释器、产品工作量及交付结构不同，比较的是拿到成品的时间。

整库涉及数十万份文件。先核对卷上空间，仅 V4 原件就可能接近 8 GB，另有清单、分配单元和 V3 输出。以下命令可分别执行。

~~~powershell
uv run --locked python -B "$bench/full.py" "$client\Game" "$run/full" first repeat compare
uv run --locked python -B "$bench/whole.py" "$run/full" "$run/whole" @v3
uv run --locked python -B "$bench/full.py" "$client\Game" "$run/full" export
~~~

`full.py` 用 `--all-champions --all-maps --summary --progress`，固定库摘要作业数为 1。当前全选包括已核实的经典模式英雄和多阶段皮肤。复测旧数据时可重复传入 `--target` 固定英雄和地图名单，还要核对皮肤编号和音频位置。可在另一新目录加 `--target map:22` 单测压力场景，或用 `--source`、`--package` 指定 V4 源码和独立依赖。首次后可在同一目录分别补跑一次 `repeat`、`compare` 和 `export`。每次保留命令、源码摘要、CLI 原始结果和逐目标进度。

`whole.py` 从本次完整 V4 清单取精确英雄和地图名单，用 V3 `update extract` 保留默认事件处理，禁用大厅，包含全部游戏内类型。运行后逐份回读两侧的原件，按目标、ID、长度、SHA-256 及各自出现次数逐项比对。V3 的导出目录与 V4 的 `--collect` 媒体库用途不同，音频引用条目数、去重后的原件数与实际不同台词数需要分开统计。

需要对照拿到整套独立 WEM 文件的用时再跑 `export`。它从客户端另建增量库并导出全部 WEM，先前建立的 `--collect` 库仅供计时结束后做交叉核验。在 16.24 上这一步还需要约 17 GB 以上空间。脚本按目标比对音频条目、原件及导出的 WEM 文件（包含同 ID 多来源后缀）。若复核中途打断，保留全部输出目录，改用 `verify-export` 单独完成校验。

两组以上整库测试在相同输入、选择和步骤下完成后，趁原件与清单仍在原位，运行以下命令。各输入目录的末级名称必须不同。

~~~powershell
uv run --locked python -B "$bench/compare_full.py" "$run/checked" "$run/full" "$run/full-other"
~~~

脚本核实每份版本库清单的完整摘要、实际执行顺序、每个目标的工作量与状态、整份 CLI 输出和导出核验结果，生成 `comparison.json` 和逐目标的 `targets.csv`。比较 CLI 输出时仅剔除两级计时字段，并将每轮的库路径与导出路径转为相对路径，保留来源、目标顺序、事件和全部诊断。插桩组标有 `instrumented`，仅用于定位阶段耗时。一次整库运行的总时长只代表单轮结果，不能把各个目标视作多轮独立重复测试。

## 对比 league-tools 性能

上文流程覆盖完整写库、导出、离线转码和工作台，下面的脚本则专门测量应用层的只读解析路径。

当前源码使用 `league-tools` 3.0 的原生接口。复测[旧版通用包和 Rust 平台包](performance-comparison.md)时需使用对应的历史主仓和依赖。以下 Windows x64 示例在主仓根目录运行，直接使用 PyPI 发行包。对比多个构建时可把它们各自的安装目录追加到 `$packages`，共用主仓环境的解码器。

~~~powershell
$client = 'D:\Games\League of Legends'
$target = '.temp/league-tools-bench/' + (Get-Date -Format 'yyyyMMdd-HHmmss')
uv pip install --no-deps --target $target 'league-tools==3.0.1'
if ($LASTEXITCODE) { throw "安装失败 $target" }
$packages = @($target)
uv run --locked python -B tools/benchmark_league_tools.py $client @packages --rounds 3 --full
~~~

[benchmark_league_tools.py](../tools/benchmark_league_tools.py) 默认使用 `--locale zh_CN`，测试亚索原皮事件 `Play_vo_Yasuo_YasuoR_cast3D` 与媒体 `1578307795`（去掉 `--full` 可只测该事件的首块 PCM 与工作台目录加载）。每个包先预热一轮，随后轮换执行顺序，每轮均为独立进程。输出 JSON 中的 `packages` 记录实际加载的后端、WAD 读取字节数及各项中位数，`rounds` 按包下标记录每轮毫秒数。首次请求从应用模块导入完成后起算，重复请求取后续 11 次的中位数；工作台项目仅测服务端生成含事件目录及重复访问的耗时，不含浏览器与网络。

加上 `--full` 会额外测试全英雄和地图的只读审计：预热时比对全部音频条目与事件关联，每轮核对响应和诊断，耗时与 WAD 读取字节数单独列出，未能解析的事件汇总在 `results.totals` 中（不读取全部音频正文，不写入媒体库，计时不含结果摘要校验）。

## 依赖对照和改动前后对照

先按上方 [对比 league-tools 性能](#对比-league-tools-性能) 中的方式准备好 `$packages`。如需对照本地构建，先将 `$wheelDir` 设为存放 wheel 的目录，再用 `uv pip install --no-index --find-links "$wheelDir" --no-deps --target "$run/auto" 'league-tools==3.0.1'` 单独验证当前平台的 wheel 选择结果，查看实际导入的 `native` 路径。只读全库审计仍使用 `tools/benchmark_league_tools.py --full`。

~~~powershell
uv run --locked python -B "$bench/run.py" $client "$run/deps" --rounds 6 --packages @packages
uv run --locked python -B "$bench/run.py" $client "$run/read" --rounds 6 --tasks recheck --reference "$run/full" --packages @packages
uv run --locked python -B "$bench/run.py" $client "$run/change" --rounds 4 --baseline 'D:\V4-before' --tasks export library web
uv run --locked python -B "$bench/run.py" $client "$run/wav" --rounds 4 --baseline 'D:\V4-before' --tasks large-wav web-wav
uv run --locked python -B "$bench/analyze.py" "$run/deps" "$run/read" "$run/change" "$run/wav"
~~~

`recheck` 需要保留已完成 `full.py first repeat compare` 的同版基准目录及固定库。轮换不同包或源码对同一份库执行只读核对，复用原来的目标范围。逐轮验证每个位置的内容状态，除耗时外整份 CLI 结果必须与参考组相同，包括目标顺序、事件、诊断和实际请求。此项没有重新建库或另存可见文件。

`--baseline` 需要含 `lol_audio_unpack` 的旧版 V4 源码根目录，使用与当前 V4 相同的解释器和依赖。每次只对照一个变量。不要以解析库局部加速比例估算建库、导出或转码收益。

## 耗时归因

~~~powershell
uv run --locked python -B "$bench/run.py" $client "$run/stages" --mode stages
uv run --locked python -B "$bench/run.py" $client "$run/v3-stages" --mode stages --tasks export indexed @v3
uv run --locked python -B "$bench/run.py" $client "$run/sample" --mode sample
uv run --locked python -B "$bench/run.py" $client "$run/threads" --mode threads
uv run --locked python -B "$bench/run.py" $client "$run/full-profile" --mode threads --tasks recheck --reference "$run/full"
uv run --locked python -B "$bench/analyze.py" "$run/stages" "$run/v3-stages" "$run/sample" "$run/threads" "$run/full-profile"
~~~

诊断组只运行一次。阶段计时在独立子进程包裹调用，记录调用次数、含子阶段和扣除子阶段的时间。主线程的独占时间仍可能包含等待，工作线程时间不能加到主线程。可给 `full.py` 加 `--stages` 单独测完整流程。应用内部接口变化时同步核对 `stages.py`。

V4 采样用 Python 3.15 自带的 `profiling.sampling`，墙钟模式，目标 500 Hz。`sample` 测主线程，`threads` 同时采集各线程，含正在等待任务的线程。对 WAV 任务还启用 `--subprocesses`，按实际采到的子进程分别回放。父进程有采样器报告的错误率，子进程只记录实际取得的样本。通过 `stages` 的 `decoder_processes` 检查解码作业数量和子进程耗时，不能把父进程等待当成解码时间。回放会生成 HTML 火焰图。采样或插桩时间都不作为宣传用时。短任务、原生函数及 I/O 等待需结合实际入口和计时交叉判断。
