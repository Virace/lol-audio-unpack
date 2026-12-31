# Local Audio Workbench

[Documentation](README.md) · [简体中文](../workbench.md) · [Library and exports](audio-and-output.md) · [CLI quick start](cli-package.md)

## Open the workbench

Extract the portable archive into a writable folder. New builds from current source include a `lau-web.bat` shortcut on Windows and `./lau-web` on Linux and macOS. For the published pre.1, choose the `-full` archive and open `lau-web.exe` on Windows. The pages, search terms and decoders are included for offline use with a local client or library.

You can also launch the workbench from a terminal. Choose one of these examples for a new Windows build.

~~~powershell
.\lau.exe web
.\lau.exe web --game 'C:\Riot Games\League of Legends' --locale en_US --output .\Clips
.\lau.exe web --cdn 16.24 --locale en_US
~~~

From source, [install a matching workbench package](development.md#install-the-workbench) and run `uv run --locked lau web` in the repository root. Portable builds with update checking can use [`lau update`](api/cli_api.md#settings-and-updates) to find a manual download link. For pre.1, use Releases.

Open the URL printed in the terminal, normally `http://127.0.0.1:17632/`. Use `--port 0` to pick an available port. Keep the terminal open while you work. Press `Ctrl+C` there to stop the service. The workbench runs on this computer and can access local files. Keep the port local.

With a compatible workbench, each window starts with the requested source, language and export folder once. `web DIR` is equivalent to `web --game DIR`. For an online version or [manual manifests](api/cli_api.md#sources-and-languages), check the source and language in the page. On first use without an existing library, confirm storage before continuing. You can fix a bad selection or switch to another source. Reloading keeps your new choice.

- Open the game source picker to select a detected client or browse for a folder. You can also paste the full path to the game folder, its `Game` or `LeagueClient` subfolder, or `League of Legends.app` on macOS. For WSL, enter a Linux path visible to the service.
- Pick an installed audio pack and confirm the storage location. The client button at the top lets you switch clients or audio packs later. Each client remembers its last confirmed audio language.
- With an existing workbench library, choose **Open existing library** and select the folder containing `library.json` or its parent storage folder. The workbench opens the library in place. For a separate archive made with `lau collect`, use [CLI offline mode](audio-and-output.md#offline-selection).

**Used V3?** Choose a new folder and use **Batch → Save to library only** to rebuild from the game client. [Which files should I keep?](audio-and-output.md#v3-output)

### Use a Riot CDN manifest

You can download sounds on demand without installing League. GAME provides in-game sounds and audio languages. LCU adds champion and skin names, abilities, artwork and lobby audio. These steps apply to the current source build with Web 1.3.0.

1. On the welcome screen, choose **Riot CDN**. Inside the workbench, click the current game source at the top, then **Add CDN manifest**.
2. If a list is available, click **Select game version** to pick a pair or **Enter IDs or choose files** to switch to manual input. Otherwise the input fields appear directly. Supply a 16-digit hexadecimal ID or a `.manifest` file for each of GAME and LCU. You can mix IDs and files. Each file can be up to 64 MiB. The first two version numbers must match, such as `16.24`. The remaining numbers can differ.
3. Click **Check availability**, then pick one of the detected audio languages. Leave **Bundle URL** blank for the default. Manifests describe where to find data. LAU still needs a connection for missing version information or game data.
4. On first use, confirm the storage folder and click **Open workbench**. When switching sources, click **Add and switch**. To change just the audio language, open the current game source, select a language and click **Apply audio language**. Cancelling or a failed check leaves the previous source available.

**Online version list** is available with Web 1.3.0 and later. LAU downloads and saves the list locally when you first add a CDN manifest. The next time you add one after an hour, LAU checks for updates. A PBE preview appears first when available, followed by live patches from newest to oldest. If the update fails, you can still use the last saved live list. With Web 1.2.0, enter IDs or choose files directly.

**If you only have GAME**, enter it manually and leave LCU blank. You can browse by internal champion name and skin number, preview audio and look up raw events under Common. Lists may be incomplete. Lobby lines, skin artwork and item name searches are unavailable. If LCU fails the check, correct or remove it and check again.

The CDN picker lists up to 18 supported voice locales, depending on the packages in the GAME manifest. It omits `zh_TW`, `th_TH` and `vi_VN` as separate voice options. This limit applies only to CDN audio. Game data languages and local game folders are unaffected.

The CDN list initially shows regular champions with matching game and language packages. If both the workbench and the local service support Classic mode lookup, supply GAME and LCU together to check for a Classic version when you select a champion. Review the modes and skins before confirming a batch. Older workbenches show only regular champions from the CDN. Switch to a local game folder to browse Classic mode there.

**Can LAU use my installed game?** Choose a listed version or enter only manifest IDs and keep the default download URL. LAU checks your current library and download cache for matching data, then looks for missing chunks in game folders you’ve used. Even after a game update, LAU can use chunks that match the selected manifest. The patch and audio language you chose still apply. Choosing a manifest file or a custom URL skips the search for matching originals from other sources and installed game files.

LAU remembers the game folders you confirm in settings, including previous choices. If you specify a folder at launch or in the workbench without saving it, LAU can use it from the time you open it successfully until the service stops. Folders you only saw in the list, checked or failed to open are excluded. This feature adds no startup scan.

**Where do downloads go?** LAU keeps the version list, manifests downloaded by ID (up to 512 MiB), game chunks (4 GiB) and an index for finding library originals (64 MiB) in `cache/riot-cdn/` beside the program. Once saved originals cover a whole chunk, LAU can release it, giving priority to keeping directories and other shared data. The files may stay the same size as LAU reuses the space.

Changing your library or configuration folder leaves the cache in place. Check the manifests again after a restart. Keep any manifest files you selected yourself. Archive or export sounds for lasting offline access. To clear the cache, quit all workbench instances and delete `manifest-versions.json`, `manifests.sqlite3`, `chunks.sqlite3`, `index.sqlite3` and `readers.lock` from `cache/riot-cdn/`. Your favorites, library originals and exports stay in place.

Use the source menu to change audio languages. Manifests leave your default game folder unchanged. After a restart or expiry, choose a recent entry to fill in its IDs and check again. Re-enter any custom bundle URL. Originals saved by favorites, automatic saving or export remain available offline in the library. To repeat an export, keep the corresponding archive and originals.

### If your browser asks for folder access

In the local portable build, LAU reads files directly. Choose a folder or enter its path. These additional prompts apply to the basic integration example in the [workbench repository](https://github.com/Virace/lol-audio-unpack-workbench).

- **Read access**. Choose the game folder or drop one folder. If prompted, check the folder and allow read access. A drop may require another click to grant access. You can reselect after cancelling, declining or revoking access. Switching sources invalidates the previous request.
- **Write access**. The game folder stays read-only. To save to a folder, choose a separate writable destination. If you choose **Download**, check your browser for the result.
- **Connection**. The local workbench connects to the service you started. The basic example offers no connection to another local service. Choosing a game folder never starts one.

## Language and game audio

- **Interface language** starts with the first supported browser preference, falling back to English. The globe offers English and 简体中文. Confirm to save the choice locally. Your search, filters, playback position, selection and typed file name stay in place.
- **Game audio** comes from the folder or manifest selected in the source menu. For a local folder you can also pass `lau web --locale`. Changing the source stops playback and reloads the tracks. [Terminal messages](api/cli_api.md#message-language) use separate preferences.
- **Game names** follow the interface by default. Use the roster shortcut or **Settings → Workbench** to follow game audio for champions, skins, abilities, items and maps. The shortcut hides when both choices match. Only data from the same client or saved library entry is used. A notice explains any missing translations. Original names or IDs remain visible until the preferred data becomes available.
- **Default export names** in **Settings → Storage & export** can follow the interface or game audio independently. Override this for a single export or batch and review the [path example](audio-and-output.md#language-and-export-paths). Action labels follow the interface. Existing files stay in place, so another language may create a second copy.

## Find a sound

1. In **Find sounds**, select **Game**. Choose a champion, Classic entry, map or item on the left. Both Game and Library sort the English roster by official name, preserving the punctuation in `Kai'Sa` and the space in `Miss Fortune`. Search by name, title, internal alias or number, such as `Wukong`, `the Monkey King`, `MonkeyKing` or `62`. The Chinese interface also matches local names, titles, nicknames and pinyin. Switching languages keeps the query and updates the matches. The library saves available translations when it first stores a champion.
2. Open the skin selector next to the champion name. The artwork comes from your game client. You can still select a skin by name or number when an image is missing.
   - In **Find sounds** and **Batch**, click a preview or use the arrows on the large image to switch skins. Badges show which skins have unique voices or effects. Browsing keeps your selections.
   - Click **Browse audio** or **Only this skin** to use the current skin. To compare several skins, check the boxes at the top right of their images and click **Apply**. Expand matching skins to select Standard and Classic separately. Turn off **Base & unique audio only** and **Collapse shared skins** to see skins and chromas with shared audio.
   - Select individual stages of a skin by number. For example, Seraphine’s Rising Star and Superstar are skins 2 and 3. Archiving or exporting the whole champion includes all stages.
   - In **Settings → Workbench**, change **Preview image** from **Loading portrait** to **Square icon**. Turn off **Show skin preview strip** and save to use larger slides. Each slide still has a checkbox.
3. In the middle panel, try `ultimate voice`, `大招 语音`, `first encounter Yasuo`, `recall`, `BGM`, an original event name or `id:133696230`. Both languages work in either interface. Media IDs can change with a patch or audio pack. Use `R` for the champion's ability slot. Broader terms such as `大招` can also find an ultimate-ready line in the library.
4. Use **Events** for the original names that describe when sounds play. **Media** also lists recordings with no linked event. Use **Scope** to include events without audio. With the base skin selected, **Lobby** includes pick and ban voice lines and champion select effects.
5. Some effects and music tracks also have a short, preloaded copy of their opening. The workbench hides verified clips by default. Expand them to listen to or select the clips separately. To play or export the full recording, choose the matching WPK source under the same media ID.

Switching between your game source and **Library** clears the search and keeps separate selections for each source. To search across saved champions, use **Library → All saved**. Filter by game version and audio language, or open **Favorites**.

## Listen and save favorites

Click a row to play it. Use ↑ and ↓ to move between tracks and Space to pause or resume. Seek on the waveform even while a long track is loading. The player shows duration, sample rate, channels and source details. Select a playback speed or play order. Under **Settings → Player**, you can enable A/B looping or choose an audio device where supported. Looping leaves exports at full length.

Click the heart to save the original and mark it as a favorite. Removing a favorite keeps the original.

Newer pages that support saving complete WEM files keep them as you browse or listen. Seeing a duration alone does not guarantee that the original is available offline. Favorite or export a clip to make sure you can use it offline. If saving fails, you can still listen to audio already loaded. Browsing long lists can use substantial disk space and CDN traffic.

Older pages leave automatic saving off by default. Choose browsing, playback or both in **Settings → Storage & export**. An upgrade keeps your saved choice, including off.

## Export tracks

With nothing checked, the export button saves the current track. Otherwise it saves the checked list, even across champions or pages. Use **Selected** to review the list. In the library, distinguish the current page from all matching results. Selecting all filtered results keeps that exact list, including shared tracks. It adds no lobby sounds. Quick export uses your saved format on newer pages. Older pages offer **Quick export WAV**.

- A saved format takes priority. With no preference, the local workbench starts on WAV when connected to the new service. Older services may select originals. Files go under `exports/`, grouped by audio language, champion or map, skin and type. WAV export converts WEMs using 16-bit PCM by default. Choosing both formats keeps WEM and WAV files. In either mode, each lobby OGG stays in its original format. To convert an individual OGG, [save it as WAV from the CLI](api/cli_api.md#playback-and-export).
- For one track, enter a file name or leave it blank for automatic naming. **Save elsewhere** starts with a flat folder. Enable folders or a game version directory if needed. Review the path before confirming.
- An ordinary workbench export merges identical files of the same format in that job. Saving separately by event or source keeps separate copies. Existing files are checked before reuse. Automatic names can gain a suffix to avoid a collision. A conflicting custom name prompts you to choose another.
- Set your defaults in Settings. On newer pages, cancelling discards changes made for this export. A WAV-only export leaves your original-file link preference intact.
- **Hard links** let the export and library share data on the same volume if the file system supports them. Deleting the export leaves the library original intact. Editing it in place changes both. To edit a separate copy, turn off hard links and export again. The new service keeps existing links and automatically gives the copy a different name. For a custom name, choose another name or folder.

## Batch jobs and history

Use **Batch** with an open game folder or Riot CDN manifest to select whole champions, individual skins or maps. You can paste IDs or internal names, for example `157, Jade_Wukong, map:11`. Selecting a champion includes Classic where available. Filtering the list keeps previously checked targets.

If a CDN request times out, drops or hits a temporary rate limit, the local service retries that manifest or byte range up to twice. Each read has a 25-second limit including waits. Cancelling stops retries for that job. Downloads still needed by other windows continue.

If one file fails, the export continues with the others. A failure affecting the whole job, such as a full disk, stops further work and keeps completed files. When you select both formats, a failed WAV conversion leaves the saved original in place. LAU keeps your format choice. Check the current job for the failed files and their causes, then retry only those files. Incomplete event links can also lead to a partial result, so check the file details in the report.

Use **Save to library only** (**Archive** on older pages) to keep originals and event links without creating exported copies, hard links or WAVs. A second save can add zero files. To check event links, run [`lau audit`](api/cli_api.md). Older pages still support **Audit** and you can read previous reports.

On matching new versions of the page and service, **Unique audio only** filters in-game tracks. Including lobby audio adds all matching champion-wide sounds. For Classic Lux `#302` on the Chinese 16.24 client, you get 40 unique or 98 total tracks without lobby audio, and 43 or 101 with it. Older services can filter out shared lobby tracks too. Path examples describe the first target only. Other targets may have matches even when the first has none.

One main job runs at a time. You can keep listening or save one track to a separate folder. Cancelling keeps completed files. Reloading reconnects to the current job. Download its full JSON report before another job replaces it or the service stops.

**Task history** keeps the latest 20 jobs, including failures and cancellations. Repeat an export using the recorded selection when the originals are available. Choose a destination again for a previous Save As export. Repeats and retries keep the original scope and formats, including OGG-to-WAV conversion if requested by an older job. Running jobs, retries and repeats keep the original naming language, even after you switch the interface. To change the naming language, start a new export. Clearing history leaves the audio intact.

## Appearance, storage and troubleshooting

Under **Settings → Workbench**, choose **Hextech** or **Clean**. Clean supports light, dark and system colors. Drag the dividers to resize the panels. Double-click a divider to reset one side, or use **Reset layout** at the top. In narrow windows the player and export controls move below the list.

Back up both the configuration folder and the library. Portable builds default to `config/` and `output/` next to the executable. The workbench creates `output/` when you confirm the default location. If a custom location is missing, reconnect its drive or choose another folder. Set `LAU_CONFIG_DIR` before startup to choose another local configuration folder outside the library. Unlike pre.1, the development build only reads the selected configuration folder. The CLI and workbench share `settings.json`. Favorites and task history stay in `profile.sqlite3`. To keep them, let any storage move finish, quit the workbench, back up your configuration, point `LAU_CONFIG_DIR` to a working copy and open the matching library. The system drive, Desktop and Downloads are fine. Quit and move the entire app folder to take the default data with you. Bring custom folders separately. The read-only game client can stay where it is. Changing storage in **Settings → Storage & export** moves the workbench library and leaves previous exports in place. An interrupted move can resume.

The top bar shows **Server** for the local program and **Web** for its bundled pages. Include both versions and the request ID when reporting a problem.

If the page disconnects, check the terminal, reconnect and verify the last job before submitting again. Use the request ID to find the matching entry in the diagnostic log. Change the log level in **Settings → Workbench** if you need more detail. Technical identifiers in the log stay in English.
