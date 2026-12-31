# CLI Arguments, JSON Output, and Exit Codes

[Documentation Index](../README.md) · [CLI Quick Start](../cli-package.md) · [Python API](python_api.md) · [简体中文](../../api/cli_api.md)

These commands work with current source and new portable builds. Replace `lau` with `.\lau.exe` on Windows, `./lau` on Linux or macOS, or `uv run --locked lau` from source. For pre.1, see [Upgrading Existing Scripts](#upgrading-existing-scripts).

Run `lau`, `lau -h` or `lau --help` to see installed versions, available revisions and commands offline. `lau help export` gives the same help as `lau export --help`. Choose either of the following equivalent commands.

~~~powershell
$client = 'C:\Riot Games\League of Legends'
lau export Annie --game $client --locale en_US --skin 1 --output .\Clips --format wav
lau --game $client --locale en_US --champion Annie --skin 1 --export .\Clips --format wav
~~~

Place common options before the command or after its full name. Put command-specific options after it. Spell out each option. Only `--skin`, `--target` and, where supported, `--select` can repeat. Pass a champion by position or by `--champion` once. When using `--export --output DIR`, give the path only once.

## Message language

Both `lau` and `lau web` read `LAU_CLI_LANG` at startup. Set `$env:LAU_CLI_LANG = 'en'` in PowerShell or `export LAU_CLI_LANG=en` in Bash or zsh. Use `zh` for Simplified Chinese, `en` for English, or `auto` for automatic selection. An empty, unset or unrecognized value also selects automatic mode.

Windows uses the user's display language list. macOS uses the preferred language list. Linux takes the first nonempty value of `LC_ALL`, `LC_MESSAGES`, and `LANG`. With a regular message locale, it checks the `LANGUAGE` list first, then the message locale. The C, C.UTF-8 and POSIX locales, or a missing or invalid locale, select English. The first supported variant of `zh` or `en` wins, with English as the fallback.

The terminal language also controls generated names. Your `--filename`, `--wav` and `--wem` choices stay intact. Choose the [workbench language](../workbench.md#language-and-game-audio) separately. `--locale` selects the game audio pack. The result’s `metadata_locale` identifies the text pack used.

## Sources and Languages

Choose one source per command. Omitting it uses the confirmed local game, even if the workbench last opened a CDN patch or an offline library.

- **Local game**. Point `--game DIR` to the game root, `Game`, `LeagueClient` or `League of Legends.app` on macOS. Run `lau list locales --game $client` to check installed audio. A single pack is selected automatically. For multiple packs, add `--locale en_US` unless you saved a choice for this client.
- **Online patch**. Run `lau list versions` to see live patches and PBE, then use `lau list locales --cdn 16.24` with a listed patch or `lau list locales --cdn pbe`. If refresh fails and cached live data is used, the result flags it as `stale`.
- **Manifests**. Provide `--game-manifest` and add `--lcu-manifest` for the full roster and lobby audio. Each accepts a 16-digit hexadecimal ID or a nonempty file up to 64 MiB. You can mix IDs and files. Prefix a filename that looks like an ID with `./`. Both manifests must match on major and minor versions. An invalid LCU stops the request. With GAME alone, use internal names to find in-game audio.
- **Offline library**. `--library DIR` uses only saved audio and its recorded language. If several versions exist, pass a version folder from `error_params.available`. For several targets, choose an internal champion name or `--map ID`. See [Offline Selection](../audio-and-output.md#offline-selection).

~~~powershell
lau list skins Annie --cdn 16.24 --locale en_US
lau list locales --game-manifest .\game.manifest --lcu-manifest .\lcu.manifest
lau list media Yasuo --library .\VoiceLibrary --skin 0
~~~

Manifest files can still require downloads. `--bundle-url` accepts only an official Riot HTTPS bundle directory. With the default URL, online patches and ID-only input can reuse verified local data. `list maps` only lists maps. Large CDN map requests prompt for confirmation. The reported WAD size can differ from the actual download. For scripts, pipes or `--json`, add `--allow-large-download` to approve those requests.

## Scope Selection

Use an internal name, numeric ID or localized name without spaces or punctuation. For names with spaces, find the alias with `lau list champions "Miss Fortune"`. `lau list skins Annie` shows the number to pass to `--skin`. In JSON, use `skins[].skin`. Annie’s skin 1 has full ID 1001, so use `--skin 1`.

| Arguments to `lau export` | Selected audio |
| --- | --- |
| `Annie` | The whole champion, including all skins, stages, chromas and one set of lobby sounds |
| `Annie --skin 0` | Base skin only |
| `Annie --skin 1 --skin 2` | Skins 1 and 2, counting shared locations once. Even listing every number leaves out lobby sounds |
| `Annie --category Lobby` | Pick and ban lines and the champion select effect only |
| `Annie --skin 1 --category Lobby` | Skin 1 plus lobby sounds |
| `--target Annie --target Yasuo:2 --target map:11` | All of Annie, Yasuo skin 2 and map 11. Only Annie includes lobby audio |
| `--all-champions --category Lobby` | Lobby sounds for all recognized champions |

`--category Lobby` cannot be combined with maps, skills or in-game events. Other `--category` values filter raw declarations such as `Yasuo_Base_VO`. Use `--ownership` to check which skins share a champion’s containers. `declared_by` lists full skin IDs. `owner` records attribution.

## Query Modes

`list` and `search` are read-only. Both columns omit `lau` and source options. Pick one query in option-only mode. Only `--media` and `--event` can be combined with playback, saves or exports.

| Command | Options only |
| --- | --- |
| `list locales`, `list maps` | `--locales`, `--maps` |
| `list champions [keyword]` | `--champions [keyword]` |
| `list skins Yasuo` | `--champion Yasuo --skins` |
| `search Yasuo R` | `--champion Yasuo --search R` |
| `list events Yasuo --contains YasuoR` | `--champion Yasuo --events YasuoR` |
| `list media Yasuo` | `--champion Yasuo --media` |
| `list media Yasuo --event NAME` | `--champion Yasuo --event NAME` |

Ability and event queries cover all skins by default. Add `--skin 0` for the base skin alone. `search` accepts ability keys, `passive`, `ult`, `ultimate`, `大招` and ability names from local data. Quote multiword names such as `"Last Breath"`. Check `search.status` for `matched`, an unrecognized keyword (`unknown`) or a recognized skill without results (`no_match`). See `events[].evidence` for match details.

Omit the substring to list all events. Substring matches ignore case. To find playable audio, use `--event` with the exact name or list media directly.

## Multi-Source Media

For champions, `--category` filters the original declarations. A voice event can also reference files in the sound effects bank. On the CN 16.24 client with Chinese audio, `--event Play_vo_Urgot_FirstEncounter3DAhri` on base Urgot finds one voice clip and seven effects. Adding `--category Urgot_Base_VO` still returns all eight.

`candidates[].id` is the Wwise media ID, and `locations` lists every container occurrence within the requested scope. For instance, on patch `16.24`, Map 11 contains a music ID (`1033476362`) present in both standard and seasonal containers plus short preload banks. List all locations first, then pass the exact `source` string to select the standard WPK track.

~~~powershell
$map = @('--game', $client, '--map', '11', '--locale', 'en_US', '--media')
$music = lau @map --json | ConvertFrom-Json
$locations = ($music.candidates | Where-Object id -eq 1033476362).locations
$locations | Format-Table bytes, source -Wrap
$source = 'Map11.wad.client/ASSETS/Sounds/Wwise2016/SFX/Shared/MUS_Map11_audio.wpk'
if ($source -cin $locations.source) {
    lau @map --select 1033476362 --location $source --pcm
}
~~~

A media listing can return `partial` when some IDs have multiple locations. To pick one, copy the entire `source` from `locations` into `--location` (also `--source`). If it remains ambiguous, the command fails. Lobby OGGs share a champion ID. Select a location to choose a specific line or effect.

## Playback and Export

Choose one track with `--select ID` and add `--event NAME` and `--location SOURCE` when needed. A single-target directory export, snapshot or comparison accepts several `--select` options. Omitting IDs from an export keeps all selected locations.

- `--pcm` decodes up to 4,096 frames and reports audio parameters without playing or saving the sound.
- `--play` plays synchronously. Linux requires `aplay` and macOS uses `afplay`. `--wem FILE` saves the original WEM or, for lobby audio, an `.ogg` file. `--wav FILE` decodes a selected WEM or OGG to a complete WAV. You can combine these three operations. Use different file paths in existing folders. Single-file saves refuse to overwrite files. If the `--wem` file already exists, LAU leaves it intact and still tries to save the `--wav` file. When only one of the two saves succeeds, the exit code is `3`.
- `--sample-format` (also `--wav-format`) applies to playback, probing and WAV conversion. Choose `pcm16` (default), `pcm24`, `pcm32`, `float` or `auto` (native decoder format). LAU preserves the original sample rate and ignores embedded loop points.

Directory exports use `export` or `--export` and default to `exports/` under the storage folder. `--output DIR` changes the destination for this run, keeping the same naming and folder layout. Without a saved preference, the CLI uses `--format original` (also `wem`). `wav` converts WEMs to WAV. `both` keeps the WEM and the WAV. **All three modes write a lobby OGG only once, in its original format.**

A regular directory export merges identical files of the same format within that job. If two different WEMs produce identical WAVs, `both` keeps both WEMs and one WAV. The library keeps the originals and their event links. Previous exports stay on disk.

`--group-type` groups by audio type and `--group-event` by event, with type first when combined. A sound linked to multiple events is written under each event. For a single recording, set `--filename NAME` without a path. LAU adds the extension.

The CLI exports originals as separate copies by default. With `--hardlink`, both folders must be on the same volume and the file system must support hard links. In-place edits change the library original too. When switching between copies and hard links, the CLI keeps the existing file and reports a name conflict even if the content matches. Choose another folder with `--output` or a different name for a single recording.

Previewing, saving or exporting from a game or CDN also saves the originals. See [Media Library and Exports](../audio-and-output.md).

## Batch Targets and Tasks

Repeat `--target` to combine selections. `Annie` and `'Annie:*'` both select the whole champion. LAU merges selections per champion and still reports any invalid skin numbers. Choose one map with `--map ID`. `0` is Common. `--all` is short for `--all-champions --all-maps`, including standard and verified Classic champions, lobby audio and Common.

Choose one of named targets, full selection or a single object. Named targets and full selection cannot take `--skin`, `--event` or `--select`. Giving batch targets alone summarizes available media. Export requires an explicit scope. These examples assume a saved client and language.

~~~powershell
lau audit --target 'Kayle:*' --target Yasuo:0 --target map:11 --json --summary
lau collect Yasuo --skin 0 --to .\VoiceLibrary
lau compare Yasuo --skin 0 --against .\VoiceLibrary --changes-only
~~~

`audit` checks media and event links. `collect` saves a fixed baseline. `compare` compares the same scope. `--changes-only` lists changes and unverified entries and cannot be combined with `--summary`. These three tasks use a local game. Their option-only forms are `--audit`, `--collect DIR` and `--compare DIR`.

Use `--snapshot NAME` when collecting, comparing or reading a library. For collection and comparison, `--jobs N` sets the hashing thread count from 1 to 8. WAV conversion is scheduled separately.

## Settings and Updates

~~~powershell
lau config get --show-origin --json
lau config set game $client --locale en_US
lau config set output .\Clips
lau config unset output
lau update --channel stable --json
~~~

`config get [KEY]` shows effective settings. Add `--show-origin` to see where each value came from. Save a value with `config set KEY VALUE` or clear it with `config unset KEY`. LAU validates the game and audio pack together and remembers a language for each installation. Setting `locale` alone requires a confirmed game. Clearing `output` restores `exports/` under the storage folder. Other keys are `format`, `sample_format`, `web.open_browser`, `update.channel` and `update.auto_check`. Booleans take `true` or `false`.

The CLI and workbench share `settings.json`. `--game`, `--locale` and `--output` apply to the current run. Relative paths start from your working directory. Use `lau web [DIR]` or `lau --web` to open the [workbench](../workbench.md), where you can change the source and confirm storage on first use.

`lau update` waits for the result of an online check and provides verified manual download links. `--channel stable` and `--channel preview` override the saved channel for one check. Without a saved channel, LAU follows the installed one. Changing channels keeps the same download route. Installation is manual. Back up your settings and library before reverting to an older release. A source checkout without portable installation details reports that updates are unavailable.

## Reading Results and Exit Codes

New commands print readable text by default. In scripts, pass `--json` and check the identifiers. Errors include a readable `error` message, a stable `error_code` and its `error_params`. For batch jobs also check `targets[]` and individual failures such as `export_errors[]` and `archive_errors[]`.

| Error code | How to respond |
| --- | --- |
| `audio_locale_required` | `choice="locale"`. Pass a value from `error_params.available` to `--locale` |
| `audio_locale_unavailable` | The requested pack in `error_params.requested` is unavailable. Check `available`. This case has no missing-choice flag |
| `media_source_required` | `choice="source"`. Pass the chosen location's `source` to `--location` |
| `source_changed` | Run the query again and check the new candidates |
| `wav_stream_failed` | Could not write a complete WAV. `error_params.expected` gives the expected frame count. Check the original audio and the WAV size limit |

With `--json`, stdout contains one final object. In PowerShell, use `ConvertFrom-Json` and check `$LASTEXITCODE` immediately. When LAU recognizes `--json`, argument errors include a `stage` and a hint. Unparseable invocations can produce only stderr.

For media listings and batch tasks, `--json --summary` gives source details, totals, output paths, elapsed time and an `exceptions` section with totals, reasons and up to three examples. Omit `--summary` for full details. Exact-event and offline media listings do not accept `--summary` or `--progress`. Long tasks show progress in interactive terminals. Pipes, redirection, `--json` and `--summary` suppress automatic progress. Explicit `--progress` writes one JSON progress event per line to stderr.

| Exit Code | `status` | Meaning & Next Action |
| ---: | --- | --- |
| `0` | `ok` | Completed cleanly. For `--search`, also inspect `search.status` |
| `1` | `failed` | Inspect `error`, requested scope, source paths, and output permissions |
| `2` | Usage error | Check the argument error or stderr for the rejected combination |
| `3` | `partial` | Usable results were produced alongside multi-source ambiguity, missing media, or unresolved event links |
| `130` | `cancelled` | Interrupted (`Ctrl+C`). Check completed targets and remaining counts |

For single-target runs, inspect `request`, `versions`, and `locale` alongside the query/export payload. For multi-target runs, check `totals.statuses` and `totals.unstarted` first, then iterate over `targets[]`.

- When comparing all champions or all maps, `target_changes` reports roster differences. Targets found only in the current client are marked `skipped`. Audio and event counts cover shared targets only. Explicit `--target` checks just the requested entries.
- `positions` counts container audio references, whereas `multiple_sources` counts media IDs appearing in more than one container (`positions` can therefore exceed unique media IDs).
- `batch.completed`, `written`, `reused`, and `unavailable` track delivery progress. `export` counts files and `collect` counts audio references. `written_bytes` counts newly written audio bytes only.
- `unresolved` flags incomplete resolution. `audit` and `collect` additionally report `relations`, `relation_issues` and `missing_media`. Per-file export failures appear in `export_errors`.
- A `--category` filter or an explicit selection from `--event` preserves references that could not be located. In a multi-target audit summary, `totals.relations.missing_media` counts affected event declarations. A comparison counts these events in `event_counts.unverified` and returns `3` even if all originals match.
- `query_wad_bytes` and `wad_bytes` report cumulative WAD bytes requested after query resolution and at request completion. `query_ms`, `pcm.ready_ms`, and `total_ms` are all elapsed timestamps measured from request start (do not add them together). Per-target durations in batch runs live in `targets[].ms`.

### Why an audit can return 3

The three-target example above ran on CN 16.24.8476386 with `zh_CN` audio. All targets started (`totals.unstarted` was 0). The detailed report without `--summary` showed 1,284 locations for Kayle, including three lobby sounds. One ID had multiple locations. Yasuo’s base skin had 221 locations and passed. Map 11 had 5,179 locations, 304 unresolved events and seven events with missing audio. The overall exit code was `3` and usable results remained available.

## Upgrading Existing Scripts

~~~powershell
lau $client Yasuo --locale en_US --search R
lau .\VoiceLibrary Yasuo --offline --skin 0 --events
~~~

- Path-first scripts still get JSON by default. A single champion defaults to the base skin. Use `--all-skins` for every skin and add `--lobby` for champion select audio. `--export DIR` keeps ID-based filenames. Omitting the path generates descriptive names. The old `wav` and `both` modes still convert OGGs, and summaries retain per-target results.
- For folders named like commands, use `./web`, `./export` or `--game ./export`. New Windows builds include a `lau-web.bat` shortcut. Change scripts that used `lau-web.exe` to `lau.exe web`. Linux and macOS support `./lau web` and `./lau-web`.
- Check old settings and library locations and let any storage move finish before upgrading. The first explicit save merges old settings. Favorites and task history stay separate. If a baseline has a different skin or lobby selection, follow the hint or `error_params.legacy_command` to reproduce its scope.
- Missing audio packs and unknown targets are reported as errors. Other valid targets still run. Partial results return `3` and total failure returns `1`. A shared write failure such as a full disk stops further work. After fixing the problem, check the source, language and selection before rerunning the same command.

[Command definitions](../../../lol_audio_unpack/cli_help.py) · [Option parser](../../../lol_audio_unpack/cli_syntax.py) · [Request validation](../../../lol_audio_unpack/app/request.py)
