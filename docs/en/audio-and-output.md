# Media Library, Exported Files, and Game Versions

[Documentation Index](README.md) · [CLI Reference](api/cli_api.md) · [Storage Architecture *(Chinese)*](../architecture.md#保存和复用) · [简体中文](../audio-and-output.md)

Use `--wav FILE` for a single WAV or `export --format wav` to convert a batch of WEMs. Keep a V4 media library when you want to retrieve raw originals after the game updates. Run `collect` before a patch if you also want to compare what audio or event links changed between two versions.

## V3 output

**Choose a new folder and rebuild your V4 library from the game client.**

For a few clips, search the client directly. Saving a favorite or exporting a clip adds the original to the library. To save a larger selection, open **Batch** and choose to save only to the library (**Archive** on older pages). In a [development benchmark](../performance-comparison.md#三种配置实测) on the CN 16.24 client, the CLI took about two minutes to archive originals for the standard roster, all skins and local maps with `--collect`.

**Once you have checked the new library, you can delete V3 output you no longer need.** Keep WAVs used by active projects, edited files, and sounds missing from the current game client. If an editor still references the old paths, relink the files first or leave them in place.

## Which Operations Write Files

| CLI operation | Saves originals | Other results |
| --- | --- | --- |
| List names, events, media or use `--pcm` alone | No | Terminal output |
| `audit`, `compare` | No | Audit or comparison report |
| `--play` | Incremental | Synchronous playback |
| `--wem`, `--wav`, `export` | Incremental | Standalone originals or WAV files |
| `collect --to DIR` | In the chosen library | A fixed snapshot with version and target manifests |

Playing, saving or exporting from a game or CDN adds originals to `versions/auto-*`. For single-target commands, `originals.version` points to that folder. Workbench favorites also save originals. Workbench playback depends on your [auto-save preference](workbench.md#listen-and-save-favorites). Use `collect` with a local game to create a fixed baseline for `compare`.

An original may already be saved when conversion or export fails. Check `originals`, `error`, `export_errors` and `batch` separately. `--library` only reads saved content.

## WAV files across platforms

Your saved format takes priority. With no saved preference, the local workbench starts on WAV when connected to the new service. The CLI keeps originals by default. For directory exports, `wav` converts WEMs to WAV and `both` keeps both formats. Both options keep lobby OGGs in their original format, once per track. To convert one OGG to WAV, [select its exact location](api/cli_api.md#multi-source-media) and use `--wav FILE`.

WAV conversion defaults to PCM16. For mono and stereo Wwise Vorbis WEMs, the same input and sample format produced byte-identical WAV files on Windows x64 and Linux x86_64 in our checks. With `auto`, these tracks use Float32. Other codecs, surround sound and macOS arm64 still need separate verification.

V4 uses the same `wwise-vorbis-v1` rule for these files with pyvgmstream 0.2.0 and 0.3.0. Integer samples may round differently than in V3. You can keep playing and editing your existing WAVs. For a byte-for-byte comparison, export the same originals to a new folder with V4.

## Language and export paths

New workbench exports use the interface language at submission for action labels. Export names independently follow the interface by default or use the original names for the audio pack. The game audio pack determines the recording and locale folder. Champion, skin and map names come from the available game data. These examples use Yasuo's base skin with folders and type grouping enabled, without a version folder. Paths start under `exports/`. Media IDs can vary by patch or audio pack.

| Interface | Export names | Relative path |
| --- | --- | --- |
| English | English | `en_US/Yasuo/Base Skin/VO/R Ability · Play_vo_Yasuo_YasuoR_cast3D - 133696230.wav` |
| 简体中文 | English | `en_US/Yasuo/原皮肤/VO/R 技能 · Play_vo_Yasuo_YasuoR_cast3D - 133696230.wav` |
| English | English | `zh_CN/Yasuo/Base Skin/VO/R Ability · Play_vo_Yasuo_YasuoR_cast3D - 1578307795.wav` |
| English | 简体中文 | `zh_CN/亚索/Base Skin/VO/R Ability · Play_vo_Yasuo_YasuoR_cast3D - 1578307795.wav` |

Custom names, raw event names, IDs, source suffixes and extensions stay intact. The CLI uses its [message language](api/cli_api.md#message-language) for generated names. New commands use the same naming rules with an explicit directory. Set `LAU_CLI_LANG` to keep names consistent in scripts.

A champion voice event can include sound effects. Event lookup checks the champion's main archive and the selected language pack. Exporting by type keeps voice clips in `VO` and effects in `SFX`. An offline library shows the links saved at the time of import. To save a new snapshot, run `collect` against the client with a new `--snapshot` name.

Some events use the Wwise Silence plug-in. Silent branches have no audio file, so audits do not count them as missing. You can still preview and export audio from other branches of the same event.

Changing languages leaves existing files and library entries in place. A new export to a different path can create another copy. The library continues to reuse identical originals. Retrying failures or repeating a workbench export keeps the original naming language.

## Saving the Current Patch

This example saves the voice clips for one event on Yasuo’s base skin. Use a new portable build or replace `.\lau.exe` with `uv run --locked lau` from source. Set `$client` to your game directory. Choose a writable library folder with an existing parent.

~~~powershell
$client = 'C:\Riot Games\League of Legends'
$voice = @('Yasuo', '--game', $client, '--locale', 'en_US', '--skin', '0', '--event', 'Play_vo_Yasuo_YasuoR_cast3D')
$library = '.\VoiceLibrary'
$saved = .\lau.exe collect @voice --to $library --json | ConvertFrom-Json
$saved | Select-Object status, version_dir, collection, batch, relations, error
~~~

Note `version_dir` (identifies this patch build and target plan) and `collection` (points to the completed single-target manifest folder). Multi-target runs report per-target paths under `targets[].collection`. If `status` is `partial`, inspect any missing media or unresolved relations before relying on the snapshot.

You can immediately query and export WAVs from the archived target without a default storage setting or the game client.

~~~powershell
if (-not $saved.collection) { throw 'Target does not have a published collection manifest yet' }
.\lau.exe list events --library $saved.collection
.\lau.exe export --library $saved.collection --output .\VoiceWav --format wav
~~~

For a large archive, use `audit` to check target and entry counts before running `collect`.

~~~powershell
$all = @('--game', $client, '--locale', 'en_US', '--all')
.\lau.exe audit @all --summary
.\lau.exe collect @all --to .\FullLibrary --json --summary --progress
~~~

`--all` is short for `--all-champions --all-maps`. It includes standard and verified Classic champions, all skins, stages and chromas, lobby audio, Common and numbered maps. Each mode keeps its own entries.

For just one mode, specify the internal name or ID. The following command saves Classic Wukong. Use `MonkeyKing` for standard Wukong.

~~~powershell
.\lau.exe collect --game $client --locale en_US --target Jade_Wukong --to .\ClassicLibrary --summary
~~~

For specific skins without lobby audio, use `--target Kayle:66 --target Kayle:67 --target Yasuo:0`. Named targets cannot be combined with full selection.

## Offline Selection

`--library` accepts a library root, version folder or completed target folder. Automatic `auto-*` records containing audio also count as versions. Use `--library DIR --snapshot NAME` to open a named snapshot from the library root. If several versions are present, choose a listed path from `error_params.available` and pass it to `--library`. When a version contains several targets, specify a listed internal champion name or `--map ID`. A single target can be inferred.

Offline queries use the saved language and event links. Filter by skin, ability key, event or media. `--category Lobby` selects saved lobby sounds alone or together with explicit skins. A skin by itself excludes lobby audio. Other raw categories, `--locale`, `--ownership`, named batch targets and full selection do not apply. If event links are missing, use `list media` to browse saved originals.

The following commands assume a single version in the library.

~~~powershell
.\lau.exe search Yasuo R --library .\FullLibrary --skin 0
.\lau.exe list media --library .\FullLibrary --map 11
~~~

## Comparing Updates and Resuming Jobs

After League of Legends updates, run `compare` with **the same selection** against the previous `version_dir`.

~~~powershell
if (-not $saved.version_dir) { throw 'Specify the previously archived version directory' }
$diff = .\lau.exe compare @voice --against $saved.version_dir --changes-only --json | ConvertFrom-Json
$diff | Select-Object status, content_counts, relation_counts, event_counts, error
$diff.changes
$diff.event_changes
~~~

| What You Want to Check | Fields to Inspect |
| --- | --- |
| Did the raw audio bytes change? | `content_counts` and `changes[].content` compare raw originals by media ID and container source |
| Did event or skin links for a track change? | `relation_counts`, `relations_changed`, and `skins_changed` (multi-skin scope, `null` when relation evidence is incomplete) |
| Did an event's actions or targets change? | `event_counts` and `event_changes` compare actions and targets by raw event name |
| Did the champion or map roster change? | For the selected roster, `target_changes.previous_only` lists targets found only in the archive. `current_only` lists those found only in the current client. Explicit `--target` selections skip the roster check |

Full comparisons treat standard and Classic champions separately. If the archive contains only `Annie` and the current client also has `Jade_Annie`, the latter appears in `current_only` with status `skipped` in `targets`. Only Annie’s standard audio and events are compared. The roster change makes the result partial and leaves the old snapshot untouched. Both `--summary` and `--changes-only` retain roster differences.

`same` and `changed` describe verified audio content. `new` and `previous_only` indicate that a position appears on one side only. A renamed container can produce both. `unverified` indicates insufficient evidence. Event links can still change or remain unverified when all originals match. An exact `--event` lookup fails if that name disappears. To track added and removed events, archive entire skins or champions with `collect`.

`compare` leaves the old snapshot intact. Repeat `collect` to archive the new patch in the same library and reuse identical originals. If an older snapshot used a different skin or lobby selection, follow the [path-first command hint](api/cli_api.md#upgrading-existing-scripts) to compare the original scope.

After an interruption, check the patch, language, selection and paths before rerunning the command. LAU checks existing files and fills gaps. A hotfix or a changed default may give the same command a different scope. Use `--snapshot` to keep both sides of a hotfix or preserve a conflicting record.

Use a unique name of 1–64 characters matching `[a-z0-9][a-z0-9_-]*`.

~~~powershell
.\lau.exe collect @voice --to $library --snapshot patch2
.\lau.exe list events Yasuo --library $library --snapshot patch2
.\lau.exe compare @voice --against $library --snapshot patch2
~~~

## Adding Clients in the Workbench

In the Workbench (`lau web`), choose the game directory source and enter or paste a full local client path. If you select the `Game` subfolder, the Workbench validates the layout and resolves the client root automatically, displaying the detected region, patch version, and installed audio locales.

Pick an audio locale and confirm (`进入工作台` on first launch, `应用切换` afterwards). Confirmed clients remember their last selected locale across restarts while re-checking current patch versions and available language packs. Temporarily unmounted drives are hidden without deleting saved entries.

Windows and macOS support native folder pickers (`League of Legends.app` bundles can be selected directly on macOS) as well as manual text entry. Linux uses manual path entry (`输入其他目录…`) for client, storage, save-as, and re-run dialogs. Paths are resolved on the machine running `lau web` (for example, `/mnt/d/Games/League of Legends` when running inside WSL).

## Storage Layout and Backups

Storage defaults to `output/` beside the portable executable or in the repository root when running from source. The system drive and your home folder are both fine. `--output` changes this export’s destination. `config set output DIR` saves a preferred destination. Both leave the original library in place. To create an independent library, use `collect --to DIR` with a local game, then export offline with `--library`.

~~~text
output/
├── library/
│   ├── library.json          Library marker
│   ├── objects/              SHA-256 deduplicated raw WEM and lobby OGG originals
│   └── versions/             Incremental auto-* records, collected versions, and named snapshots
└── exports/                  Default export destination
~~~

`collect --to DIR` creates `library.json` directly inside `DIR`. Wait for active writes to finish and copy the whole library. The manifests need `objects/` to provide audio. Originals need `versions/` to retain their patch and event links.

Single-file saves refuse to overwrite files. Directory exports reuse matching files. The CLI keeps the existing file and reports a conflict if the content differs or if you switch between a hard link and a separate copy at the same path. Choose a different folder to keep both. Editing files under `objects/` or hard-linked exports changes the library itself. Restoring a copy's original size and modification time after editing can hide the change from reuse checks.

In the workbench, opening an existing library switches the active source. Changing the storage location in Settings moves the library, leaving previous exports in place.

The CLI and workbench share `config/settings.json`. Before launch, `LAU_CONFIG_DIR` can select a writable local configuration folder outside the library. Let any storage move finish and back up the configuration folder before upgrading. The first explicit save merges existing settings. Favorites and history remain in `profile.sqlite3` and update verification records stay in `v4-updates.sqlite3`. See [paths.py](../../lol_audio_unpack/app/paths.py).
