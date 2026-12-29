# 克隆仓库运行、开发环境与构建

[文档目录](README.md) · [命令行入门](cli-package.md) · [工作台使用](workbench.md) · [性能复测](performance.md) · [English](en/development.md)

本文面向克隆仓库通过 `uv` 运行、修改代码或打包分发的开发者。普通用户直接下载免安装便携包即可，见 [README](../README.md#下载便携包)。

## 克隆仓库与源码目录

V4 要求 **Python 3.15+**（默认标准 CPython），使用 [uv](https://docs.astral.sh/uv/getting-started/installation/) 管理环境与启动入口。

只需克隆 LAU。下方命令按 [uv.lock](../uv.lock) 从 PyPI 安装 [league-tools 3.0.1](https://pypi.org/project/league-tools/3.0.1/)、[lol-audio-event-semantics 0.1.0](https://pypi.org/project/lol-audio-event-semantics/0.1.0/) 和 [pyvgmstream 0.3.0](https://pypi.org/project/pyvgmstream/0.3.0/)。Windows x64、Linux x86_64 和 macOS arm64 可使用这三个库的预编译包。

工作台依赖组 `workbench` 还包含 `riotmanifest` 3.0.0 和 `urllib3`。开发环境和打包环境自动安装。第三方 Python 包不带这两项。

如果本地仍使用缺少 macOS arm64 预编译包的旧锁文件，请更新到当前仓库的 `uv.lock` 后重新执行 `uv sync --locked`。

## 安装 Python 依赖并启动 CLI

从旧环境切换时先停止运行中的 LAU，避免原生扩展被占用。

~~~powershell
uv sync --locked
uv run --locked lau --help
~~~

[开发依赖](../tools/commands/pyproject.toml)注册三个命令。`lau` 对应 `python -m lol_audio_unpack`。`lau-web` 和 `python -m lol_audio_unpack.web` 转发给 `lau web`。`lau-dev` 专供源码调试。

`uv run --locked lau` 不带参数会显示本机版本和帮助。用 `uv run --locked lau config get --show-origin --json` 查看实际默认值及来源。两条命令都无需联网或打开游戏。命令行和工作台共用 `config/settings.json`。联调配置时可在启动前设置 `LAU_CONFIG_DIR`，它只改变配置目录。

## 调试与自动刷新

在 LAU 根目录按需选一行。打开终端打印的本机地址，按 Ctrl+C 停止。`--port 0` 会自动选择空闲端口，重载后沿用该端口。

~~~powershell
# 用已安装的工作台调试后端
uv run --locked lau-dev

# 只调试接口和试听流，无需安装页面
uv run --locked lau-dev --headless --port 0

# 同时修改前端和后端，换成你自己的工作台项目根目录
uv run --locked lau-dev --workbench "D:\Projects\lol-audio-unpack-workbench" --port 0
~~~

使用 `--workbench` 前，在可信的配套工作台源码目录用 Node.js 24 和工作台指定的 aube 2.13.0 运行一次 `aube install --frozen-lockfile`。该选项会执行这个项目的 Vite 配置，直接在内存中构建和校验页面，无需预装静态包。前端改动会触发重建，失败时保留上一份可用页面。它不会改写工作台的 `dist/`、`release/` 或 LAU 已安装的页面。

修改 LAU 里的 Python 或 JSON 资源会重启服务。有任务、迁移或原件保存正在进行时会等它们结束。浏览器整页刷新，临时选择和播放进度可能丢失。开发配置默认在 `config/dev/`，初始存储位置为 `output/dev/`。若已设置 `LAU_CONFIG_DIR`，沿用该目录及其存储设置。

要临时联调某个原生库，可在命令名前加 `--with` 并显式传入本地项目或 wheel 路径，例如 `uv run --locked --with "D:\Projects\league-tools" lau-dev`。从源码构建需要该库的编译环境。去掉该参数即可继续用锁定版本。

## 安装工作台页面

**使用已构建的工作台运行和打包 LAU 都无需 Node.js。** 便携包已经带有可离线使用的工作台。从源码运行带页面的 `lau web` 或直接运行 `lau-dev` 时，先安装一次页面。CLI、Python API、无头模式及指定了 `--workbench` 的开发命令可以跳过这一步。

从[工作台发行页](https://github.com/Virace/lol-audio-unpack-workbench/releases)取同一版本的 `-manifest.json` 与 `-static.zip`，保存在同一目录，保留原文件名。本地联调时，可按[工作台仓库的交付说明](https://github.com/Virace/lol-audio-unpack-workbench/blob/main/RELEASING.md)取得这两个文件。请确认来源，清单里的摘要用于校验内容。

先等任务和目录迁移结束，停止 `lau web`。在 LAU 主仓根目录运行以下命令，把示例路径和版本改成实际值。

~~~powershell
$web = 'D:\Builds\release\lol-audio-unpack-workbench-1.2.0-manifest.json'
uv run --locked python -B tools/workbench.py install $web
uv run --locked python -B tools/workbench.py verify
uv run --locked lau web
~~~

[安装工具](../tools/workbench.py)先在独立目录校验版本、文件清单、大小和摘要，再切换到 `lol_audio_unpack/web/dist`。重启服务并刷新页面，在顶栏核对 Server 和 Web 版本。许可、清单和上一版备份保存在 `.cache/workbench/`，不会通过页面服务公开。

要恢复上一份已验证的页面，停止服务，执行 `uv run --locked python -B tools/workbench.py rollback` 后重启。

### 仅运行本机接口

执行 `uv run --locked lau web --headless --port 0` 后，服务会提供 API 和试听流，直接打开首页会返回 404。在另一个 PowerShell 终端用下面的只读请求核对版本与能力。把端口改成启动时打印的值，`$origin` 末尾不要加斜杠。

~~~powershell
$origin = 'http://127.0.0.1:17632'
$headers = @{ Origin = $origin; 'X-Workbench' = '1'; 'X-LAU-Language' = 'zh' }
$hello = Invoke-RestMethod "$origin/api/describe" -Method Post -Headers $headers -ContentType 'application/json' -Body '{}'
$hello | ConvertTo-Json -Depth 6
~~~

服务只监听 `127.0.0.1`，仍校验 Host 与 Origin，无法直接从外部网站调用。接口版本和资源格式见 [protocol.py](../lol_audio_unpack/web/protocol.py)，各操作的输入输出见下方契约包。

工作台源码和接口契约由[独立工作台仓库](https://github.com/Virace/lol-audio-unpack-workbench)维护。本机服务提供 API 1.3、资源格式 1，满足[工作台 v1.2.0 的最低要求](https://github.com/Virace/lol-audio-unpack-workbench/tree/v1.2.0/contract/v1)。联调时核对 `describe` 返回的能力。`gameNames` 支持分别选择游戏名称的显示语言和导出语言，`skinArt` 支持在选肤时查看原画。

当 `capabilities.features` 含 `preselection` 时，配套页面从 `POST /api/init` 读取可选的 `preselection`。每个窗口接受后，在后续初始化请求中用 `accepted_preselection` 回传该标识，避免刷新时覆盖当前选择。清单预选可向 `POST /api/inspect-manifest` 提交 `preselection_id`。首次设置仍检查 `onboarding`，先确认存储位置。

`capabilities.riotCdn.manifests` 保留 API 1.1 的单 GAME 列表，`pairs` 按顺序提供 GAME 和 LCU 组合。以目标工作台的 `contract/v1/riot-cdn.md` 为准。页面同源调用 `POST /api/inspect-manifest`，再用返回的 `source_ref` 和选定的 `locale` 调用 `POST /api/open-manifest`。两份 ID 用 JSON，两侧中有文件时用表单。后续查询同时带上打开结果的 `source_stamp`。重启服务后需重新检测。[输入约束与缓存](../PROJECT_DESIGN.md#riot-cdn-清单)

当 `describe` 的 `capabilities.features` 包含 `classicChampions` 时，页面可在选择英雄或批量确认前同源调用 `POST /api/classic-champions`。请求的 `scope` 只带本次打开的 `source_ref`、`source_stamp` 和 `locale`。在 `scope` 同级传 `"champion": "Annie"` 查询一位普通英雄，或传 `"all": true` 查询全部。首屏无需调用。未声明此能力时沿用打开时的名单。

只合并 `entries` 中已核实的经典英雄。`missing` 列出未核实的别名，可重查。只有 GAME 时，`metadata` 为 `false`，两个数组为空。有配套资料但没有对应经典英雄时，`metadata` 为 `true`。切换来源或配音时取消查询并丢弃迟到的结果。保留用户细选的模式和皮肤，只提交确认过的目标。

当前本机握手中 `manifests` 和 `pairs` 都为空数组。Web 1.3.0 按 `riotCdn.versions: true` 启用在线选版。进入新增清单表单时以握手请求头和空 JSON 对象调用 `POST /api/manifest-versions`。响应的 `pairs` 在每组 `game` 和 `lcu` 之外标明 `channel`（`live` 或 `pbe`），`version` 只含主次号。版本表保存在 `cache/riot-cdn/manifest-versions.json`，1 小时内复用，之后按需用 ETag 检查更新。刷新失败沿用已缓存的正式服候选。没有候选时返回 `{"pairs":[]}`，页面直接提供手填和文件输入。公开 Web 1.2.0 不调用此接口。

[运行时缓存](../PROJECT_DESIGN.md#运行时文件归属)跟随程序目录。普通服务在 `cache/riot-cdn/` 保存选版表、官方清单、完整分片和 WEM 区间索引，`lau-dev` 使用 `cache/dev/riot-cdn/`。首次选版时，如果新位置没有表，会尝试迁移当前配置目录中验证通过的旧表。只改 `LAU_CONFIG_DIR` 仍会复用同一缓存。

测冷读时请隔离程序目录、配置和媒体库，分别计数选版表、清单和 Bundle 请求。要排除本机安装的影响，使用没有当前或历史客户端的配置，新进程中只打开 CDN 来源。要核对[原件和本机分片复用](../PROJECT_DESIGN.md#复用已入库的-wem-和本机游戏分片)，使用默认地址和纯 ID 输入，记录已打开的安装、实际选择及目标清单。比较重启前后的请求量时，同时核对入库位置、事件和原件摘要。

### 检索词与错误说明

工作台按启动时的资源修订号从本机 LAU 读取以下 UTF-8 JSON 数据。

- 英雄外号与拼音：[hero_keywords.json](../lol_audio_unpack/web/hero_keywords.json)
- 常用动作、装备别名与地图活动词：[search_terms.json](../lol_audio_unpack/web/search_terms.json)
- 技能词和分类名称见 [skill_terms.json](../lol_audio_unpack/lookup/skill_terms.json) 与 [labels.json](../lol_audio_unpack/lookup/labels.json)。自动命名也使用分类名称。
- 错误码、参数模板和提示见 [i18n](../lol_audio_unpack/i18n)。[workbench](../lol_audio_unpack/i18n/workbench) 子目录只由工作台使用。两种语言的占位符保持一致。

修改词表后重启 LAU 并刷新页面，无需重新构建前端。用 `uv run --locked python -B -m lol_audio_unpack.web.resources --output workbench-resources.json` 可单独导出同版资源供其他实现接入。指定一个新文件名，避免覆盖已有资源。导出的数据不含游戏文件或个人设置。

可在 PowerShell 设置 `$env:LAU_CLI_LANG = 'en'`、`'zh'` 或 `'auto'` 核对 `lau` 和 `lau web` 的帮助、参数报错和实际查询。网页用右上角的语言菜单单独切换。

## 质量检查

主仓使用 [tools/quality.py](../tools/quality.py) 和 PATH 中的 Ruff。

| 修改范围 | 检查命令 |
| --- | --- |
| 仅 Python | `uv run --locked python -B tools/quality.py --python-only` |
| 跨端、词表或发布前 | 安装对应静态包后在主仓运行 `uv run --locked python -B tools/quality.py`，检查 Python 和已装页面，再从真实入口复核相关操作 |
| 文档网站 | 在 `docs/` 运行 `npm ci`、`npm run build` 和 `npm run preview`，详见[网站维护](doc-site.md) |

更多代码约束、验证要求和性能基准方法见 [PROJECT_STANDARD.md](../PROJECT_STANDARD.md) 与 [性能复测](performance.md)。

## 构建免安装便携包

在主仓根目录用 [cx_Freeze 打包脚本](../tools/package_app.py)生成当前平台的便携包。下例沿用安装时的 `$web`，也可传入下节的固定记录。脚本直接校验指定静态包，不使用开发环境中已安装的页面。备齐 Python 依赖和本地输入后可断网打包。

~~~powershell
$wheels = @('--no-build-package', 'league-tools', '--no-build-package', 'pyvgmstream', '--no-build-package', 'riotmanifest')
if (-not $IsMacOS) { $wheels += @('--no-build-package', 'lol-audio-event-semantics') }
uv sync --locked --group package @wheels
uv run --no-sync python -B tools/package_app.py --workbench $web
~~~

- 在 `dist/` 生成当前平台的一个便携包，包含一个 `lau` 程序、共享 `lib/`、工作台页面和依赖许可。Windows 使用 ZIP，Linux 和 macOS 使用 tar.gz。
- Windows 的 `lau-web.bat` 和 Linux / macOS 的 `lau-web` 脚本从脚本所在目录调用 `lau web`，保留调用者的工作目录、参数和退出码。脚本调用优先用 `lau.exe web` 或 `./lau web`。新包的 `BUILD.json` 标记 `launcher_layout: "unified"`。
- 已有同名文件时用 `--output` 指定新目录。`--work-dir` 可另设构建暂存目录。
- 打包前核对三个共用原生扩展的实际加载路径和安装清单摘要。还会核对 `riotmanifest` 原生扩展与 `urllib3`，在 `BUILD.json` 中记录这些依赖、更新校验依赖和构建环境。从另一目录运行新包的 `lau --help`，核对构建记录、扩展加载和脚本转发，无需游戏文件。事件分类库的 `LICENSE`、`NOTICE` 和 `THIRD_PARTY_NOTICES` 位于 `licenses/lol-audio-event-semantics/`。
- 按发版标签命名时加 `--release-tag v4.0.0-pre.2`。便携包使用 Server 版本 `4.0.0-pre.2`，Python 包和锁文件中的规范版本号为 `4.0.0rc2`。
- Linux 打包时用 `readelf`，macOS 的[发布构建](../.github/workflows/release-build.yml)用 `otool`，检查解码扩展是否意外链接了外部 Vorbis 或 Ogg。

### Apple Silicon 构建与重试

[macOS ARM64 工作流](../.github/workflows/macos-arm.yml)先请求 GitHub 机器。手动运行主工作流时，`arm_queue_minutes` 可设为 1 至 60，默认 5。只有首次排队超时、确认取消且从未分配机器时，才请求一次 Codemagic M2。两处执行同一份[构建脚本](../.github/scripts/arm_build.sh)。GitHub 核对提交、SHA-256 和文件集合后再归集。二进制文件检查 ARM64 架构，启动脚本检查内容和可执行权限。已开始的编译、测试或校验失败会停止发布。

启用时，默认分支须包含调度工作流。在 GitHub 设置环境 `macos-arm-retry` 的等待时间为 120 分钟。使用 M2 时，在 Codemagic 个人账户关联本仓的 [codemagic.yaml](../codemagic.yaml)，在 GitHub Actions 配置变量 `CODEMAGIC_APP_ID` 和密钥 `CODEMAGIC_API_TOKEN`。缺少令牌、免费分钟耗尽或 M2 排队 30 分钟仍未启动时，回到 GitHub，每隔至少两小时重试，最多三次。未配置等待时间时脚本拒绝提前重试。Codemagic 只负责编译和验证，上传权限仍在 GitHub。

Mac 按本次固定的工作台记录取回公开附件并核对摘要。仅试换工作台 时，还会按原包摘要核对旧版文件。Codemagic 只能读取已公开的原便携包，无法访问草稿。

### 离线签名与核验更新清单

每个平台只有一个更新目标，`package: "full"` 表示两个入口都可用。下载文件名没有包型后缀。工作台 1.4.0 的原版校验器会拒绝新名称，发版前应核对配套页面、契约摘要和实际下载入口。

便携包在 `capabilities.features` 中声明 `lauUpdate`。同源 JSON POST 的五个操作为 `lau-update-status`、`check-lau-update`、`lau-update-notes`、`lau-update-settings` 和 `lau-update-reminder`。源码与开发服务不声明。CLI 和工作台共用 `settings.json` 中的更新偏好。`v4-updates.sqlite3` 保留提醒、已验记录和防回退基线。自动检查按发起时间间隔 24 小时。`lau update` 与工作台手动检查可复用相同条件下进行中的检查，命令行会等到结果再退出。预设和自定义 HTTPS 代理会看到请求。换线后需重新检查。

本版源码已固定发行公钥。便携包按本次 `--channel`、已保存的 `update.channel`、安装渠道依次选择 `stable` 或 `preview` 清单。两个渠道的已验记录分开保存。缺失、验签失败或同渠道清单回退时不给出下载链接。预览版用户主动运行 `lau update --channel stable` 时，已核验的稳定版可能更低，终端会提示备份和兼容风险。CNB 线路仍关闭，需另验公开清单、对应附件和大陆线路。

[签名工具](../tools/sign_update.py)独立使用 [uv 脚本锁](../tools/sign_update.py.lock)，不改变打包、上传或客户端行为。先在仓库根目录试验[模拟清单](../tools/examples/update-example.json)。样例仅有测试公钥，文件信息是虚构的。

```sh
uv run --locked --script tools/sign_update.py verify tools/examples/update-example.json --channel stable --public-key tools/examples/update-example.pem --first
```

显示「仅清单已核验」表示签名、仓库、渠道、发布时间和三件附件的描述均符合要求。另加 `--packages 目录` 才会逐件核对文件长度和 SHA-256。首次准备 Python 与依赖后可在 `--locked` 后加 `--offline`。工具本身只读本地输入，失败退出码非零，缺文件、校验失败或离线未取得清单时无法判断是否最新。

**首次生成发行密钥。** 在可信的本机终端运行一次。用密码管理器生成独立的长随机口令，按提示输入两次，输入时不回显。

```sh
uv run --locked --script tools/sign_update.py keygen
```

工具新建 `$HOME/.lau-signing`，写入 Ed25519 密钥对，回读核对后显示公钥指纹 `key_id`。目录已存在时停止。轮换时可用 `--directory` 指定仓库外的新目录。

- `lau-update-private.pem` 是加密的 PKCS#8 私钥。另做安全备份，口令分开保管。私钥和口令不要放入 Git、构建产物、日志或镜像。
- `lau-update-public.pem` 是公钥。只交接这个文件及指纹。构建前独立核对指纹并将公钥原始字节固定到 [PUBLIC_KEYS](../lol_audio_unpack/updates/check.py)。生成密钥不会自动启用更新。

**配置 GitHub 签名环境。** 由发行者在生成密钥的账号下，从仓根运行[配置脚本](../tools/setup_update_secrets.py)。`--check` 只核对当前 GitHub 账号、仓库和环境，不读本机密钥。去掉它后输入一次口令。

```sh
uv run --locked python -B tools/setup_update_secrets.py --check
uv run --locked python -B tools/setup_update_secrets.py
```

脚本核对密钥对，把公钥写到 `tools/lau-update-public.pem`，并在 `Virace/lol-audio-unpack` 创建或核对 `release` 环境。只允许分支 `v4-pre` 使用该环境。脚本通过 `gh secret set --env release` 分别写入加密 PEM 和口令，名称为 `LAU_UPDATE_PRIVATE_KEY`、`LAU_UPDATE_PASSPHRASE`。能够使用该环境的任务可同时访问两项，须保护发布分支及工作流。标签触发的任务不能直接使用该环境，需由受信分支执行签名。配置本身不会触发发布或启用自动签名。

GitHub 只能回读名称。写入中断时用 `--check` 核对，确认要用同一对密钥重写两项后加 `--replace`。已有不同公钥时停止。

**准备发行输入。** 在对应标签的源码和依赖锁下，先核对公开发行与标签实际指向的提交。保存 GitHub REST `repos/Virace/lol-audio-unpack/releases/tags/{tag}` 的完整 JSON 到 `release.json`。把原始三件包和同次发布的 `lol-audio-unpack-<Server>-workbench.json` 放在 `packages/`，保留文件名。工具比对发行附件摘要、三个包内的 BUILD.json、工作台锁和本地构建输入。缺记录的早期版本不能签。仅替换页面的试包不能签发。

以下为 POSIX shell 的首次签名示例。`TAG` 和 `SUMMARY` 分别填已核对的稳定标签和最多 500 字的摘要。`PUBLIC_KEY` 指向独立核准的 Ed25519 公钥 PEM。指定 `--private-key` 时在终端输入口令，工具直接解锁加密文件。已有受控密钥提供方仍可省略该选项，用管道向标准输入提供未加密的 PKCS#8 PEM。命令只创建新文件。

```sh
uv run --locked --script tools/sign_update.py sign --private-key "$HOME/.lau-signing/lau-update-private.pem" --channel stable --first --revision 1 --release release.json --commit "$(git rev-parse "$TAG^{commit}")" --packages packages --summary "$SUMMARY" --public-key "$PUBLIC_KEY" --output lau-update.json
uv run --locked --script tools/sign_update.py verify lau-update.json --channel stable --first --public-key "$PUBLIC_KEY" --packages packages
```

**接入与轮换。** 只在确无历史基线时用 `--first`。以后两个命令都换成 `--previous 上次通过的清单`，每次修改递增修订。按 stable 和 preview 分开保存，切换镜像沿用同渠道基线。相同修订仅接受相同载荷，拒绝降版及同版本更换原包。轮换时先分发带两把受信公钥的验证器，用两次 `--public-key` 过渡，更新基线后再撤旧钥。泄露时通过独立可信渠道更新信任和基线。样例公钥不能用于发行。

[验签模块](../lol_audio_unpack/updates/manifest.py)对 payload 按键排序，使用 UTF-8 紧凑 JSON，保留非 ASCII 字符。Ed25519 签名输入为 ASCII `lol-audio-unpack/update/v1`、一个零字节及该 JSON。signature 用标准 Base64，key_id 是原始公钥的 SHA-256 小写十六进制。整份清单最多 256 KiB。将 notes 当作纯文本。只按固定仓库、版本标签和文件名构造地址，代理只改变传输路径。镜像用同一份签名清单，先回读并核对三件，再提供该版入口。

### 自动发行与凭据自检

在默认分支 `v4-pre` 上手动运行 [release-publish](../.github/workflows/release-publish.yml)，只在 `release` 环境核对密钥对、客户端公钥和 CNB 读取权限，并匿名回读 pre.1 原包。此操作不发版，也不能证明令牌可写。首次启用前应限制发布分支和版本标签的写权限，核对文档部署目标以及两站的 `lau-updates` 分支。后者只存放签名清单，首次写入时创建。

**推送与项目版本匹配的 V4 标签会公开发行并触发文档部署。** 试构建请用分支或手动运行 [release-build](../.github/workflows/release-build.yml)。标签任务固定工作台、核对三平台包和页面，上传草稿及本轮构建锁。成功后由默认分支上的发布流程核对标签提交、分支归属、三个包及原始锁，公开 Release，再对照公开快照签名并独立核验。分支试包、仅换 Web 和手动凭据检查都不进入这条路径。

清单使用 `lau-updates` 分支下的 `stable.json` 或 `preview.json`，只快进，不改原包或标签。GitHub 用 raw.githubusercontent.com，CNB 用 `/-/git/raw/`。GitHub 匿名回读通过后分别启动文档部署和 CNB 镜像。镜像需先逐件校验三个匿名下载，随后写入同一份清单。失败时检查原运行记录，修复原因后重跑失败任务。已发布的 GitHub 版本保留。

两个渠道的清单都没有到期日，无需续签。内容不变时重跑复用原文，内容变化时递增该渠道的修订号。客户端的检查结果只缓存 24 小时，复查失败时不提供下载链接。签名能核对来源和内容，无法证明镜像已同步到最新版本。

### 向 CNB 补传已公开的便携包

在 `v4-pre` 手动运行 [CNB mirror](../.github/workflows/cnb-mirror.yml)，填已发布的 GitHub 标签，先保持 `apply` 关闭。脚本需要 Git、能读取源仓的 GitHub CLI 和专用于 [CNB 目标仓](https://cnb.cool/Virace-OpenSource/lol-audio-unpack) 的 `LAU_CNB_MIRROR_TOKEN`。在 Actions 用同名 Secret。本地由凭据管理器注入当前进程。按 [CNB 令牌说明](https://docs.cnb.cool/zh/guide/access-token.html) 限定仓库与有效期，写入需要 `repo-code` 和 `repo-release` 的读写权限。即使只预览，查询发行详情也需要认证。脚本不读取个人 `CNB_TOKEN`。

```sh
uv run --no-project --python 3.15 python -B tools/cnb_mirror.py "$TAG"
```

预览在 `.temp/cnb-mirror/` 下独立抓取标签，列出缺件并匿名回读已有包。核对标签、提交与差异后，开启 `apply` 或在同一命令末尾加 `--apply` 写入。普通发行只传标签、说明和三个原包。构建记录留在 GitHub。pre.1 的历史六件仅供只读核对。试换工作台的包不进入镜像。

CNB 草稿附件也可能公开。工具跳过 GitHub 草稿和试包，逐件核对来源、大小和 SHA-256，匿名下载通过后才发布草稿。只有 GitHub 当前最新稳定版可设为最新。超时后先重查，再用相同输入补缺。同名异物、标签或草稿冲突时停止，人工核对。此流程独立于 GitHub 发版，不签名、不发布更新索引，也不自动启用客户端线路。

### 固定多平台构建输入

LAU 发版时选一次工作台版本。`win-amd64`、`linux-x86_64`、`macos-arm64` 共用同一份固定记录和静态包，常规发版共三个便携包。各平台使用同一份 `uv.lock`。

便携包的 `BUILD.json` 为原生依赖分别记录版本、发行文件名和锁定摘要。目前三个平台都使用预编译包（`wheel`）。若以后锁定的事件分类库没有 macOS arm64 wheel，允许从锁内源码包构建并记录 `sdist`。汇总成品和仅更新工作台时都会按目标平台核对这些记录。下例只生成本地构建输入。

~~~powershell
$lock = '.temp/workbench/workbench-lock.json'
uv run --locked python -B tools/workbench.py pin --manifest $web --output $lock
uv run --locked python -B tools/workbench.py verify $lock
~~~

用 `--latest` 代替 `--manifest $web` 可选满足 API 和资源格式要求的最新正式版，指定版本则用 `--version 1.2.0`。正式 Server 只选正式 Web。预览 Server 若要选预览 Web，本地加 `--allow-prerelease`，手动工作流选 `allow_prerelease`，标签构建则读取仓库变量 `LAU_ALLOW_PRERELEASE_WEB=true`。

保留固定记录及其同目录附件。重跑或补平台时，在相同的 Server 提交上将 `$lock` 传给 `--workbench`。要用原记录补取同一份公开附件，可运行 `uv run --locked python -B tools/workbench.py pin --locked $lock --output $lock`，预览前端仍需加 `--allow-prerelease`。本地制包时需自行保留静态包。升级时另选新的记录路径。

### 仅试换工作台

工作台发布不会触发 LAU 发版，也不会改动已下载的页面。只替换前端时，在原 Server 版本的源码上提供同一平台的原便携包和新工作台清单。脚本核对旧包内的 `BUILD.json` 和文件内容，复用原程序及依赖。把示例路径换为实际文件。

~~~powershell
$previous = 'D:\Builds\previous\lol-audio-unpack-4.0.0-pre.2-win-amd64.zip'
$next = 'D:\Builds\release\lol-audio-unpack-workbench-1.0.1-manifest.json'
uv run --no-project --offline --python 3.15 python -B tools/package_app.py --output dist/web-trial --workbench $next --web-only $previous
~~~

试包与原包同名，保存在不同目录。换页保留原有启动方式。旧双程序包沿用 `dual` 布局，缺少 `launcher_layout` 的历史记录也按旧布局校验。`BUILD.json` 记录原包摘要与两次工作台版本。Server 版本不变，客户端不会提示本体升级。

手动运行 `release-build` 时选择原 Server 标签，指定已公开的 `web_version`（不带 `v`）。原发行须有三个便携包和同一份 `-workbench.json`。产物仅供验证，不追加到发行页。

## 作为第三方 Python 库分发

在主仓根目录运行 `uv build` 或 `uv build --wheel`。wheel 和源码分发包**仅包含 Python API**，带上共用错误说明、技能词和分类名称，排除顶层 `__main__.py`、`cli_*.py`、`web/` 和 `i18n/workbench/`。构建时无需编译前端。

在独立的 Python 3.15 环境中安装 `lol-audio-unpack` wheel 和上文列出的三个原生依赖。离线安装时，先备齐与系统和架构匹配的 wheel。调用方式见 [Python API](api/python_api.md)。
