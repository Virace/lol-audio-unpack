# Media Library, Exported Files, and Game Versions

[Documentation Index](README.md) · [CLI Reference](api/cli_api.md) · [Storage Architecture *(Chinese)*](../architecture.md#保存和复用) · [简体中文](../audio-and-output.md)

Use `--wav` or `--export --format wav` when you need standalone files for an editor. Keep a V4 media library when you want to retrieve raw originals after the game updates. Run `--collect` before a patch if you also want to compare what audio or event links changed between two versions.

## V3 output

**Choose a new folder and rebuild your V4 library from the game client.** V4 uses a different folder layout and index, so it cannot open a V3 output folder as a library.

For a few clips, search the client directly. Saving a favorite or exporting a clip adds the original to the library. To save a larger selection, choose **Batch → Archive**. In a [development benchmark](../performance-comparison.md#三种配置实测) on the CN 16.24 client, the CLI took about two minutes to archive originals for the standard roster, all skins and local maps with `--collect`.

**Once you have checked the new library, you can delete V3 output you no longer need.** Keep WAVs used by active projects, edited files, and sounds missing from the current game client. If an editor still references the old paths, relink the files first or leave them in place.

## Which Operations Write Files

| Request Against a Game Client | Archives Raw Originals | Additional Output |
| --- | --- | --- |
| Roster/event/candidate/media queries or standalone `--pcm` | No | JSON on `stdout` |
| `--audit`, `--compare` | No | Audit or diff report on `stdout` |
| `--play` | Incremental (`auto-*`) | Synchronous audio playback |
| `--wem`, `--wav`, `--export` | Incremental (`auto-*`) | Selected raw original(s) or WAV file(s) |
| `--collect <library_root>` | Explicit version snapshot | Fixed-scope version & per-target manifests |

Everyday playback, favorites, and exports incrementally save the originals you touch under `versions/auto-*` (reported in `originals.version` for single-target runs). `--collect` builds a complete version snapshot for a fixed target scope so you can archive a patch or run `--compare` later. Note that raw originals may already be saved even if a subsequent transcode or file export fails — check `originals`, `error`, `export_errors`, and `batch` separately. `--offline` reads only what is already stored in the library and cannot fetch previously unarchived tracks.

## WAV files across platforms

The workbench and CLI default to PCM16 WAV. For mono and stereo Wwise Vorbis WEMs, the same input and sample format produced byte-identical WAV files on Windows x64 and Linux x86_64 in our checks. With `auto`, these tracks use Float32. Other codecs, surround sound and macOS arm64 still need separate verification.

V4 uses the same `wwise-vorbis-v1` rule for these files with pyvgmstream 0.2.0 and 0.3.0. Integer samples may round differently than in V3. You can keep playing and editing your existing WAVs. For a byte-for-byte comparison, export the same originals to a new folder with V4. Existing V4 libraries still work.

## Language and export paths

New workbench exports use the interface language at submission for action labels. Export names independently follow the interface by default or use the original names for the audio pack. The game audio pack determines the recording and locale folder. Champion, skin and map names come from the available game data. These examples use Yasuo's base skin with folders and type grouping enabled, without a version folder. Paths start under `exports/`. Media IDs can vary by patch or audio pack.

| Interface | Export names | Relative path |
| --- | --- | --- |
| English | English | `en_US/Yasuo/Base Skin/VO/R Ability · Play_vo_Yasuo_YasuoR_cast3D - 133696230.wav` |
| 简体中文 | English | `en_US/Yasuo/原皮肤/VO/R 技能 · Play_vo_Yasuo_YasuoR_cast3D - 133696230.wav` |
| English | English | `zh_CN/Yasuo/Base Skin/VO/R Ability · Play_vo_Yasuo_YasuoR_cast3D - 1578307795.wav` |
| English | 简体中文 | `zh_CN/亚索/Base Skin/VO/R Ability · Play_vo_Yasuo_YasuoR_cast3D - 1578307795.wav` |

Custom names, raw event names, IDs, source suffixes and extensions stay intact. The CLI uses its [message language](api/cli_api.md#message-language) for generated names. With an explicit export directory it still uses media IDs. Set `LAU_CLI_LANG` to keep names consistent in scripts.

A champion voice event can include sound effects. Event lookup checks the champion's main archive and the selected language pack. Exporting by type keeps voice clips in `VO` and effects in `SFX`. An older offline library retains its saved links. To capture the new links, run `--collect` against the client with a new `--snapshot` name.

Some events use the Wwise Silence plug-in. Silent branches have no audio file, so audits do not count them as missing. You can still preview and export audio from other branches of the same event.

Changing languages leaves existing files and library entries in place. A new export to a different path can create another copy. The library continues to reuse identical originals. Retrying failures or repeating a workbench export keeps the original naming language. Older records without this setting use Chinese action labels and the original game names and keep their original audio selection.

## Saving the Current Patch

Start with a single event to verify your paths. Replace `$client` with your game directory and choose a writable library folder (its parent directory must exist):

~~~powershell
$client = 'C:\Riot Games\League of Legends'
$voice = @($client, 'Yasuo', '--locale', 'en_US', '--event', 'Play_vo_Yasuo_YasuoR_cast3D')
$library = '.\VoiceLibrary'
$saved = .\lau.exe @voice --collect $library | ConvertFrom-Json
$saved | Select-Object status, version_dir, collection, batch, relations, error
~~~

Note `version_dir` (identifies this patch build and target plan) and `collection` (points to the completed single-target manifest folder; multi-target runs report per-target paths under `targets[].collection`). If `status` is `partial`, inspect any missing media or unresolved relations before relying on the snapshot.

You can immediately query and export WAVs from the archived target without a default storage setting or the game client:

~~~powershell
if (-not $saved.collection) { throw 'Target does not have a published collection manifest yet' }
.\lau.exe $saved.collection --offline --events
.\lau.exe $saved.collection --offline --export .\VoiceWav --format wav
~~~

For a large archive, use `--audit` to check target and entry counts before running `--collect`.

~~~powershell
$all = @($client, '--locale', 'en_US', '--all-champions', '--all-maps')
.\lau.exe @all --audit --summary
.\lau.exe @all --collect .\FullLibrary --summary --progress
~~~

`--all-champions --all-maps` covers all standard champions (all skins and chromas) present in both local metadata and WAD files, plus `Common` (`map:0`) and numbered local maps. For pick and ban lines and champion select sounds, add `--lobby` when archiving and comparing.

Run a separate command for Classic mode champions. This example saves all skins for `Jade_Wukong`.

~~~powershell
.\lau.exe $client --locale en_US --target 'Jade_Wukong:*' --collect .\ClassicLibrary --summary
~~~

`--target` cannot be combined with `--all-champions` or `--all-maps`. To archive specific skins only, pass `--target` repeatedly (e.g., `--target Kayle:66 --target Kayle:67 --target Yasuo:0`).

## Offline Selection

- When a library contains only one version directory (whether created by `--collect` or incremental `auto-*` saving), you can pass the library root directly; when multiple versions exist, pass the specific `version_dir`. Multi-target versions also require a champion internal name or `--map`.
- Within the archived scope, you can query with `--skin`, `--events`, `--event`, or `--media`. Offline `--search` accepts ability slots (`Q`/`W`/`E`/`R`/`P`) and aliases such as `passive`, `大招` and `ultimate`. It never opens the game folder to look up missing ability names.
- Do not pass `--locale`, `--category`, `--lobby`, `--ownership`, or `--all-skins` alongside `--offline`. If confirmed event relations are unavailable, browse directly with `--media`.

For example, when `.\FullLibrary` holds a single patch snapshot:

~~~powershell
.\lau.exe .\FullLibrary Yasuo --offline --skin 0 --search R
.\lau.exe .\FullLibrary --map 11 --offline --media
~~~

## Comparing Updates and Resuming Jobs

After League of Legends updates, run `--compare` with **the exact same target selection** against the previous `version_dir`:

~~~powershell
if (-not $saved.version_dir) { throw 'Specify the previously archived version directory' }
$diff = .\lau.exe @voice --compare $saved.version_dir --changes-only | ConvertFrom-Json
$diff | Select-Object status, content_counts, relation_counts, event_counts, error
$diff.changes
$diff.event_changes
~~~

| What You Want to Check | Fields to Inspect |
| --- | --- |
| Did the raw audio bytes change? | `content_counts` and `changes[].content` compare raw originals by media ID and container source |
| Did event or skin links for a track change? | `relation_counts`, `relations_changed`, and `skins_changed` (multi-skin scope; `null` when relation evidence is incomplete) |
| Did an event's actions or targets change? | `event_counts` and `event_changes` compare actions and targets by raw event name |
| Did the champion or map roster change? | `target_changes` in full-scope comparisons lists targets present on only one side (skipped for explicit `--target`) |

Status labels mean:
- `same` / `changed`: verified identical or modified content;
- `new` / `previous_only`: present only in the current client or only in the previous snapshot (renaming an internal container path can also produce a `new` + `previous_only` pair);
- `unverified`: insufficient evidence on either side.

Even when all audio bytes are `same`, event links can still change or remain `unverified`. If an event name was removed in the new patch, an exact `--event` query will fail — to track added and removed events across patches, archive full skins or champions with `--media` and `--collect` ahead of time.

`--compare` is strictly read-only. To archive the new patch into the same deduplicated library, run your original `--collect` command again (identical raw files are shared automatically). To resume an interrupted `--collect` job, re-run the same command; `lau` verifies existing originals and fills in remaining targets.

You can compare older archives by category or event directly. The new version reports previously missed references, so some events can remain unverified even when the audio matches. If another `--collect` on the same game build refuses to overwrite a record, or if you want to keep both sides of a hotfix, use `--snapshot` to save a separate record. The library reuses existing originals.

Use a unique name of 1–64 characters matching `[a-z0-9][a-z0-9_-]*`.

~~~powershell
.\lau.exe @voice --collect $library --snapshot patch2
.\lau.exe $library Yasuo --offline --snapshot patch2 --events
.\lau.exe @voice --compare $library --snapshot patch2
~~~

## Adding Clients in the Workbench

In the Workbench (`lau-web`), choose the game directory source and enter or paste a full local client path. If you select the `Game` subfolder, the Workbench validates the layout and resolves the client root automatically, displaying the detected region, patch version, and installed audio locales.

Pick an audio locale and confirm (`进入工作台` on first launch, `应用切换` afterwards). Confirmed clients remember their last selected locale across restarts while re-checking current patch versions and available language packs. Temporarily unmounted drives are hidden without deleting saved entries.

Windows and macOS support native folder pickers (`League of Legends.app` bundles can be selected directly on macOS) as well as manual text entry. Linux uses manual path entry (`输入其他目录…`) for client, storage, save-as, and re-run dialogs. Paths are resolved on the machine running `lau-web` (for example, `/mnt/d/Games/League of Legends` when running inside WSL).

## Storage Layout and Backups

**To upgrade a V4 portable build**, wait for jobs and library moves to finish, quit the old version and extract the new one into a writable folder. If you used the defaults, copy both `config/` and `output/` next to the new executable before the first launch. For a large library, you can leave it in place and use **Open existing media library** to select the folder containing `library.json`. Check offline playback before reorganizing the old folder.

By default, storage lives under `output/` next to the portable executable (or `output/` in the repository root when running from source). When running from `C:\` on Windows, you must explicitly choose a storage directory. Passing an explicit output folder to `--export <dir>` against a game client only redirects the exported files — `lau` still registers raw originals in the default media library. For pure CLI workflows without a default storage folder, run `--collect <library_root>` first and then `--offline --export`.

~~~text
output/
├── library/
│   ├── library.json          Library marker
│   ├── objects/              SHA-256 deduplicated raw WEM and lobby OGG originals
│   └── versions/             Incremental auto-* records, --collect versions, and named snapshots
└── exports/                  Default destination when --export omits a directory
~~~

When you pass `<library_root>` to `--collect`, `library.json` is created directly inside `<library_root>`. Back up a library only after active write jobs finish, and copy the entire library folder together: manifests without `objects/` contain no audio, and `objects/` without `versions/` loses patch versions and event mappings. V3 output directories cannot be imported directly into V4.

Single-track exports never overwrite existing files; batch exports verify and reuse matching outputs. Do not edit shared files under `objects/` or files exported with `--hardlink` in place.

In the Workbench, **Open existing media library** (`打开已有媒体库`) only switches the active path reference, whereas changing the storage root in Settings migrates the V4 library file-by-file (leaving previously exported files under `exports/` untouched). Configuration preferences and remembered clients live in `config/v4-output.json` (overridable via the `LAU_CONFIG_DIR` environment variable before launch, which must point outside any media library). See [paths.py](../../lol_audio_unpack/app/paths.py) for exact resolution rules.
