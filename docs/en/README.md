# Lol Audio Unpack V4 Documentation

[Back to Repository Home](../../README.en.md) · [简体中文](../README.md) · [Releases](https://github.com/Virace/lol-audio-unpack/releases) · [V3 documentation (Chinese)](../v3/docs/README.md)

This directory contains usage guides, CLI & Python API references, version comparisons, benchmarks, and architecture documentation for Lol Audio Unpack V4.

- In new portable builds, run `lau web` for the workbench or `lau` to see the version and commands. For pre.1, see [Upgrading Existing Scripts](api/cli_api.md#upgrading-existing-scripts).
- **Developers and script authors** can [install a matching workbench package](development.md#install-the-workbench) to run `lau web` from source. The CLI and Python API run independently. The project wheel includes only the Python API.

| What You Want to Do | Document |
| --- | --- |
| Find, preview, and export your first voice line from the terminal | [CLI Quick Start](cli-package.md) |
| Look up all CLI flags, multi-source selection, JSON output & exit codes | [CLI Arguments, Output & Exit Codes](api/cli_api.md) |
| Archive raw originals, export offline, and diff audio/events across patches | [Media Library, Exported Files & Versions](audio-and-output.md) |
| Call search, decoding, and audit workflows from Python scripts | [Python API Reference](api/python_api.md) |
| Switch languages, listen, save favorites, export and run batch jobs | [Local Audio Workbench](workbench.md) |
| Compare workflows, commands and performance | [V3 vs. V4 *(Chinese)*](../v3-v4.md) |
| Compare V3, V4 pure-Python, and V4 Rust `league-tools` performance | [3-Configuration Benchmark Comparison *(Chinese)*](../performance-comparison.md) |
| Set up a checkout, install or roll back the workbench, and build portable archives | [Development and packaging](development.md) |
| Trace how a query resolves WAD/BIN/BNK/WPK data into audio bytes | [Architecture *(Chinese)*](../architecture.md) · [From "Yasuo R" to a Voice Line *(Chinese)*](../../HOW_IT_WORKS.md) |
| Reproduce benchmarks and Python 3.15 sampling profiles | [Reproducing V4 Benchmarks *(Chinese)*](../performance.md) |
| Preview and update both versions of the documentation site | [Website maintenance *(Chinese)*](../doc-site.md) |

## Start From What You Have

| What You Know | Next Step |
| --- | --- |
| Champion and ability | Run `lau search Yasuo R` (or localized ability name) to list raw events and separate voice-over casts, SFX, and stop actions |
| Exact raw event name | Run `lau list media Yasuo --event NAME` to list playable candidate media IDs (one event often maps to multiple recordings) |
| Audio category or media ID | Run `lau list media Yasuo` to list audio even when event links are missing |
| No local client | Run `lau list versions` and select a patch with `--cdn PATCH` |
| An existing V4 media library | Pass `--library DIR` to search, preview, or re-export within archived targets without a game client |

Choose English or Simplified Chinese for the interface and generated export names. Choose the game audio pack separately. Event names and media IDs can vary by patch or audio language. Preview a candidate to confirm the line you want.

Maintainers can also refer to the internal project documents *(in Chinese)*: [PRODUCT.md](../../PRODUCT.md), [PROJECT_CONSTRAINTS.md](../../PROJECT_CONSTRAINTS.md), [PROJECT_DESIGN.md](../../PROJECT_DESIGN.md), and [PROJECT_STANDARD.md](../../PROJECT_STANDARD.md).
