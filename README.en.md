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
- [Why Upgrade to V4](#why-upgrade-to-v4)
  - [What Changed](#what-changed)
  - [V3 vs. V4 Benchmarks](#v3-vs-v4-benchmarks)
- [Documentation & Development](#documentation--development)
- [Maintainer & Acknowledgements](#maintainer--acknowledgements)
- [License](#license)

## Download Portable Builds

The standalone portable builds bundle the Python runtime and native audio decoders. No Python installation is required, and startup plus first-audio response are faster than running from source.

Downloads: [GitHub Releases](https://github.com/Virace/lol-audio-unpack/releases) · [Gitee Mirror](https://gitee.com/x-item/lol-audio-unpack/releases)
*(New releases are published on GitHub first and mirrored to Gitee. Until the first V4 release is tagged, the release page shows the latest V3 stable build.)*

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

Open `http://127.0.0.1:17632/` in your browser:

1. **Choose a source**: Select your League of Legends directory (the client root, its `Game` subfolder, or `League of Legends.app` on macOS), pick an installed audio locale, and confirm your storage folder. Without a game client installed, click **打开已有媒体库** (*Open existing media library*) to browse offline.
2. **Find sounds**:
   - Pick a champion, Classic mode entry, or map on the left;
   - Search by ability slot or name (`R`, `Last Breath`), event (`VO:Laugh`), item name or ID, or media ID (`id:133696230`). You can also search by Chinese champion nicknames, pinyin, and scene keywords.
   - Skins without dedicated audio and shared chromas are hidden by default; check multiple skins to compare lines side by side.
3. **Preview, favorite, and export**:
   - Click any row to decode and stream immediately (`↑` / `↓` to switch rows, `Space` to play/pause); click anywhere on a long music track's waveform to seek before decoding finishes, or click the heart icon to favorite and archive the original file;
   - Check items to export **WAV (PCM 16/24/32-bit or Float)** or original **WEM / Lobby OGG**, with custom transcript naming and live path preview for single tracks;
   - Switch to **批量处理** (*Batch*) to archive or export entire champions and maps, with an optional **仅取独有音频** (*Unique audio only*) filter that excludes lines shared with the base skin.

> [!NOTE]
> Game data and audio work with any client locale, while the Workbench UI labels are currently in Simplified Chinese (an English UI localization can be tracked alongside the bilingual repository rollout). The Workbench starts in the **Hextech** (`海克斯`) theme; you can switch to **Clean** (`清爽`, light/dark adaptive) under `设置 → 工作台 → 外观`.

![Workbench batch view: merged standard/classic skins, unique-audio filtering, and WAV sample format options](./docs/images/workbench-batch.png)

---

### 2. Command Line (`lau`)

Extract either the `cli` or `full` portable archive and run `lau.exe` (`./lau` on Linux / macOS). `lau` writes structured JSON with English keys to `stdout`, making it straightforward to pipe into PowerShell, `jq`, or automation scripts:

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

> [!IMPORTANT]
> **Upgrading from V3**: (1) Pass the client or library directory as the **first positional argument** (`--game-path` was removed); (2) `--champions` now searches the champion roster — pass a single champion as the second positional argument, or use `--target 'Champion:*'` / `--all-champions` for batch jobs; (3) V3 output folders cannot be opened directly as a V4 library — please use a fresh directory.

For a step-by-step tutorial, multi-source selection, JSON output fields, and exit codes, see [CLI Quick Start](docs/en/cli-package.md) and [CLI Reference](docs/en/api/cli_api.md).

## Why Upgrade to V4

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

Measured on the same machine (CN client `16.24.8476386` `zh_CN`, Windows 11 x64, Ryzen 9 3950X, 64 GiB RAM, client on NVMe SSD / output on SATA SSD):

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
| Workbench UI tour, multi-skin comparison, shortcuts, favorites & storage migration | [Workbench User Guide *(Chinese)*](docs/workbench.md) |
| Full V3 → V4 command migration table & benchmark breakdown | [Migrating from V3.11.1 to V4 *(Chinese)*](docs/v3-v4.md) |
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
