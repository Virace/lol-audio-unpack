<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="./docs/images/orbit-dark.svg">
  <img src="./docs/images/orbit-light.svg" alt="Lol Audio Unpack Icon" width="144">
</picture>

# Lol Audio Unpack

[![Latest Release](https://img.shields.io/github/v/release/Virace/lol-audio-unpack?include_prereleases&style=flat&logo=github&label=release)](https://github.com/Virace/lol-audio-unpack/releases)
[![Platform: Windows | Linux | macOS](https://img.shields.io/badge/platform-Windows_%7C_Linux_%7C_macOS-4776f4?style=flat)](#download-portable-builds)
[![License: AGPL-3.0-only](https://img.shields.io/badge/license-AGPL--3.0--only-0B7285?style=flat)](LICENSE)
[![Ask DeepWiki](https://deepwiki.com/badge.svg)](https://deepwiki.com/Virace/lol-audio-unpack)

[简体中文](./README.md) · **English**

**Lol Audio Unpack V4** lets you search, stream and export voice lines, sound effects and music from a local League of Legends client or an offline library. Listen to a single clip without unpacking the game. Our four-champion export and conversion benchmark showed a **6.8× speedup** over V3.

</div>

![Local Audio Workbench (Hextech theme): search by champion and ability, stream audio on demand, and export](./docs/images/workbench-hextech.png)

## Contents

- [Download Portable Builds](#download-portable-builds)
- [Quick Start](#quick-start)
  - [1. Local Audio Workbench (Web UI)](#1-local-audio-workbench-web-ui)
  - [2. Command Line (`lau`)](#2-command-line-lau)
- [V3 vs. V4](#v3-vs-v4)
  - [What Changed](#what-changed)
  - [V3 vs. V4 Benchmarks](#v3-vs-v4-benchmarks)
- [Documentation & Development](#documentation--development)
- [Maintainer & Acknowledgements](#maintainer--acknowledgements)
- [License](#license)

## Download Portable Builds

The portable builds include the Python runtime and native audio decoders. No Python installation is required.

**[Download the latest published V4 preview](https://github.com/Virace/lol-audio-unpack/releases)** · [Gitee mirror](https://gitee.com/x-item/lol-audio-unpack/releases) · [V3.11.1 stable](https://github.com/Virace/lol-audio-unpack/releases/tag/v3.11.1)

Choose **`full`** for the graphical workbench. It includes the pages you need to search, listen and export offline. No Node.js installation is required. Gitee may lag behind GitHub. An earlier macOS arm64 preview passed packaging and dependency checks. The new workbench still needs a Mac build and playback and export checks with a real client.

> **Used V3? Rebuild your V4 library in a new folder.** After checking the new library, keep WAVs in use, edited files and sounds missing from the current client. You can delete the remaining V3 output if you no longer need it. [What to keep](docs/en/audio-and-output.md#v3-output)

| OS | Full Edition (Workbench UI + CLI, Recommended) | CLI-Only Edition (Smaller Archive) | Executables |
| --- | --- | --- | --- |
| **Windows x64** | `lol-audio-unpack-<version>-win-amd64-full.zip` | `lol-audio-unpack-<version>-win-amd64-cli.zip` | `lau-web.exe` / `lau.exe` |
| **Linux x86_64** | `lol-audio-unpack-<version>-linux-x86_64-full.tar.gz` | `lol-audio-unpack-<version>-linux-x86_64-cli.tar.gz` | `./lau-web` / `./lau` |
| **macOS Apple Silicon** | `lol-audio-unpack-<version>-macos-arm64-full.tar.gz` | `lol-audio-unpack-<version>-macos-arm64-cli.tar.gz` | `./lau-web` / `./lau` |

One Server release can offer several full builds. When only the workbench changes, the new archive adds `-web-<version>` after the Server version. Choose the `full` archive for your platform and the Web version listed on the release page. CLI users can keep their current build.

The local Windows x64 test build of Server `4.0.0-pre.2` with Web `1.2.0` produced a full archive of about 16.4 MiB. The earlier Linux x86_64 full archive with Web `1.0.0` was about 14.8 MiB. In an earlier Windows test, the time from launching the server to receiving the first audio chunk for a Yasuo voice line from CN client `16.24.8476386` was 0.50 seconds for the full build and 0.79 seconds from source. Both figures are medians of six runs and exclude page rendering and audio device latency.

Extract the portable build to a writable folder, including your desktop or Downloads. Settings default to `config/` beside the executable. The library and exports default to `output/`. Builds from current source keep downloadable CDN data separately in `cache/riot-cdn/`. Check these locations yourself in pre.1. With current builds, move the entire folder to keep the defaults and bring any custom folders separately. Works with any regional League of Legends client (`en_US`, `ko_KR`, `ja_JP`, `zh_CN`, etc.) or an existing V4 offline library.

## Quick Start

### 1. Local Audio Workbench (Web UI)

Extract the `full` portable archive and launch `lau-web`:

- **Windows**: Double-click `lau-web.exe` (or run `.\lau-web.exe` in a terminal)
- **Linux / macOS**: Run `./lau-web` from the extracted folder

~~~powershell
# Listens on http://127.0.0.1:17632/ by default (press Ctrl+C to stop)
.\lau-web.exe

# Optionally pass a client path and audio locale; use --port 0 if the default port is busy
.\lau-web.exe 'C:\Riot Games\League of Legends' --locale en_US
~~~

Open the address printed in the terminal. The globe switches between English and 简体中文, starting with your browser preference. Choose game audio in the client menu. Game names follow the interface by default. Use the roster shortcut to follow game audio. Choose export names independently and check the path before confirming. Missing translations keep the original names. Existing files stay unchanged. See [language and game audio](docs/en/workbench.md#language-and-game-audio).

1. **Choose a source.** Select the game folder, its `Game` subfolder, or `League of Legends.app` on macOS. Choose an installed audio pack and confirm the storage folder. For offline use, choose **Open existing library**.
   - You can [read audio from Riot CDN](docs/en/workbench.md#use-a-riot-cdn-manifest) without installing League. With the current server and Web 1.3.0, choose a version online, enter GAME and LCU manifest IDs or select files. Check the manifests and pick an audio language to browse by champion and skin name. You can preview audio with GAME alone. When you choose a listed version or enter only IDs and keep the default URL, LAU can reuse verified data from your current library and game folders you’ve opened.
2. **Find sounds** by choosing a champion or map on the left. The English roster shows official names and titles. Try `Wukong`, `the Monkey King`, the internal alias `MonkeyKing` or the numeric ID `62`. The Chinese interface also supports nicknames and pinyin. In the middle panel, try `ultimate voice`, `大招 语音`, `R`, `VO:Laugh`, an item name or `id:133696230`. Media IDs can vary by patch and audio language. Ability names such as `Last Breath` depend on the local game data.
   - In **Find sounds** and **Batch**, [browse skins by artwork](docs/en/workbench.md#find-a-sound). Badges identify unique voices and effects. Select several skins to compare their audio.
3. **Preview and export** by clicking a sound to play it. Use `↑` and `↓` to change tracks, `Space` to pause or resume, and the heart to save a favorite. Check the tracks you want and preview the output path. Choose WAV (16/24/32-bit PCM or float) or the original WEM or lobby OGG. **Batch** can archive or export entire champions and maps. Use **Unique audio only** to exclude shared sounds.
   - If some exports fail, the files already saved stay in place. You can [retry just the failed files](docs/en/workbench.md#batch-jobs-and-history) in the current job.

The workbench starts in **Hextech**. For a light or dark interface, choose **Settings → Workbench → Clean**. See the [Workbench guide](docs/en/workbench.md) for playback, favorites and task history.

![Workbench batch view: merged standard/classic skins, unique-audio filtering, and WAV sample format options](./docs/images/workbench-batch.png)

---

### 2. Command Line (`lau`)

Extract either archive and run `lau.exe` (`./lau` on Linux or macOS). Terminal messages for `lau` and `lau-web` follow the system language. In PowerShell, set `$env:LAU_CLI_LANG = 'en'` or `'zh'` to override it, or `'auto'` to restore detection. This also controls names generated by `lau`. Use `--locale` to choose the game audio pack.

Scripts can read `status`, `error_code`, and `error_params` in the JSON output. The `error` field gives a human-readable explanation in the selected language.

~~~powershell
$client = 'C:\Riot Games\League of Legends'

# 1. Inspect the local champion roster, skins, and R-ability events (read-only)
.\lau.exe $client --locale en_US --champions Yasuo
.\lau.exe $client Yasuo --locale en_US --skins
.\lau.exe $client Yasuo --locale en_US --search R

# 2. List media IDs, then preview or export a track (example IDs may vary by patch and audio language)
.\lau.exe $client Yasuo --locale en_US --event Play_vo_Yasuo_YasuoR_cast3D
.\lau.exe $client Yasuo --locale en_US --event Play_vo_Yasuo_YasuoR_cast3D --select 133696230 --play
.\lau.exe $client Yasuo --locale en_US --event Play_vo_Yasuo_YasuoR_cast3D --select 133696230 --wav .\yasuo_r.wav

# 3. Batch export all candidates of an event, or export multiple champions and maps at once
.\lau.exe $client Yasuo --locale en_US --event Play_vo_Yasuo_YasuoR_cast3D --export .\Yasuo-R --format wav
.\lau.exe $client --locale en_US --target 'Annie:*' --target 'Teemo:*' --target map:11 --export .\Clips --format wav --group-type

# 4. Archive all champions, skins and local maps, then compare the same selection after a patch
.\lau.exe $client --locale en_US --all-champions --all-maps --collect .\FullLibrary --summary --progress
.\lau.exe $client --locale en_US --all-champions --all-maps --compare .\FullLibrary --changes-only

# 5. Query and export WAVs from the offline library without the game client
.\lau.exe .\FullLibrary Yasuo --offline --skin 0 --search R
.\lau.exe .\FullLibrary Yasuo --offline --skin 0 --export .\Offline-Yasuo --format wav
~~~

In the current source build, step 4 includes standard champions, Classic champions verified against this patch’s client data, and Common resources. To archive just one mode, [select targets by internal name](docs/en/audio-and-output.md#saving-the-current-patch). For pick and ban lines and champion select sounds, add `--lobby` to both commands.

Champion events can reference both the main archive and the selected language pack. For example, Urgot's first encounter with Ahri includes sound effects. Exporting by type keeps those clips in `SFX`.

Exit code `3` means partial completion. In a same-patch comparison on CN 16.24 (`zh_CN`) with the current source build, audio matched at all 303,742 positions across 267 targets. The comparison still left 6,224 events unverified. See `content_counts` and `event_counts` under `totals`. Roster differences appear separately in `target_changes`. Use `--audit` to check the current client alone.

In V4, pass the client or library folder first and the champion second. `--champions` searches the roster. See the [V3 and V4 command comparison (Chinese)](docs/v3-v4.md#命令对照).

For a step-by-step tutorial, multi-source selection, JSON output fields, and exit codes, see [CLI Quick Start](docs/en/cli-package.md) and [CLI Reference](docs/en/api/cli_api.md).

## V3 vs. V4

In V3, even if you only wanted to hear a single Yasuo ultimate voice line, you first had to select the champion, build resource indices, extract audio containers, and generate event mappings — and the single-file Windows executable had to self-extract into a temp directory on every run.

**V4 separates "listen to one line right now" from "archive everything"**: connect to a local game client, search by champion or ability, and V4 resolves only the WAD/BNK/WPK ranges needed for that event and streams decoded audio immediately. When you want long-term archival or patch tracking, V4 deduplicates raw originals across the entire library and compares audio plus event graphs across updates.

### What Changed

| Workflow | V3.11.1 | V4 |
| --- | --- | --- |
| **Distribution & startup** | Windows-only single-file `.exe` (self-extracts to temp on every launch) | **Windows / Linux / macOS portable builds**: pre-unpacked folder starts instantly and responds faster than running from Python source |
| **Finding one voice line** | Update index → extract audio → build event mapping → open overview | **Zero upfront unpacking**: query the client directly; Workbench receives the first audio chunk in **~0.29 s** |
| **Graphical interface** | PySide6 desktop GUI (`unpack-gui`), browse after extraction finishes | **3-pane local browser Workbench (`lau-web`)**: streaming playback, waveform seeking into unbuffered sections, Hextech & adaptive Clean themes |
| **Search** | Object names, IDs, and pre-generated raw event lists | **Ability slots & localized ability names** (`R`, `Last Breath`), raw event/category filters (`VO:Laugh`), item names, `id:<media_id>`, plus Chinese nicknames & pinyin |
| **Skin & mode deduplication** | Manual inspection across base skins, Classic mode, and shared chromas | Collapses skins/chromas without dedicated audio by default, **merges matching Standard & Classic skins**, and offers **Unique audio only** in batch jobs |
| **Multi-version offline library** | Content pool + category hardlinks + repeatedly merged global audio index | **Global SHA-256 deduplication**: multiple game patches share one raw original while keeping independent per-version event graphs for offline search & re-export |
| **Patch diffing** | No built-in cross-patch audio & event comparison | Snapshot a patch with `--collect`, then run `--compare` after an update to inspect changed audio and event links |

### V3 vs. V4 Benchmarks

We measured both comparisons on a pre.2 development build with `league-tools` 3.0.0. The current build uses 3.0.1 and adds cross-bank lookup and silence detection. We have yet to repeat these benchmarks with those changes.

**Compared with V3.11.1**, V4 cut the time for a batch export and conversion from **35.03 s to 5.16 s**, a **6.8× speedup**. Starting in an empty folder, we exported audio for every skin of Annie, Zilean, Rammus and Trundle, then converted Annie’s files to WAV offline.

| Steps in the same run | V3.11.1 | V4.0.0-pre.2 | Time saved |
| --- | ---: | ---: | ---: |
| Export 1,407 WEM files | 22.27 s | 3.14 s | 85.9% |
| Convert 642 files to PCM16 WAV offline | 12.58 s | 2.00 s | 84.1% |
| **Combined** | **35.03 s** | **5.16 s** | **85.3%** |

**Compared with pre.1**, this build cut the total time for seven batch tasks from **13.23 s to 12.66 s**, about **4.3%**. The new version was faster in three of four rounds. We ran five CLI tasks (export, offline conversion, initial archive, repeat archive and patch comparison) and exported WAVs twice in the Workbench. A separate read-only audit of the standard roster and local maps fell from 22.28 s to 11.67 s. Searching for Yasuo’s ultimate in Chinese took 9.64 ms, down from 12.09 ms.

Both comparisons ran separately from source on the same Windows 11 PC with CN client `16.24.8476386` and `zh_CN` audio. Batch results use four alternating rounds. Each total is the median of the per-round sums. V3 and V4 produced identical WEM contents and matching WAV channel counts, sample rates and frame counts. [Integer samples can differ](docs/en/audio-and-output.md#wav-files-across-platforms). [Full results and methodology (Chinese)](docs/v3-v4.md#预览版综合实测)

**An earlier large batch export** took 24 min 21 s in V3.11.1 and 7 min 33 s in a V4 development build. V4 also kept 4,658 more files with matching IDs from different sources. We did not repeat that full export for pre.2. See the [earlier batch and portable build results](docs/v3-v4.md#同一批音频) and [dependency comparisons](docs/performance-comparison.md) (Chinese).

## Documentation & Development

Run `uv sync --locked` from the LAU checkout to install the dependencies. All three native libraries have prebuilt wheels for Windows x64, Linux x86_64 and Apple Silicon Macs. Use [`lau-dev` for automatic reload](docs/en/development.md#develop-with-automatic-reload). Before running `lau-web` from source, [install a matching workbench package](docs/en/development.md#install-the-workbench). The current source provides API 1.3 and has been tested with [workbench v1.2.0](https://github.com/Virace/lol-audio-unpack-workbench/releases/tag/v1.2.0). The CLI and Python API run independently.

| Topic | Document |
| --- | --- |
| Step-by-step CLI tutorial: find, preview & export your first voice line | [CLI Quick Start](docs/en/cli-package.md) |
| Complete CLI flags, multi-source selection, JSON schema & exit codes | [CLI Reference](docs/en/api/cli_api.md) |
| Media library structure, export rules & cross-patch comparison | [Media Library, Exports & Versions](docs/en/audio-and-output.md) |
| **Calling the Python API (`Request` / `run`)** | [Python API Reference](docs/en/api/python_api.md) |
| Workbench tour, skin comparison, shortcuts, favorites and storage migration | [Local Audio Workbench](docs/en/workbench.md) |
| Compare commands, features and performance | [V3 vs. V4 *(Chinese)*](docs/v3-v4.md) |
| V3 vs. V4 pure-Python vs. Rust `league-tools` wheel comparison | [3-Configuration Benchmark Comparison *(Chinese)*](docs/performance-comparison.md) |
| **Running with `uv`, installing or rolling back the workbench, and packaging portable builds** | [Development and packaging](docs/en/development.md) |
| How on-demand WAD/BNK/WPK resolution works under the hood | [From "Yasuo R" to a Voice Line *(Chinese)*](HOW_IT_WORKS.md) · [Architecture *(Chinese)*](docs/architecture.md) |
| Reproducing benchmarks & Python 3.15 sampling profiles | [Reproducing V4 Benchmarks *(Chinese)*](docs/performance.md) |

Full documentation index: [V4 Documentation Directory](docs/en/README.md).

## Maintainer & Acknowledgements

Maintained by [Virace](https://github.com/Virace) · Blog: [孤独的未知数](https://x-item.com)

Special thanks to [bnk-extract](https://github.com/Morilli/bnk-extract), [lol-file-parser](https://github.com/Pupix/lol-file-parser), [CDTB](https://github.com/CommunityDragon/CDTB), and [vgmstream](https://github.com/vgmstream/vgmstream).

## License

Licensed under the [GNU Affero General Public License v3.0 only (`AGPL-3.0-only`)](LICENSE).

Any modified versions, redistributed derivatives, or network services built upon this project's logic must disclose their full corresponding source code under the same `AGPL-3.0-only` license. Closed-source integration is prohibited.
