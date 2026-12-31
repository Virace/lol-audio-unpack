# Python API

[文档目录](../README.md) · [开发环境](../development.md) · [CLI 参数与结果](cli_api.md) · [应用架构](../architecture.md) · [English](../en/api/python_api.md)

V4 当前的 Python 调用入口是 [`lol_audio_unpack.app`](../../lol_audio_unpack/app/__init__.py) 导出的 `Request` 和 `run`。CLI 与 Python 共用查找和交付逻辑。下面按当前 V4 源码说明用法。集成时建议按 [uv.lock](../../uv.lock) 固定主仓配套的原生依赖版本。

## 从技能名查到首块 PCM

在项目环境中运行。把 `client` 改成本机客户端根目录或它的 `Game` 子目录。示例选定国服 16.24 的一条录音，媒体 ID 可能随游戏版本或音频语言变化，请先核对查询结果。整个例子不播放、不导出、不入库。

~~~python
from dataclasses import replace
from pathlib import Path

from lol_audio_unpack.app import Request, run

client = Path(r"D:\Games\League of Legends")
hero = Request(client=client, champion="亚索", locale="zh_CN")

hits = run(replace(hero, search="大招"))
if hits["status"] != "ok":
    raise RuntimeError(hits.get("error", hits["status"]))
print(hits["search"])
for event in hits["events"]:
    print(event["name"], event["category"])

name = "Play_vo_Yasuo_YasuoR_cast3D"
if not any(event["name"] == name for event in hits["events"]):
    raise LookupError("请从本次搜索结果中选择事件")

voice = replace(hero, event=name)
result = run(voice)
if result["status"] != "ok":
    raise RuntimeError(result.get("error", result["status"]))
for candidate in result["candidates"]:
    print(candidate["id"], [loc["source"] for loc in candidate["locations"]])

media_id = 1578307795
locations = [
    loc
    for row in result["candidates"] if row["id"] == media_id
    for loc in row["locations"]
]
if len(locations) != 1:
    raise LookupError("请核对本版的媒体 ID 和具体来源")

one = replace(voice, select_ids=[media_id], source=locations[0]["source"])
probe = run(replace(one, pcm=True))
if probe["status"] != "ok":
    raise RuntimeError(probe.get("error", probe["status"]))
print(probe["pcm"])
~~~

`hero` 和 `one` 是用来派生请求的模板。传入 `run` 时要补齐查询方式和交付动作。每次调用都重新确认来源和选择，不会持有上次查询打开的游戏文件。上例中的三次调用各自计时。

## Request 的常用字段

[`Request`](../../lol_audio_unpack/app/request.py) 只接受关键字参数。路径传 `pathlib.Path`，编号传整数，多选字段即使只有一项也传列表或元组。

| 目的 | 字段与示例 |
| --- | --- |
| 指定来源 | `client=Path(...)` 必填。`offline=True` 时该路径指向已保存的库、版本或目标。音频语言由库决定，省略 `locale`，从客户端请求切换时用 `locale=None` |
| 选择语言 | `language="en"` 选择英文提示，`naming_language="en"` 选择英文自动命名。两项分别接受 `"zh"` 和 `"en"`，各自默认 `"zh"`，不读取浏览器、系统或 `LAU_CLI_LANG` |
| 选单个对象 | `champion="Yasuo", skin_ids=[0], locale="zh_CN"` 或 `map=11` |
| 查名单或皮肤 | `champions=""` 列全部，`champions="亚索"` 搜名单，`champion="Yasuo", skins=True` 查皮肤 |
| 查名称或候选 | `search="大招"`、`events="YasuoR"`、`event=完整原名`、`media=True` 四选一。`events=""` 列出全部事件名，`None` 表示未选此模式 |
| 限定范围 | `category="Yasuo_Base_VO"`、`ownership=True`、`all_skins=True`、`lobby=True` 按需要使用 |
| 指定单条 | `select_ids=[媒体编号]`，同 ID 多来源时加 `source=位置记录["source"]` |
| 播放或保存单条 | `pcm=True` 探测，`play=True` 播放，`wem=Path(...)` 或 `wav=Path(...)` 保存；`sample_format="pcm16"` 为默认值 |
| 批量选择 | `all_champions=True` 选取 `champions=""` 列出的全部英雄和皮肤，普通与已核实的经典模式分开处理。可加 `all_maps=True` 选全部地图。只选指定目标用 `target=["Yasuo:0", "Jade_Wukong:*", "map:11"]` |
| 批量导出文件 | `export=Path("clips"), format="both", group_type=True`。Python 需显式传导出目录 `Path`（CLI 省略目录时的默认路径由命令行入口补全） |
| 审计、入库或核对 | `audit=True`、`collect=Path("Library")` 或 `compare=旧版目录`。入库和核对支持 `jobs` 及 `snapshot` |
| 控制明细 | `summary=True` 用于媒体目录或批量任务，`changes_only=True` 用于核对，两者互斥 |

`Request` 沿用原有选择规则。单英雄默认原皮，`all_skins=True` 选择全部皮肤，`lobby=True` 另加大厅。[新命令](cli_api.md#选范围)的整位英雄默认范围只用于终端。脚本传 `skin_ids`、`select_ids` 和 `target`，不要把结果中的派生字段 `skin`、`select` 或整份 `request` 直接当构造参数。

例如 `run(replace(hero, language="en", search="大招"))` 使用英文提示，仍查国服中文音频。若需要按目录整理并使用描述性文件名，在导出请求中同时传 `organized=True, descriptive=True, naming_language="en"`。本地资料语言见 `metadata_locale`，可能是 `default`。

## run 的返回值与异常

~~~text
run(request, on_progress=None, *, wav_buffer=None, on_pcm=None)
~~~

[`run`](../../lol_audio_unpack/app/run.py) 同步执行，返回字典。先检查 `status`，再按任务读字段。返回值中可能有 `Path`，如需序列化可用 `json.dumps(result, ensure_ascii=False, default=str)`。

项目标记的校验异常带有 `exc.error_code` 和 `exc.error_params`。进入执行流程后，同名字段与可读的 `error` 一起出现在失败结果或逐项明细中。例如多个音频包缺选时返回 `audio_locale_required` 和 `choice="locale"`，指定的音频包不存在时返回 `audio_locale_unavailable`。按错误码判断，具体参数见[命令行返回值](cli_api.md#读取结果)。技能查询还要检查 `search.status`，其中 `unknown` 表示未识别输入，`no_match` 表示识别了技能但没有相应事件。

| 情况 | 调用方如何处理 |
| --- | --- |
| 请求校验失败 | 捕获 `ValueError`，修正冲突参数。构造 `Request` 时不会执行全部校验 |
| 文件缺失、查询失败或解码异常 | 正常执行路径会返回 `failed` 或 `partial`，检查 `error` 和已交付项 |
| 需要补选 | 检查 `choice`，可能是 `champions`、`locale`、`category`、`source` 或 `skin`。CLI 会把它转成参数提示 |
| 多目标部分完成 | 逐项查看 `targets`，按 `target`、`status`、`error` 和 `batch` 处理。可用结果不必丢弃 |
| 全选核对时名单变化 | 查看 `target_changes` 的 `previous_only` 和 `current_only`。后者标为 `skipped`，没有对应的 `batch`，内容统计只涵盖两侧共有的目标 |
| 执行时收到中断 | 检查 `cancelled` 和已完成项。已发布的文件会保留 |

## 审计和进度通知

沿用上例的 `client` 和导入。回调同步接收字典，应尽快返回，避免在里面阻塞或抛异常。多目标有 `start` 和 `done`，较长的媒体任务可能有 `media`，整个请求结束时有 `finished`。是否成功以返回结果为准。

~~~python
def report(event):
    print(event["phase"], event.get("target"), event.get("status"))


audit = run(
    Request(
        client=client,
        locale="zh_CN",
        target=["Yasuo:0", "Annie:0"],
        audit=True,
        summary=True,
    ),
    on_progress=report,
)
print(audit["status"], audit.get("totals"), audit.get("error"))
~~~

指定 `category` 后，单目标审计摘要的 `relations["missing_media"]` 仍统计有播放引用未定位的事件声明数。比较时查看 `event_counts` 中的 `unverified`。即使原件一致，事件依据不全也会返回 `status="partial"`。

英雄事件的 `category` 取自原始声明。确定文件来源请读 `candidates[].locations[]` 的 `wad` 和 `path`。同一个 VO 事件可以同时引用所选配音包的语音和主包里的音效。

## 读取音频字节

`pcm=True` 只在结果中报告音频参数。要把声音交给自己的播放器，可以给 `run` 传入以下两个参数之一。请求需选中一条媒体，不能再指定批量任务、播放或文件保存。**从客户端调用这两种接口都会增量保存原件**，离线读取使用已有原件。

| 传给 `run` 的参数 | 数据与生命周期 |
| --- | --- |
| `wav_buffer=buffer` | 用空的 `io.BytesIO()` 接收完整 WAV，成功后用 `buffer.getvalue()` 取字节。也可传入只能顺序写入的二进制流，`write(data)` 须返回实际写入的字节数。调用方负责刷新和关闭 |
| `on_pcm=callback` | 回调签名为 `callback(stream, block, check)`。先消费已经读出的首块 `block`，再用 `stream.read_frames(4096)` 继续。可调用 `check()` 检查源文件是否发生变化。回调返回后解码器关闭 |

写入器会续写未写完的块，核对尾块和总帧数。仅在 `status == "ok"` 时使用完整 WAV，失败时调用方提供的流可能已经收到部分字节。自行接管 PCM 流时，消费多少帧由回调决定。详见[单条交付实现](../../lol_audio_unpack/app/delivery.py)。
