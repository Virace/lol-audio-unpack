# Local Audio Workbench

[Documentation](README.md) · [简体中文](../workbench.md) · [Library and exports](audio-and-output.md) · [CLI quick start](cli-package.md)

## Open the workbench

Extract the **full** portable archive into a writable folder. Run `lau-web.exe` on Windows or `./lau-web` on Linux and macOS. For a source checkout, [build the frontend](../development.md#构建工作台前端) and run `uv run --locked lau-web` from the repository root.

Open the URL printed in the terminal, normally `http://127.0.0.1:17632/`. Use `--port 0` to pick an available port. Keep the terminal open while you work. Press `Ctrl+C` there to stop the service. The workbench runs on this computer and can access local files. Keep the port local.

- Choose **Set up client** to select a detected client or browse for a folder. You can also paste the full path to the game folder, its `Game` or `LeagueClient` subfolder, or `League of Legends.app` on macOS. For WSL, enter a Linux path visible to the service.
- Pick an installed audio pack and confirm the storage location. The client button at the top lets you switch clients or audio packs later. Each client remembers its last confirmed audio language.
- With an existing workbench library, choose **Open existing library** and select the folder containing `library.json` or its parent storage folder. The workbench opens the library in place. For a separate archive made with `lau --collect`, use [CLI offline mode](audio-and-output.md#offline-selection).

**Used V3?** Choose a new folder and use **Batch → Archive** to rebuild from the game client. **Open existing library** cannot import V3 output. [Which files should I keep?](audio-and-output.md#v3-output)

## Language and game audio

Use the globe at the top right, including on the first screen and in export dialogs. Choose **English**, **简体中文** or **Auto (browser)**. Auto uses the first supported language in the browser's preferences, falling back to English. A manual choice is saved in the local workbench profile. If saving fails, the current tab still changes language.

You can use the English interface with Chinese voices, or the Chinese interface with English voices. The installed game data supplies names such as champion names, skins and abilities. The game audio pack can differ from the text data available locally. For example, `lau-web --locale en_US` selects English game audio. [`LAU_CLI_LANG`](api/cli_api.md#message-language) controls the launcher's terminal messages.

Changing the interface language keeps your search, filters, playback position, selection and typed file name. It also changes automatic names for **new** exports. Check the [path examples](audio-and-output.md#language-and-export-paths) before exporting again. Existing files stay in place, so another language may produce a second copy.

## Find a sound

1. In **Find sounds**, select **Game**. Choose a champion, Classic entry, map or item on the left. You can search by local name, internal name or ID. The roster also recognizes supported aliases and pinyin.
2. Open the skin selector next to the champion name. Select several skins to compare them. By default, the list hides skins and chromas that share all their audio. Expand a skin's modes to check Standard and Classic separately.
3. In the middle panel, try `ultimate voice`, `大招 语音`, `first encounter Yasuo`, `recall`, `BGM`, an original event name or `id:133696230`. Both languages work in either interface. Media IDs can change with a patch or audio pack. Use `R` for the champion's ability slot. Broader terms such as `大招` can also find an ultimate-ready line in the library.
4. Use **Events** for the original names that describe when sounds play. **Media** also lists recordings with no linked event. Use **Scope** to include events without audio. With the base skin selected, **Lobby** includes pick and ban voice lines and champion select effects.

Switching between **Game** and **Library** clears the search and keeps separate selections for each source. To search across saved champions, use **Library → All saved**. Filter by game version and audio language, or open **Favorites**.

## Listen and save favorites

Click a row to play it. Use ↑ and ↓ to move between tracks and Space to pause or resume. Seek on the waveform even while a long track is loading. The player shows duration, sample rate, channels and source details. Select a playback speed or play order. Under **Settings → Player**, you can enable A/B looping or choose an audio device where supported. Looping leaves exports at full length.

Click the heart to save the original and mark it as a favorite. Removing a favorite keeps the original. By default, browsing and listening alone leave the library unchanged. You can enable automatic saving in **Settings → Storage & export**. Saving while browsing long lists may use substantial disk space.

## Export tracks

With nothing checked, the export button saves the current track. Otherwise it saves the checked list, even across champions or pages. Use **Selected** to review the list. In the library, distinguish the current page from all matching results.

- The default is 16-bit PCM WAV, grouped under `exports/` by audio language, champion or map, skin and type. Advanced options include the original WEM or lobby OGG, both formats, other sample formats and event folders.
- For one track, enter a file name or leave it blank for automatic naming. **Save elsewhere** starts with a flat folder. Enable folders or a game version directory if needed. Review the path before confirming.
- An ordinary workbench export merges identical files of the same format in that job. Saving separately by event or source keeps separate copies. Existing files are checked before reuse. Automatic names can gain a suffix to avoid a collision. A conflicting custom name prompts you to choose another.
- Hard links for original files are off by default and require a single volume. Editing a hard-linked export in place also edits the library original. Leave hard links off when editing audio.

## Batch jobs and history

Use **Batch** with a game client to select whole champions, individual skins or maps. You can paste IDs or internal names, for example `157, Jade_Wukong, map:11`. Selecting a champion includes Classic where available. Filtering the list keeps previously checked targets.

Choose **Archive** to keep originals in the library, **Export** for separate files or **Audit** for a read-only check. Choose an audio type, then decide whether to include lobby sounds or limit the job to **Unique audio only**. The export confirmation shows example paths for the first target. If that target has no matches, other targets can still run.

One main job runs at a time. You can keep listening or save one track to a separate folder. Cancelling keeps completed files. Reloading reconnects to the current job. Download its full JSON report before another job replaces it or the service stops.

**Task history** keeps the latest 20 jobs, including failures and cancellations. Repeat an export using the recorded selection when the originals are available. Choose a destination again for a previous Save As export. A retry of failed files keeps their scope. Running jobs, retries and repeats keep the original naming language, even after you switch the interface. Older jobs use Chinese automatic names. To change the naming language, start a new export. Clearing history leaves the audio intact.

## Appearance, storage and troubleshooting

Under **Settings → Workbench**, choose **Hextech** or **Clean**. Clean supports light, dark and system colors. Drag the dividers to resize the panels. Double-click a divider to reset one side, or use **Reset layout** at the top. In narrow windows the player and export controls move below the list.

Back up both the configuration folder and the library. Portable builds normally use `config/` and `output/` next to the executable. Set `LAU_CONFIG_DIR` before startup to choose another local configuration folder outside the library. Windows prompts for a storage folder if the application is on drive C. Changing storage in **Settings → Storage & export** moves the workbench library and leaves previous exports in place. An interrupted move can resume.

If the page disconnects, check the terminal, reconnect and verify the last job before submitting again. For a reported error, use its request ID to find the matching entry in the diagnostic log. Change the log level in **Settings → Workbench** if you need more detail. Technical identifiers in the log stay in English.
