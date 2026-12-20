<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="./frontend/public/orbit-dark.svg">
  <img src="./frontend/public/orbit-light.svg" alt="Lol Audio Unpack Icon" width="144">
</picture>

# Lol Audio Unpack

[![Latest Release](https://img.shields.io/github/v/release/Virace/lol-audio-unpack?include_prereleases&style=flat&logo=github&label=release)](https://github.com/Virace/lol-audio-unpack/releases)
[![Platform: Windows | Linux | macOS](https://img.shields.io/badge/platform-Windows_%7C_Linux_%7C_macOS-4776f4?style=flat)](#download-portable-builds)
[![License: AGPL-3.0-only](https://img.shields.io/badge/license-AGPL--3.0--only-0B7285?style=flat)](LICENSE)
[![Ask DeepWiki](https://deepwiki.com/badge.svg)](https://deepwiki.com/Virace/lol-audio-unpack)

[简体中文](./README.md) · **English**

**V4**: Search, stream, and export League of Legends voice-overs, SFX, and music directly from a local game client or an offline media library — listen to a single voice line without unpacking the entire game first, with **3–7.5× faster** batch export and full-client archiving than V3.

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

The standalone portable builds bundle the Python runtime and native audio decoders. No Python installation is required, and startup plus first-audio response are faster than running from source.

**[Download the V4 preview](https://github.com/Virace/lol-audio-unpack/releases/tag/v4.0.0-pre.1)** · [All releases](https://github.com/Virace/lol-audio-unpack/releases) · [Gitee mirror](https://gitee.com/x-item/lol-audio-unpack/releases) · [V3.11.1 stable](https://github.com/Virace/lol-audio-unpack/releases/tag/v3.11.1)

Choose `full` for the graphical workbench. Gitee may lag behind GitHub. The macOS arm64 build passed packaging and dependency checks. Playback and export with a real Mac client still need verification.

> **Used V3? Rebuild your V4 library in a new folder.** V4 cannot import V3 output directly. After checking the new library, keep WAVs in use, edited files and sounds missing from the current client. You can delete the remaining V3 output if you no longer need it. [What to keep](docs/en/audio-and-output.md#v3-output)

| OS | Full Edition (Workbench UI + CLI, Recommended) | CLI-Only Edition (Smaller Archive) | Executables |
| --- | --- | --- | --- |
| **Windows x64** | `lol-audio-unpack-<version>-win-amd64-full.zip` | `lol-audio-unpack-<version>-win-amd64-cli.zip` | `lau-web.exe` / `lau.exe` |
| **Linux x86_64** | `lol-audio-unpack-<version>-linux-x86_64-full.tar.gz` | `lol-audio-unpack-<version>-linux-x86_64-cli.tar.gz` | `./lau-web` / `./lau` |
| **macOS Apple Silicon** | `lol-audio-unpack-<version>-macos-arm64-full.tar.gz` | `lol-audio-unpack-<version>-macos-arm64-cli.tar.gz` | `./lau-web` / `./lau` |

Extract the archive into any writable folder. Configuration and the default media library live next to the executable under `config/` and `output/` (if extracted onto `C:\` on Windows, you will be prompted to pick a storage directory on first launch). Works with any regional League of Legends client (`en_US`, `ko_KR`, `ja_JP`, `zh_CN`, etc.) or an existing V4 offline library.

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

Open the address printed in the terminal. The workbench follows your browser by default. Use the globe in the top right to choose **English**, **简体中文**, or **Auto (browser)**. The interface language also sets the automatic names of new export folders and files. Game audio and existing files stay unchanged. Exporting again in another language may create a second copy.

1. **Choose a source** with **Set up client**. Select the game folder, its `Game` subfolder, or `League of Legends.app` on macOS. Choose an installed audio pack and confirm the storage folder. For offline use, choose **Open existing library**.
2. **Find sounds** by choosing a champion or map on the left. Try `ultimate voice`, `大招 语音`, `R`, `VO:Laugh`, an item name or `id:133696230`. Media IDs can vary by patch and audio language. Ability names such as `Last Breath` depend on the local game data. Select multiple skins to compare their audio.
3. **Preview and export** by clicking a sound to play it. Use `↑` and `↓` to change tracks, `Space` to pause or resume, and the heart to save a favorite. Check the tracks you want and preview the output path. Choose WAV (16/24/32-bit PCM or float) or the original WEM or lobby OGG. **Batch** can archive or export entire champions and maps. Use **Unique audio only** to exclude shared sounds.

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

# 4. Archive the entire client into a deduplicated library, then diff changes after a game patch
.\lau.exe $client --locale en_US --all-champions --all-maps --collect .\FullLibrary --summary --progress
.\lau.exe $client --locale en_US --all-champions --all-maps --compare .\FullLibrary --changes-only

# 5. Query and export WAVs from the offline library without the game client
.\lau.exe .\FullLibrary Yasuo --offline --skin 0 --search R
.\lau.exe .\FullLibrary Yasuo --offline --skin 0 --export .\Offline-Yasuo --format wav
~~~

Exit code `3` means partial completion. In a same-patch comparison on the CN 16.24 client, all 256,431 audio positions matched and 6,012 events remained unverified. See `content_counts` and `event_counts` under `totals` for the two results.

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

These development builds ran on the same machine (CN client `16.24.8476386` `zh_CN`, Windows 11 x64, Ryzen 9 3950X, 64 GiB RAM, client on NVMe SSD / output on SATA SSD). The V4 transcoding results below used `pyvgmstream` 0.1.2. The current build uses 0.2.0 for [consistent Wwise Vorbis WAV exports across Windows and Linux](docs/en/audio-and-output.md#wav-files-across-platforms). Integer samples can differ from older builds.

| Scenario | V3.11.1 | V4 | Improvement & Verification |
| --- | ---: | ---: | --- |
| **Find & preview Yasuo's R voice line (cold)** | Requires indexing, extraction & mapping first | **Portable CLI candidates: 0.19 s**<br>**Workbench first audio chunk: 0.29 s** | **No upfront unpacking** — click and listen immediately |
| **4 champions, all skins → 1,407 WEMs** (clean dir) | 21.78 s<br>*(9.92 s with cached index)* | **2.91 s** | **7.5× faster (-86.6%)**; still **3.4× faster** than pre-indexed V3 while archiving offline originals |
| **Annie offline transcode → 642 PCM16 WAVs** | 11.56 s | **1.86–1.92 s** | **6.0× faster (-83% to -84%)**, bit-identical channels, sample rate, frame count & PCM samples |
| **Full client → standalone WEMs** (173 champions / 9,323 skins + 6 map targets) | 24m 21s<br>*(251,773 files)* | **7m 33s**<br>*(Rust wheel: **7m 20s**)* | **3.2–3.3× faster (~17 min saved)**; exports 256,431 files + offline library, covering 100% of V3 files plus 4,658 multi-source entries |

Additional V4 benchmarks on the same machine:

| V4 Task | Measured Time | Notes |
| --- | ---: | --- |
| **Yasuo all skins → 2,510 WAVs** | From client: **7.60 s** / Offline library: **4.92–5.21 s** | Automatic multi-process decoder pool; Workbench content-deduplicated export (2,390 WAVs): **8.41 s** first run, **3.86 s** re-run |
| **Archive full client into library** (`--collect`) | **2m 08s – 2m 16s** | Deduplicates 256,431 audio references into **225,837 raw originals** (~465 MiB saved); same-patch re-check takes **55.7–61.0 s** |
| **Compare client against library** (`--compare`) | **51.07–56.81 s** | Verifies all 256,431 audio references and checks event graph changes |
| **Read-only full client audit** (`--audit`) | **12.12–17.82 s** | Audits events and media links across 173 champions and 6 map targets without writing files |

## Documentation & Development

Core CLI, media library, and Python API references are available in English under [`docs/en/`](docs/en/README.md) (additional deep-dive and benchmark notes are currently in Chinese):

| Topic | Document |
| --- | --- |
| Step-by-step CLI tutorial: find, preview & export your first voice line | [CLI Quick Start](docs/en/cli-package.md) |
| Complete CLI flags, multi-source selection, JSON schema & exit codes | [CLI Reference](docs/en/api/cli_api.md) |
| Media library structure, export rules & cross-patch comparison | [Media Library, Exports & Versions](docs/en/audio-and-output.md) |
| **Calling the Python API (`Request` / `run`)** | [Python API Reference](docs/en/api/python_api.md) |
| Workbench tour, skin comparison, shortcuts, favorites and storage migration | [Local Audio Workbench](docs/en/workbench.md) |
| Compare commands, features and performance | [V3 vs. V4 *(Chinese)*](docs/v3-v4.md) |
| V3 vs. V4 pure-Python vs. Rust `league-tools` wheel comparison | [3-Configuration Benchmark Comparison *(Chinese)*](docs/performance-comparison.md) |
| **Running from source with `uv`, building the frontend & packaging portable builds** | [Development & Packaging Guide *(Chinese)*](docs/development.md) |
| How on-demand WAD/BNK/WPK resolution works under the hood | [From "Yasuo R" to a Voice Line *(Chinese)*](HOW_IT_WORKS.md) · [Architecture *(Chinese)*](docs/architecture.md) |
| Reproducing benchmarks & Python 3.15 sampling profiles | [Reproducing V4 Benchmarks *(Chinese)*](docs/performance.md) |

Full documentation index: [V4 Documentation Directory](docs/en/README.md).

## Maintainer & Acknowledgements

Maintained by [Virace](https://github.com/Virace) · Blog: [孤独的未知数](https://x-item.com)

Special thanks to [bnk-extract](https://github.com/Morilli/bnk-extract), [lol-file-parser](https://github.com/Pupix/lol-file-parser), [CDTB](https://github.com/CommunityDragon/CDTB), and [vgmstream](https://github.com/vgmstream/vgmstream).

## License

Licensed under the [GNU Affero General Public License v3.0 only (`AGPL-3.0-only`)](LICENSE).

Any modified versions, redistributed derivatives, or network services built upon this project's logic must disclose their full corresponding source code under the same `AGPL-3.0-only` license. Closed-source integration is prohibited.
