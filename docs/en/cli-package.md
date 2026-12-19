# CLI Quick Start: Find and Export Your First Voice Line

[Documentation Index](README.md) · [CLI Reference](api/cli_api.md) · [Media Library & Versions](audio-and-output.md) · [简体中文](../cli-package.md)

## Choose How to Run `lau`

- **Standalone portable build (recommended)**: Download the `-cli` or `-full` archive for your OS from Releases and extract it. Run `.\lau.exe` on Windows or `./lau` on Linux / macOS from the extracted directory.
- **From a source checkout**: After setting up Python 3.15 and sibling dependencies (see [Development & Packaging *(Chinese)*](../development.md)), replace `.\lau.exe` below with `uv run --locked lau`. Running only the CLI does not require Node.js or a frontend build. *(Note: the third-party `lol-audio-unpack` wheel only ships the [Python API](api/python_api.md), without the CLI or Workbench.)*

The PowerShell walkthrough below queries a local League of Legends client, locates Yasuo's ultimate voice-over event, previews a candidate track, and exports it as a WAV file.

## Step 1: Find the Event

Set `$client` to your League of Legends root directory (you can also pass its `Game` subfolder or `League of Legends.app` on macOS), and replace `en_US` with any audio locale installed in your client (e.g., `en_US`, `ko_KR`, `ja_JP`, `zh_CN`). These queries only inspect local metadata and event declarations without writing files:

~~~powershell
$client = 'C:\Riot Games\League of Legends'
$hero = @($client, 'Yasuo', '--locale', 'en_US')

# Search the local champion roster for internal aliases and IDs
.\lau.exe $client --locale en_US --champions Yasuo

# List skins and chromas for Yasuo (queries default to skin 0)
.\lau.exe @hero --skins

# Find events matching an ability slot (Q/W/E/R/P, passive) or localized ability name
$hits = .\lau.exe @hero --search R | ConvertFrom-Json
$hits.search
$hits.events | Format-Table name, category
~~~

On patch `16.24`, `search.slot` resolves to `R` (matching `"Last Breath"` on an `en_US` client or `"狂风绝息斩"` on `zh_CN`). The 6 matched events include 1 voice-over cast event, 4 SFX play events, and 1 SFX stop action. Pick the event starting with `Play_vo_` for voice lines; on other patches or skins, use the exact event name returned by your client.

If local champion metadata WADs are missing and you already know the internal champion name, you can filter raw event names by substring instead: `.\lau.exe $client Yasuo --locale en_US --events YasuoR` (`metadata_locale` and `locale` in the JSON response report the text metadata locale and audio locale separately).

## Step 2: Pick a Candidate Track

A single Wwise event can trigger one of several voice recordings. Pass `--event` to inspect all candidate media IDs and their container locations:

~~~powershell
$voice = $hero + @('--event', 'Play_vo_Yasuo_YasuoR_cast3D')
$result = .\lau.exe @voice | ConvertFrom-Json
$result.status
$result.candidates | Format-List id, locations
~~~

Pick an ID from the results above (example IDs may vary by patch and audio language). Check that it has only one source, then use `--pcm` to inspect the audio format without playing or saving the track.

~~~powershell
$id = 133696230
$picked = @($result.candidates | Where-Object id -eq $id)
if ($result.status -ne 'ok' -or $picked.Count -ne 1 -or $picked[0].locations.Count -ne 1) {
    throw 'Verify status, candidate ID, and source location before selecting a single track'
}
$one = $voice + @('--select', $id)
$probe = .\lau.exe @one --pcm | ConvertFrom-Json
$probe.pcm
~~~

For this `en_US` example, `$probe.pcm` reports mono audio at `44,100 Hz` in `PCM16`, with `4,096` frames in the first block. If an ID has multiple locations, use [`--source`](api/cli_api.md#multi-source-media) to choose one.

## Step 3: Preview or Export

Run whichever action you need. **Playing or exporting from a game client automatically archives the selected raw original in your local media library** (`output/` next to the portable executable, or `output/` in the repository root when running from source; if the executable sits on `C:\` on Windows and no storage path is configured yet, follow [Saving the Current Patch](audio-and-output.md#saving-the-current-patch) to archive into an explicit directory first):

~~~powershell
# Play synchronously through the default system audio device
.\lau.exe @one --play

# Save the raw Wwise WEM file (use an .ogg path for lobby audio)
.\lau.exe @one --wem ".\$id.wem"

# Decode and save a standard WAV file
.\lau.exe @one --wav ".\$id.wav"
~~~

`--play` decodes the full WAV in memory before playing synchronously (uses the default Windows audio output, `aplay` on Linux, and `afplay` on macOS), so very long music tracks take more time and memory up front. For video/audio editing, export directly with `--wav`. Single-file writes require the parent folder to exist and refuse to overwrite existing files.

To export **all** candidate recordings for that event at once, omit `--select` and use `--export`:

~~~powershell
.\lau.exe @voice --export .\Yasuo-R --format wav
~~~

For multi-champion batch exports, full-client archiving, patch-to-patch diffing, and offline queries, continue with [CLI Arguments, Output & Exit Codes](api/cli_api.md) and [Media Library, Exported Files & Versions](audio-and-output.md).
