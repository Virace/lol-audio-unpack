# Development and packaging

[All guides](README.md) · [Audio workbench](workbench.md) · [CLI quick start](cli-package.md) · [简体中文](../development.md)

The [portable build](../../README.en.md#download-portable-builds) includes everything you need to run the workbench offline. Follow this guide to run from a checkout, change the workbench or create portable builds.

## Set up the Python environment

Clone LAU and run the commands below from its root with standard CPython 3.15 and [uv](https://docs.astral.sh/uv/getting-started/installation/). The [lock file](../../uv.lock) selects the PyPI releases of [league-tools 3.0.1](https://pypi.org/project/league-tools/3.0.1/), [lol-audio-event-semantics 0.1.0](https://pypi.org/project/lol-audio-event-semantics/0.1.0/) and [pyvgmstream 0.3.0](https://pypi.org/project/pyvgmstream/0.3.0/). All three have prebuilt wheels for Windows x64, Linux x86_64 and macOS arm64.

The `workbench` dependency group adds `riotmanifest` 3.0.0 and `urllib3` to development and packaging environments. The Python API package omits both.

If your old lock file lacks the macOS arm64 wheel, use the current repository’s `uv.lock` and run `uv sync --locked` again.

Stop running LAU processes before switching from a previous environment so the native modules can be replaced.

~~~powershell
uv sync --locked
uv run --locked lau --help
~~~

The [development commands](../../tools/commands/pyproject.toml) include `lau`, `lau-web` and `lau-dev`. `lau` runs `python -m lol_audio_unpack`. Both `lau-web` and `python -m lol_audio_unpack.web` forward to `lau web`. `lau-dev` is for source checkouts.

Run `uv run --locked lau` for installed versions and help, and `uv run --locked lau config get --show-origin --json` to inspect effective settings. Neither command requires the network or a game client. The CLI and workbench share `config/settings.json`. Set `LAU_CONFIG_DIR` before launch to isolate the configuration folder.

## Develop with automatic reload

Choose one command below. Open the local URL printed in the terminal. Press Ctrl+C to stop. With `--port 0`, the server chooses a free port and keeps it across restarts.

~~~powershell
# Use the installed pages
uv run --locked lau-dev

# Run the API and preview stream only
uv run --locked lau-dev --headless --port 0

# Use your own workbench checkout at the given path
uv run --locked lau-dev --workbench "D:\Projects\lol-audio-unpack-workbench" --port 0
~~~

Before using `--workbench`, run `aube install --frozen-lockfile` once in a trusted checkout of the paired workbench with Node.js 24 and the specified aube version, 2.13.0. LAU runs that project's Vite configuration and validates the resulting pages in memory. Changes trigger a rebuild. Failed builds leave the last working page available. This mode works without installed pages and leaves the checkout's `dist/`, `release/` and the LAU installation untouched.

Python and JSON resource changes restart the server once tasks, library moves and saves finish. The browser reloads the entire page, so temporary selections and playback progress may be lost. The development profile defaults to `config/dev/` and initially uses `output/dev/` for storage. An explicit `LAU_CONFIG_DIR` takes precedence, including its storage settings.

To test a local library, pass its project or wheel path with `--with`, for example `uv run --locked --with "D:\Projects\league-tools" lau-dev`. Source builds require the library's toolchain. Omit the option to use the locked release again.

## Install the workbench

**Running and packaging LAU with prebuilt pages requires no Node.js.** Install the pages once for `lau web` and the default `lau-dev` command. The CLI, Python API, [API-only mode](#run-the-local-api-only) and `lau-dev --workbench` can skip this step.

For the graphical workbench, get the matching `-manifest.json` and `-static.zip` from a trusted [workbench release](https://github.com/Virace/lol-audio-unpack-workbench/releases). Keep both files together with their original names. For a local build, get the same pair of files from the [workbench handoff](https://github.com/Virace/lol-audio-unpack-workbench/blob/main/RELEASING.md#handoff-in-english). The manifest checksums verify the contents.

Let active jobs and library moves finish, then stop the service. Substitute the actual manifest path in the following commands.

~~~powershell
$web = 'D:\Builds\release\lol-audio-unpack-workbench-1.2.0-manifest.json'
uv run --locked python -B tools/workbench.py install $web
uv run --locked python -B tools/workbench.py verify
uv run --locked lau web
~~~

The [installer](../../tools/workbench.py) checks the API version, resource format, paths, file sizes and digests in a staging directory before switching `lol_audio_unpack/web/dist`. Restart the service, refresh the page and check **Server** and **Web** in the top bar. The installer keeps licenses, manifests and backups outside the served directory in `.cache/workbench/`.

To restore the previous verified pages, stop the service, run `uv run --locked python -B tools/workbench.py rollback` and restart.

## Run the local API only

Run `uv run --locked lau web --headless --port 0` to serve the API and preview stream on `127.0.0.1`. The browser stays closed and the home page returns 404. In another PowerShell terminal, replace the example port with the one printed at startup. Omit the trailing slash from `$origin`.

~~~powershell
$origin = 'http://127.0.0.1:17632'
$headers = @{ Origin = $origin; 'X-Workbench' = '1'; 'X-LAU-Language' = 'en' }
$hello = Invoke-RestMethod "$origin/api/describe" -Method Post -Headers $headers -ContentType 'application/json' -Body '{}'
$hello | ConvertTo-Json -Depth 6
~~~

This read-only call shows the actual API version and capabilities. The local service checks Host and Origin and does not accept requests from an external website. See [protocol.py](../../lol_audio_unpack/web/protocol.py) for the API and resource format versions.

The [workbench repository](https://github.com/Virace/lol-audio-unpack-workbench) maintains the interface and API contract. The local service provides API 1.3 and resource format 1, meeting the [minimum requirements for workbench v1.2.0](https://github.com/Virace/lol-audio-unpack-workbench/tree/v1.2.0/contract/v1). Check the capabilities returned by `describe`. With `gameNames`, users can choose separate languages for game names on screen and in exports. With `skinArt`, users can view artwork when choosing skins.

When `capabilities.features` includes `preselection`, a compatible page reads the optional `preselection` in the response to `POST /api/init`. Each window sends the accepted ID as `accepted_preselection` on later initialization requests to preserve subsequent choices on reload. For manifests, send `preselection_id` to `POST /api/inspect-manifest`. Check `onboarding` to confirm storage on first use.

`capabilities.riotCdn.manifests` retains the API 1.1 list of GAME manifests. The optional `pairs` list supplies ordered GAME and LCU pairs. See `contract/v1/riot-cdn.md` in the target workbench. Send a same-origin `POST /api/inspect-manifest` using JSON for two IDs or multipart form data when either input is a file. Send the returned `source_ref` and selected `locale` to `POST /api/open-manifest`. Include the returned `source_stamp` alongside both fields in later queries. Check again after a service restart. [Input limits and caching](../../PROJECT_DESIGN.md#riot-cdn-清单) (Chinese)

If `describe` lists `classicChampions` in `capabilities.features`, the page can send a same-origin `POST /api/classic-champions` when selecting a champion or before confirming a batch. Include only the current `source_ref`, `source_stamp` and `locale` in `scope`. Alongside `scope`, send either `"champion": "Annie"` for one regular champion or `"all": true` for the full list. Skip this query on initial load. If the capability is absent, keep the list returned when opening the source.

Add only verified Classic champions from `entries`. The aliases in `missing` remain unverified and can be retried. With GAME alone, `metadata` is `false` and both arrays are empty. With paired metadata, `metadata` is `true` even when there is no Classic match. Cancel pending queries and discard late results when the source or audio language changes. Preserve the user's mode and skin selections and submit only the confirmed targets.

The local handshake returns empty `manifests` and `pairs` arrays. Web 1.3.0 enables online versions when `riotCdn.versions` is `true`. When the user opens the form to add a manifest, send an empty JSON object to `POST /api/manifest-versions` with the handshake headers. Each item in `pairs` includes `game`, `lcu` and `channel` (`live` or `pbe`). Both versions contain only the major and minor numbers. LAU caches the list in `cache/riot-cdn/manifest-versions.json` for one hour, then checks the ETag on the next request. If the update fails, LAU uses the last saved live candidates. With no candidates, it returns `{"pairs":[]}` and the form shows the ID and file inputs directly. The published Web 1.2.0 does not call this endpoint.

The runtime cache follows the program directory. The normal server stores the version list, official manifests, verified chunks and a WEM range index in `cache/riot-cdn/`. `lau-dev` uses `cache/dev/riot-cdn/`. When the picker first opens, the server migrates a valid list from the current configuration folder if the new copy is missing. Changing `LAU_CONFIG_DIR` alone keeps the same cache.

For a cold run, isolate the program directory, settings and library. Count version list, manifest and bundle requests separately. To exclude installed game files, start a new process with no current or previous game folders in settings and open only the CDN source. To measure reuse, use only manifest IDs and the default URL. Record the game folders opened, selection and target manifests. Compare saved positions, events and original file digests alongside request counts before and after a restart.

LAU serves the current resource revision through `POST /api/resources` and supports HTTP Range requests for `GET /preview/{key}`. Exports read the full original independently of playback. After a disconnect, check job status and history before submitting again.

### Search terms and error messages

LAU supplies [champion names and aliases](../../lol_audio_unpack/web/hero_keywords.json), [search terms](../../lol_audio_unpack/web/search_terms.json), [ability terms](../../lol_audio_unpack/lookup/skill_terms.json), [labels](../../lol_audio_unpack/lookup/labels.json) and [messages](../../lol_audio_unpack/i18n). Keep both languages' placeholders in sync. Restart the service and reload the page after editing these files. No frontend rebuild is needed.

To export this resource set for a separate integration, run `uv run --locked python -B -m lol_audio_unpack.web.resources --output workbench-resources.json`. Choose a new file name. The exported data contains no client files or user settings.

## Run checks

With Ruff on your PATH, run `uv run --locked python -B tools/quality.py --python-only` for Python changes. For integration or release checks, install the matching pages and run `uv run --locked python -B tools/quality.py`. Then exercise the affected workflows with real data. The [documentation website](../doc-site.md) has a separate Node.js project in `docs/`.

## Build portable archives

The [cx_Freeze packager](../../tools/package_app.py) verifies a specified manifest or pinned record and its adjacent archive. It does not copy the installed development pages. With dependencies and inputs cached, packaging works offline. Use the `$web` path from the install example.

~~~powershell
$wheels = @('--no-build-package', 'league-tools', '--no-build-package', 'pyvgmstream', '--no-build-package', 'riotmanifest')
if (-not $IsMacOS) { $wheels += @('--no-build-package', 'lol-audio-event-semantics') }
uv sync --locked --group package @wheels
uv run --no-sync python -B tools/package_app.py --workbench $web
~~~

The build writes one archive to `dist/` for the current platform. It includes a single `lau` executable, shared `lib/`, pages and licenses. Use `--output` to choose a fresh directory and `--work-dir` to set the staging directory.

Windows includes `lau-web.bat`. Linux and macOS include an executable `lau-web` script. Both call the adjacent program with `web`, preserving the caller’s working directory, arguments and exit code. In scripts, use `lau.exe web` or `./lau web`. New builds record `launcher_layout: "unified"` in `BUILD.json`.

Use `--release-tag v4.0.0-pre.2` to set the Server version. Its normalized Python version is `4.0.0rc2`.

Before freezing, the packager checks each native extension’s actual import path and file hash against its installation record. It then runs the bundled `lau --help` from another directory to check the build record, extension loading and launcher forwarding without game files. It also checks the `riotmanifest` extension and `urllib3` and records these dependencies, the update verification libraries and the build environment in `BUILD.json`. The classifier’s `LICENSE`, `NOTICE` and `THIRD_PARTY_NOTICES` are in `licenses/lol-audio-event-semantics/`.

### Apple Silicon builds and retries

The [macOS ARM64 workflow](../../.github/workflows/macos-arm.yml) starts on GitHub. For manual runs, set `arm_queue_minutes` to 1–60 minutes (default 5). Only the first confirmed cancellation of a job that never acquired a runner can trigger one Codemagic M2 build. Both machines run the same [build script](../../.github/scripts/arm_build.sh). GitHub checks the source commit, SHA-256 digests and filenames before collecting the archives. Binary checks verify ARM64 architecture. Script checks verify the contents and executable permissions. A build, test or verification failure stops the release.

Put the workflow on the default branch and set a 120-minute wait timer on the GitHub environment `macos-arm-retry`. For M2, connect the repository and its [codemagic.yaml](../../codemagic.yaml) to a personal Codemagic account. Set the Actions variable `CODEMAGIC_APP_ID` and secret `CODEMAGIC_API_TOKEN`. If the token is absent, free minutes run out or M2 waits 30 minutes without starting, GitHub retries up to three times at least two hours apart. The script rejects early retries. Release permissions stay on GitHub.

The Mac build restores the original workbench record and checks its public asset against the pinned hash. A Web-only update also checks the previous archive against its recorded digest. Codemagic needs that archive to be public and available. It cannot read a draft.

### Sign and verify update manifests offline

Each platform has one download. The status field `package: "full"` indicates both capabilities. Filenames omit the package suffix. The original Web 1.4.0 validator rejects the new names. Check the paired page, contract digest and download link before release.

Portable builds advertise `lauUpdate` in `capabilities.features`. The five same-origin JSON POST operations are `lau-update-status`, `check-lau-update`, `lau-update-notes`, `lau-update-settings` and `lau-update-reminder`. Source and development servers omit this feature. The CLI and workbench share update preferences in `settings.json`. Reminders, verified results and rollback baselines remain in `v4-updates.sqlite3`. Automatic attempts are spaced 24 hours apart. Manual requests with matching settings can share an active check. `lau update` waits for the result. Preset and custom HTTPS proxies see the requests. Check again after switching sources.

The source pins the release public key. Portable builds select a `stable` or `preview` manifest using `--channel`, then the saved `update.channel`, then the installed channel. Each channel keeps its own verified records. A missing or invalid manifest or a rollback within one channel provides no link. When a preview user runs `lau update --channel stable` explicitly, the terminal can offer a verified older stable release with a compatibility and backup warning. The CNB route remains disabled pending verification of the public index, archives and mainland China connectivity.

The [signing tool](../../tools/sign_update.py) uses a [separate uv script lock](../../tools/sign_update.py.lock). It does not publish files or change normal builds or client behavior. Run the [synthetic example](../../tools/examples/update-example.json) from the repository root. The sample includes only a test public key. Its files are fictional.

```sh
uv run --locked --script tools/sign_update.py verify tools/examples/update-example.json --channel stable --public-key tools/examples/update-example.pem --first
```

This checks the signature, repository, channel, publication time and all three package descriptions. Add `--packages DIRECTORY` to check each local file's size and SHA-256. After uv has cached Python and the dependencies, add `--offline` after `--locked`. The tool reads only local inputs. Errors exit nonzero. A missing or invalid manifest cannot establish that an installation is current.

**Generate the release keys once.** Run this in a trusted local terminal. Use a password manager to generate a long, unique random passphrase. Enter it twice when prompted. The terminal hides your input.

```sh
uv run --locked --script tools/sign_update.py keygen
```

The tool creates `$HOME/.lau-signing`, writes an Ed25519 key pair, reads both files back and prints the public key fingerprint (`key_id`). It stops if the directory already exists. For rotation, use `--directory` to select a new directory outside the repository.

- `lau-update-private.pem` contains the encrypted PKCS#8 private key. Back it up securely and store the passphrase separately. Keep both out of Git, build artifacts, logs and mirrors.
- Share only `lau-update-public.pem` and its fingerprint. Independently check the fingerprint before pinning the raw public key bytes in [PUBLIC_KEYS](../../lol_audio_unpack/updates/check.py) for the build. Generating keys does not enable updates.

**Configure the GitHub signing environment.** Run the [setup script](../../tools/setup_update_secrets.py) from the repository root under the account that generated the keys. `--check` inspects the GitHub account, repository and environment without reading local keys. Omit it and enter your passphrase once to configure signing.

```sh
uv run --locked python -B tools/setup_update_secrets.py --check
uv run --locked python -B tools/setup_update_secrets.py
```

The script verifies the key pair, writes the public key to `tools/lau-update-public.pem` and creates or checks the `release` environment in `Virace/lol-audio-unpack`. Only the `v4-pre` branch can use this environment. It uses `gh secret set --env release` to store the encrypted PEM as `LAU_UPDATE_PRIVATE_KEY` and the passphrase as `LAU_UPDATE_PASSPHRASE`. Jobs with access to this environment can use both secrets. Protect the release branch and workflows. A tag-triggered job must delegate signing to the trusted branch. Setup alone does not publish a release or enable automatic signing.

GitHub only returns secret metadata. If setup stops halfway, inspect the result with `--check`. Use `--replace` to rewrite both secrets with the same key pair. The script stops if the project already contains a different public key.

**Prepare the inputs.** Use the source and dependency lock for the release tag. Verify the public release and the commit behind the tag. Save the full GitHub REST response from `repos/Virace/lol-audio-unpack/releases/tags/{tag}` as `release.json`. Put all three original archives and the matching `lol-audio-unpack-<Server>-workbench.json` in `packages/` under their published names. The signer checks the release digests, the three BUILD.json records, the workbench lock and local build inputs. Early releases without these records cannot be signed. Web-only trials cannot be signed for release.

The following POSIX shell example assumes a first stable release. Set `TAG` to the verified tag, `SUMMARY` to a summary of up to 500 characters, and `PUBLIC_KEY` to the trusted Ed25519 public PEM path. With `--private-key`, enter the passphrase in the terminal to unlock the encrypted file. Existing controlled key providers can omit this option and pipe the unencrypted PKCS#8 PEM into standard input. The signer refuses to overwrite a file.

```sh
uv run --locked --script tools/sign_update.py sign --private-key "$HOME/.lau-signing/lau-update-private.pem" --channel stable --first --revision 1 --release release.json --commit "$(git rev-parse "$TAG^{commit}")" --packages packages --summary "$SUMMARY" --public-key "$PUBLIC_KEY" --output lau-update.json
uv run --locked --script tools/sign_update.py verify lau-update.json --channel stable --first --public-key "$PUBLIC_KEY" --packages packages
```

**Baseline and rotation.** Use `--first` only without prior state. Then replace it in both commands with `--previous PREVIOUS_MANIFEST` and increment the revision for changes. Keep separate stable and preview baselines across all mirrors. Equal revisions require identical payloads. Downgrades and replacement builds for the same version fail. For rotation, distribute both trusted public keys first, pass `--public-key` twice during transition and retire the old key after migrating the baseline. Recover from compromise through an independently trusted key and baseline update. Never trust the sample key for releases.

The [verifier](../../lol_audio_unpack/updates/manifest.py) serializes payload as compact, sorted-key UTF-8 JSON without escaping non-ASCII characters. Ed25519 signs the ASCII prefix `lol-audio-unpack/update/v1`, a zero byte and these JSON bytes. The signature uses standard Base64. The key ID is the lowercase SHA-256 hex digest of the raw public key. The full document is limited to 256 KiB. Render notes as plain text. Derive URLs from the fixed repository, tag and filename. Proxies change only the transport path. A mirror must verify all three downloaded archives against the same signed manifest before advertising the release.

### Automatic releases and credential checks

Manually running [release-publish](../../.github/workflows/release-publish.yml) on the default branch `v4-pre` checks the signing pair against the pinned public key, tests CNB read access and downloads the public pre.1 archives anonymously. This check does not publish or prove write access. Before enabling releases, restrict writes to the release branch and version tags. Check the documentation deployment target and the dedicated `lau-updates` branch on both hosts. The first index push creates that branch.

**Pushing a V4 tag matching the project version publishes a release and triggers documentation deployment.** Use branch builds or run [release-build](../../.github/workflows/release-build.yml) manually for trials. A tag build pins the Web bundle, checks all platforms and the page, then uploads the draft and its build lock. The default branch workflow verifies the tag commit and its ancestry, all three archives and the original lock before publishing the Release. It signs the public snapshot and verifies the signature independently. Branch builds, Web-only refreshes and credential checks skip automatic publishing.

The index branch advances by fast-forward only. Clients fetch `stable.json` or `preview.json` via raw.githubusercontent.com or CNB's `/-/git/raw/`. Release archives and tags stay intact. After anonymous GitHub verification, documentation deployment and CNB mirroring start independently. CNB serves the same signed bytes after all three public downloads pass verification. Resolve any errors and rerun failed jobs on the original run. The GitHub release stays available.

Neither channel needs renewal. Retries reuse the original signed manifest when its contents are unchanged. Changes increment the channel revision. Clients cache a successful check for 24 hours and withhold download links after a failed check. A valid signature cannot establish whether a mirror has caught up.

### Mirror public portable builds to CNB

Run [CNB mirror](../../.github/workflows/cnb-mirror.yml) manually on `v4-pre`. Enter a published GitHub tag and leave `apply` off for a preview. The script needs Git, GitHub CLI with read access to the source, and a dedicated `LAU_CNB_MIRROR_TOKEN` for the [target repository](https://cnb.cool/Virace-OpenSource/lol-audio-unpack). Use an Actions secret of that name or inject it into the local process from a credential manager. Follow the [CNB token guide](https://docs.cnb.cool/zh/guide/access-token.html) to limit the repository and lifetime. Writes require read/write access to `repo-code` and `repo-release`. Even previewing the release details requires authentication. The tool ignores personal `CNB_TOKEN` credentials.

```sh
uv run --no-project --python 3.15 python -B tools/cnb_mirror.py "$TAG"
```

Preview fetches the tag into an isolated repository under `.temp/cnb-mirror/`, lists missing files and verifies existing downloads anonymously. Check the tag, commit and differences before enabling `apply` or appending `--apply` to the command. A regular run mirrors the tag, notes and three original archives. Build records stay on GitHub. The six pre.1 archives are read-only. Web-only trials stay out of the mirror.

CNB draft attachments may already be public. The tool rejects GitHub drafts and branch builds, checks source, size and SHA-256, then verifies anonymous downloads before publishing the draft. Only GitHub’s current latest stable release can become latest. After a timeout, preview again and rerun with the same inputs. Conflicting tags, drafts or files require manual review. This workflow runs independently of GitHub publishing. Signing, publishing an update index and enabling the client route are separate steps.

### Pin one input for all platforms

The [release workflow](../../.github/workflows/release-build.yml) selects the Web package once for Windows x64, Linux x86_64 and macOS arm64. All three platforms use the same `uv.lock`. A normal release has three portable archives.

The archive’s `BUILD.json` records the version, distribution filename and locked hash for each native dependency. All three platforms currently use wheels. If a future lock lacks a macOS arm64 wheel for the event classifier, the build can use its locked source distribution and record the `sdist` instead. Release collection and Web-only updates verify these records against the target platform. To pin a local input for repeat builds, run these commands in LAU.

~~~powershell
$lock = '.temp/workbench/workbench-lock.json'
uv run --locked python -B tools/workbench.py pin --manifest $web --output $lock
uv run --locked python -B tools/workbench.py verify $lock
~~~

Replace `--manifest $web` with `--latest` for the latest stable build that meets the API and resource format requirements or `--version 1.2.0` for a specific version. Stable Server builds use stable Web releases. Preview Servers can opt into preview Web builds with `--allow-prerelease` locally, `allow_prerelease` for manual workflows or the repository variable `LAU_ALLOW_PRERELEASE_WEB=true` for tag builds.

Keep the record and adjacent files together. Pass `$lock` to `--workbench` at the same Server commit when rerunning a build or adding a platform. To retrieve a missing public archive from its original release, use `uv run --locked python -B tools/workbench.py pin --locked $lock --output $lock`. For a preview Web build, include `--allow-prerelease` again. Keep local-only archives yourself. Use a fresh record path to select a newer version.

### Test a different workbench

Publishing the workbench alone leaves LAU releases and installed pages unchanged. To test a new page bundle, use the original Server checkout, the original archive for the same platform and the new workbench manifest. The packager verifies the old archive's `BUILD.json` and contents, then reuses the frozen program and its dependencies.

~~~powershell
$previous = 'D:\Builds\previous\lol-audio-unpack-4.0.0-pre.2-win-amd64.zip'
$next = 'D:\Builds\release\lol-audio-unpack-workbench-1.0.1-manifest.json'
uv run --no-project --offline --python 3.15 python -B tools/package_app.py --output dist/web-trial --workbench $next --web-only $previous
~~~

The trial archive keeps the original filename and launcher layout in a separate directory. Older two-executable builds use the `dual` layout. The verifier also expects `dual` when an older record omits `launcher_layout`. Its `BUILD.json` records the original digest and both Web versions. The unchanged Server version does not trigger an update.

For a manual `release-build` run, select the original Server tag and set `web_version` to a published Web version without the `v` prefix. The release must include all three archives and one `-workbench.json` record. Trial builds stay in Actions artifacts and cannot be appended to the release.

## Distribute the Python API

From LAU, run `uv build` or `uv build --wheel`. The wheel and source distribution include only the Python API and its shared data. They omit the CLI, web service, workbench-specific messages and pages. In a clean Python 3.15 environment, install the LAU wheel and the three native dependencies listed above. For an offline installation, prepare wheels for your platform in advance. See the [Python API reference](api/python_api.md) for calls and examples.
