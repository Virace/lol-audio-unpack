# CLI Arguments, JSON Output, and Exit Codes

[Documentation Index](../README.md) · [CLI Quick Start](../cli-package.md) · [Python API](python_api.md) · [简体中文](../../api/cli_api.md)

~~~text
lau <client_dir> <champion> [scope] <query_mode> [selection] [action]
lau <client_dir> --map <id> [scope] <query_mode> [selection] [action]
lau <client_dir> <batch_targets> [action]
lau <library_or_version_or_target_dir> [<champion> | --map <id>] --offline [query_mode] [selection] [export]
~~~

Examples below use PowerShell with the standalone portable executable `.\lau.exe` (`./lau` on Linux / macOS; replace with `uv run --locked lau` when running from source). Set `$client` to your League of Legends root directory (or its `Game` subfolder, or `League of Legends.app` on macOS — `lau` validates the layout and resolves the client root automatically). Offline paths are interpreted directly as a V4 library root, version directory, or single-target directory. Run `lau --help` to view built-in flag descriptions.

## Message language

Both `lau` and `lau-web` read `LAU_CLI_LANG` at startup. Set `$env:LAU_CLI_LANG = 'en'` in PowerShell or `export LAU_CLI_LANG=en` in Bash or zsh. Use `zh` for Simplified Chinese, `en` for English, or `auto` for automatic selection. An empty, unset or unrecognized value also selects automatic mode.

Windows uses the user's display language list. macOS uses the preferred language list. Linux takes the first nonempty value of `LC_ALL`, `LC_MESSAGES`, and `LANG`. With a regular message locale, it checks the `LANGUAGE` list first, then the message locale. The C, C.UTF-8 and POSIX locales, or a missing or invalid locale, select English. The first supported variant of `zh` or `en` wins, with English as the fallback.

This language also controls automatic names in `lau`. A bare `--export` generates descriptive names. With an explicit directory, `--export` keeps media IDs as file names. Your `--filename`, `--wav` and `--wem` choices stay intact. The [workbench language](../workbench.md#language-and-game-audio) is independent of the terminal. `--locale` selects the game audio pack. The result's `metadata_locale` indicates which local text pack was available.

## Scope Selection

| Argument | Behavior & Constraints |
| --- | --- |
| `<champion>` | Internal alias, numeric champion ID, or single-token localized name without spaces or punctuation (e.g., `Yasuo`, `157`, `亚索`; for names containing spaces or punctuation such as `Miss Fortune` or `Kog'Maw`, look up the internal alias via `--champions` first). Classic mode champions use their dedicated ID or internal alias (e.g., `Jade_Wukong`) |
| `--map N` | Map ID (`0` represents `Common`). Mutually exclusive with champion and skin arguments |
| `--locale <code>` | Audio locale (e.g., `en_US`, `ko_KR`, `zh_CN`). Auto-selected when only one audio language pack is installed; required when multiple locales exist. Text metadata may fall back to `default` without changing the selected audio locale |
| `--skin N`, `--all-skins` | Use a skin number from `--skins` (default `0`). Repeat `--skin` for media queries or select all skins, including every stage and chroma listed by the client |
| `--ownership` | Inspect container sharing across all skins of a champion. `declared_by` lists full skin IDs referencing each container, while `owner` indicates deduplicated ownership without expanding your output scope |
| `--category <name>` | Restrict to a raw BIN category name returned in `categories` (e.g., `Yasuo_Base_VO`) |
| `--lobby` | Include champion select pick/ban voice lines and SFX in champion media queries. Combine with `--category Lobby` to query lobby audio exclusively |

## Query Modes (Mutually Exclusive)

| Flag | Returned Data |
| --- | --- |
| `--champions [keyword]` | Search the local champion roster (omit `keyword` to list all available champions). Cannot be combined with a positional `<champion>` |
| `--skins` | List numbers, names and parents for skins, stages and chromas. A first stage that shares its number with the parent skin appears once |
| `--search <ability>` | Search by slot (`Q`, `W`, `E`, `R`, `P`), alias (`ult`, `ultimate`, `大招`, `passive`, `被动`), or local ability name. Quote multiword names such as `"Last Breath"`. Returns `search` and `events` |
| `--events [substring]` | Case-insensitive substring filter over raw event names (omit `substring` to list every declared event) |
| `--event <exact_name>` | Exact raw event lookup; traverses Wwise play actions to return playable `candidates`. Disambiguate duplicate event names across banks with `--category` |
| `--media` | List declared audio tracks directly without requiring event graph traversal |

`--events` and `--search` list event declarations only. For `--search`, inspect `search.status` (`matched`, `unknown` keyword, or `no_match` when the ability is recognized but no events match) and `events[].evidence`. Use `--event` or `--media` to resolve actual audio files.

~~~powershell
$client = 'C:\Riot Games\League of Legends'
.\lau.exe $client Yasuo --locale en_US --events YasuoR
.\lau.exe $client Kayle --locale en_US --skin 67 --ownership --media
.\lau.exe $client Seraphine --locale en_US --skin 2 --skin 3 --media
.\lau.exe $client Yasuo --locale en_US --lobby --category Lobby
~~~

## Multi-Source Media

For champions, `--category` filters the original declarations. A voice event can also reference files in the sound effects bank. On the CN 16.24 client with Chinese audio, `--event Play_vo_Urgot_FirstEncounter3DAhri` on base Urgot finds one voice clip and seven effects. Adding `--category Urgot_Base_VO` still returns all eight.

`candidates[].id` is the Wwise media ID, and `locations` lists every container occurrence within the requested scope. For instance, on patch `16.24`, Map 11 contains a music ID (`1033476362`) present in both standard and seasonal containers plus short preload banks. List all locations first, then pass the exact `source` string to select the standard WPK track:

~~~powershell
$map = @($client, '--map', '11', '--locale', 'en_US', '--media')
$music = .\lau.exe @map | ConvertFrom-Json
$locations = ($music.candidates | Where-Object id -eq 1033476362).locations
$locations | Format-Table bytes, source -Wrap
$source = 'Map11.wad.client/ASSETS/Sounds/Wwise2016/SFX/Shared/MUS_Map11_audio.wpk'
if ($source -cin $locations.source) {
    .\lau.exe @map --select 1033476362 --source $source --pcm
}
~~~

When browsing only, multi-source media IDs can set `status` to `partial`. When playing or exporting a single track, copy the exact `source` path from `locations` into `--source`; if the selection is still not unique, `lau` rejects the single-track action with an error. Lobby OGG tracks are grouped under the champion ID and likewise require `--source` to pick a specific pick/ban file.

## Playback and Export

| Flag | Usage |
| --- | --- |
| `--select ID`, `--source <path>` | Single-track playback/save requires one ID (`--source` pairs with a single ID only). Single-target batch export, `--collect`, and `--compare` accept repeated `--select` flags; omitting `--select` processes all tracks in scope |
| `--wem <file>` | Save a single raw WEM untouched (also used for raw lobby audio — the target path must end with `.ogg`) |
| `--pcm` | Decode the first block (up to 4,096 frames) to verify readability; reports audio format and frame counts in JSON without writing raw PCM bytes |
| `--play`, `--wav <file>` | Play synchronously via the default audio output and/or write a full WAV file (can be combined). Linux playback requires `aplay`; macOS uses `afplay`. Provide distinct paths when saving both `--wem` and `--wav` |
| `--sample-format` / `--wav-format` | `pcm16` (default), `pcm24`, `pcm32`, `float`, or `auto` (keep decoder output format). Ignores embedded loop markers and preserves native sample rate |
| `--export [dir]` | Batch export standalone files. Omitting `dir` writes to the default `exports/` folder with descriptive names; specifying `dir` names files by media ID. Cannot be combined with single-track playback/save, `--collect`, `--audit`, or `--compare` |
| `--format wem` / `wav` / `both` | Used with `--export` only: raw originals including lobby OGG (default), WAV only, or both |
| `--group-type`, `--group-event` | Group batch exports into subdirectories by audio type and/or event name (type first, then event when combined). Tracks linked to multiple events are written under each event; unmapped tracks go under `未关联事件` |
| `--filename <name>` | Custom filename when exporting a single track via `--export` (extension is appended automatically; must not contain path separators) |
| `--hardlink` | Optional for raw `--export` on the same volume as the media library. In-place edits to hardlinked files will alter library originals — keep default copying if you plan to modify files |

Playing or exporting from a live game client incrementally archives the selected raw originals. For storage layout, overwrite protection, and backup rules, see [Media Library, Exported Files & Versions](../audio-and-output.md). Large batch `--export` runs with `wav` or `both` automatically spawn a multi-process decoder pool (see [Storage & Decoding Architecture *(Chinese)*](../../architecture.md#保存和复用)); `--jobs` does not control WAV transcoding.

## Batch Targets and Tasks

~~~powershell
.\lau.exe $client --locale en_US --target 'Kayle:*' --target Yasuo:0 --target map:11 --audit --summary
.\lau.exe $client --locale en_US --all-champions --all-maps --media --summary --progress
~~~

| Flag | Behavior & Constraints |
| --- | --- |
| `--target <Champion:skin>`, `--target '<Champion>:*'`, `--target map:<id>` | Repeatable; multiple selections for the same champion are merged. Mutually exclusive with single-object arguments, single-track actions, and `--all-*` |
| `--all-champions`, `--all-maps` | The first selects every champion listed by `--champions` and all their skins. Standard and verified Classic entries are separate targets. The second selects only Common and numbered local maps. You can combine both flags |
| `--audit` | Verify declarations, event play graphs, and media directories without decoding audio or writing files. Cannot restrict to a single `--event` or `--select` |
| `--collect <library_root>` | Archive raw originals and event manifests for the chosen scope; returns `version_dir` and per-target `collection` paths |
| `--compare <previous_dir>` | Diff raw audio and events against a prior library/version directory using identical scope. `--changes-only` omits unchanged entries (mutually exclusive with `--summary`) |
| `--offline` | Interpret the first positional path as an existing V4 library, version, or target directory. Supports single-track playback/save and `--export` without a game client |
| `--snapshot <name>` | Create or read a named snapshot under the library root (for `--collect`, `--offline`, and `--compare`) |
| `--jobs N` | Worker thread count (`1`–`8`, default `1`) for source hashing during `--collect` and `--compare` only |
| `--summary` | Omit detailed item lists in media directory or batch responses, keeping totals, statuses, and errors |
| `--progress` | Emit line-delimited JSON progress events to `stderr` while keeping `stdout` as a single final JSON object |

`--audit`, `--collect`, `--compare`, and `--offline` are mutually exclusive. Multi-target `--export <dir>` creates one subdirectory per target under `<dir>`.

## Reading Results and Exit Codes

For automation, use the English identifiers. Errors include a readable `error` message, a stable `error_code` and its `error_params`. For batch jobs also check `targets[]` and individual failures such as `export_errors[]` and `archive_errors[]`.

| Error code | How to respond |
| --- | --- |
| `audio_locale_required` | `choice="locale"`. Pass a value from `error_params.available` to `--locale` |
| `audio_locale_unavailable` | The requested pack in `error_params.requested` is unavailable. Check `available`. This case has no missing-choice flag |
| `media_source_required` | `choice="source"`. Pass the chosen location's `source` to `--source` |
| `source_changed` | Run the query again and check the new candidates |
| `wav_stream_failed` | Could not write a complete WAV. `error_params.expected` gives the expected frame count. Check the original audio and the WAV size limit |

Once `lau` enters application execution, `stdout` always contains one JSON object. Parse it (e.g., `ConvertFrom-Json` in PowerShell or `jq`) and check `$LASTEXITCODE` immediately; keep `stdout` and `stderr` separate when `--progress` is enabled.

| Exit Code | `status` | Meaning & Next Action |
| ---: | --- | --- |
| `0` | `ok` | Completed cleanly. For `--search`, also inspect `search.status` |
| `1` | `failed` | Inspect `error`, requested scope, source paths, and output permissions |
| `2` | Usage error | `argparse` / validation error written to `stderr` (no JSON object on `stdout`) |
| `3` | `partial` | Usable results were produced alongside multi-source ambiguity, missing media, or unresolved event links |
| `130` | `cancelled` | Interrupted (`Ctrl+C`); check completed targets and remaining counts |

For single-target runs, inspect `request`, `versions`, and `locale` alongside the query/export payload. For multi-target runs, check `totals.statuses` and `totals.unstarted` first, then iterate over `targets[]`.

- When comparing all champions or all maps, `target_changes` reports roster differences. Targets found only in the current client are marked `skipped`. Audio and event counts cover shared targets only. Explicit `--target` checks just the requested entries.
- `positions` counts container audio references, whereas `multiple_sources` counts media IDs appearing in more than one container (`positions` can therefore exceed unique media IDs).
- `batch.completed`, `written`, `reused`, and `unavailable` track delivery progress (`--export` counts output files; `--collect` counts audio references; `written_bytes` counts newly written audio bytes only).
- `unresolved` flags incomplete resolution; `--audit` and `--collect` additionally report `relations`, `relation_issues`, and `missing_media`; per-file export failures appear in `export_errors`.
- A `--category` filter or an explicit selection from `--event` preserves references that could not be located. In a single-target audit summary, `relations.missing_media` counts affected event declarations. A comparison counts these events in `event_counts.unverified` and returns `3` even if all originals match.
- `query_wad_bytes` and `wad_bytes` report cumulative WAD bytes requested after query resolution and at request completion. `query_ms`, `pcm.ready_ms`, and `total_ms` are all elapsed timestamps measured from request start (do not add them together); per-target durations in batch runs live in `targets[].ms`.

### Example: Why `--audit` Can Exit With Code `3`

Running the 3-target audit above against CN patch `16.24.8476386` (`zh_CN`) finishes all 3 targets (`totals.unstarted == 0`) with:

| Target | `status` | `positions` | `multiple_sources` | Unresolved Events | Missing-Media Events |
| --- | --- | ---: | ---: | ---: | ---: |
| `Kayle:*` | `partial` | 1,281 | 1 | 0 | 0 |
| `Yasuo:0` | `ok` | 221 | 0 | 0 | 0 |
| `map:11` | `partial` | 5,179 | 303 | 304 | 15 |

Kayle has 1 media ID present in multiple container locations (requiring `--source` if selected individually), and Map 11 contains 304 events with incomplete play graphs plus 15 events referencing absent media (`unavailable` is `0` across all three). Re-run `--audit` without `--summary` to inspect the exact event records.

For exact flag definitions and validation rules, see [`__main__.py`](../../../lol_audio_unpack/__main__.py) and [`request.py`](../../../lol_audio_unpack/app/request.py).
