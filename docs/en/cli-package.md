# CLI Quick Start: Find and Export Your First Voice Line

[Documentation Index](README.md) · [CLI Reference](api/cli_api.md) · [Media Library & Versions](audio-and-output.md) · [简体中文](../cli-package.md)

## Choose How to Run `lau`

This PowerShell example uses an English client to find a voice line for Yasuo’s ultimate. Run `.\lau.exe` alone to check your installed version and see help. The published pre.1 build uses [path-first commands](api/cli_api.md#upgrading-existing-scripts). The examples below work with the current source and new builds made from it.

- In an extracted portable build, use `.\lau.exe` on Windows or `./lau` on Linux or macOS.
- From source, [install the dependencies](development.md) and replace `.\lau.exe` with `uv run --locked lau`. The CLI works independently of the workbench. The Python wheel provides just the [Python API](api/python_api.md).

Terminal messages and generated names follow the system language. In PowerShell, set `$env:LAU_CLI_LANG = 'en'` to use English, `'zh'` for Simplified Chinese or `'auto'` to restore detection. The separate `--locale en_US` option selects the game audio pack.

## Step 1: Find the Event

Set `$client` to the game root, its `Game` subfolder or `League of Legends.app` on macOS. Use `list locales` to check the installed languages. These queries do not save audio.

~~~powershell
$client = 'C:\Riot Games\League of Legends'
$gameArgs = @('--game', $client, '--locale', 'en_US')
.\lau.exe list locales --game $client
.\lau.exe list champions Yasuo @gameArgs
.\lau.exe list skins Yasuo @gameArgs

# Limit the search to the base skin. Omit --skin to search all skins.
$hits = .\lau.exe search Yasuo R --skin 0 @gameArgs --json | ConvertFrom-Json
$hits.search
$hits.events | Format-Table name, category
~~~

Each line of `list skins` shows the `--skin` number you can use. Read `skins[].skin` in JSON. Yasuo’s base skin has full ID 157000, so the command uses `--skin 0`. Search accepts `R`, `ult`, `ultimate`, `大招` or an ability name from the current client.

On the English 16.22 client, the search returned `R` and `Last Breath`. The six matches include one cast voice line event, four sound effect events and one stop action. Pick the name starting with `Play_vo_`. Copy the exact name from your results if your patch or skin differs.

If champion metadata is missing and you know the internal name, match part of a raw event name with `.\lau.exe list events Yasuo --skin 0 --contains YasuoR @gameArgs`. Without a game installation, run `.\lau.exe list versions` first. Replace `'--game', $client` in `$gameArgs` with `'--cdn', '16.24'` or another available patch. See [Sources and Languages](api/cli_api.md#sources-and-languages).

## Step 2: Pick a Candidate Track

A single event can trigger one of several voice recordings. Pass `--event` to inspect all candidate media IDs and their container locations.

~~~powershell
$voice = $gameArgs + @('--champion', 'Yasuo', '--skin', '0', '--event', 'Play_vo_Yasuo_YasuoR_cast3D')
$result = .\lau.exe @voice --json | ConvertFrom-Json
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
$probe = .\lau.exe @one --pcm --json | ConvertFrom-Json
$probe.pcm
~~~

For this `en_US` example, `$probe.pcm` reports mono audio at `44,100 Hz` in `PCM16`, with `4,096` frames in the first block. If an ID has multiple locations, use [`--location`](api/cli_api.md#multi-source-media) to choose one.

## Step 3: Preview or Export

**Playing, saving or exporting from the client or CDN also stores originals in your library.** Portable builds use `output/` beside the executable by default. Choose a storage folder in the workbench to move the library. `--output` only changes where this export goes.

~~~powershell
# Play synchronously through the default system audio device
.\lau.exe @one --play

# Save the raw Wwise WEM file (use an .ogg path for lobby audio)
.\lau.exe @one --wem ".\$id.wem"

# Decode and save a standard WAV file
.\lau.exe @one --wav ".\$id.wav"
~~~

`--play` decodes the full WAV in memory before playing synchronously (uses the default Windows audio output, `aplay` on Linux, and `afplay` on macOS), so very long music tracks take more time and memory up front. For video/audio editing, export directly with `--wav`. Single-file writes require the parent folder to exist and refuse to overwrite existing files.

To export every recording for that event, omit `--select`. Choose either of these equivalent commands.

~~~powershell
.\lau.exe export Yasuo --skin 0 --event Play_vo_Yasuo_YasuoR_cast3D @gameArgs --output .\Yasuo-R --format wav
.\lau.exe @voice --export .\Yasuo-R --format wav
~~~

Directory exports keep originals by default. `--format wav` converts WEMs and keeps lobby OGGs intact. To convert a lobby OGG, select its location and use `--wav filename.wav`.

[Options, settings and updates](api/cli_api.md) · [Archives, offline exports and patch comparisons](audio-and-output.md)
