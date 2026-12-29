# Python API Reference

[Documentation Index](../README.md) · [Development setup](../development.md) · [CLI Reference](cli_api.md) · [Architecture *(Chinese)*](../../architecture.md) · [简体中文](../../api/python_api.md)

Distributable Python wheels (`lol-audio-unpack`) expose `Request` and `run` from [`lol_audio_unpack.app`](../../../lol_audio_unpack/app/__init__.py). The CLI and Python API share lookup and delivery logic. For the current V4 source, pin the LAU revision and use its [lock file](../../../uv.lock) for native dependency versions.

## End-to-End Example: Ability Search to First PCM Block

Run inside an environment with `lol-audio-unpack` and its companion libraries installed. Point `client` to your League of Legends root directory (or its `Game` subfolder). This example searches Yasuo's `R` events, resolves playable candidates for `Play_vo_Yasuo_YasuoR_cast3D`, and probes the first decoded PCM block without playing sound, exporting files, or writing to the media library:

~~~python
from dataclasses import replace
from pathlib import Path

from lol_audio_unpack.app import Request, run

client = Path(r"C:\Riot Games\League of Legends")
hero = Request(client=client, champion="Yasuo", locale="en_US", language="en")

hits = run(replace(hero, search="R"))
if hits["status"] != "ok":
    raise RuntimeError(hits.get("error", hits["status"]))
print(hits["search"])
for event in hits["events"]:
    print(event["name"], event["category"])

name = "Play_vo_Yasuo_YasuoR_cast3D"
if not any(event["name"] == name for event in hits["events"]):
    raise LookupError("Pick an event name present in hits['events'] for this patch")

voice = replace(hero, event=name)
result = run(voice)
if result["status"] != "ok":
    raise RuntimeError(result.get("error", result["status"]))
for candidate in result["candidates"]:
    print(candidate["id"], [loc["source"] for loc in candidate["locations"]])

if not result["candidates"]:
    raise LookupError("No playable candidates found for this event")
media_id = result["candidates"][0]["id"]
locations = [
    loc
    for row in result["candidates"] if row["id"] == media_id
    for loc in row["locations"]
]
if len(locations) != 1:
    raise LookupError("Verify media_id and specify a unique location['source']")

one = replace(voice, select_ids=[media_id], source=locations[0]["source"])
probe = run(replace(one, pcm=True))
if probe["status"] != "ok":
    raise RuntimeError(probe.get("error", probe["status"]))
print(probe["pcm"])
~~~

Media IDs may vary by patch or audio pack. Use the candidates returned for your client. Each `run(...)` call validates its source and closes the handles it opened. You can reuse `hero` and `voice` with `dataclasses.replace`.

## Common `Request` Fields

[`Request`](../../../lol_audio_unpack/app/request.py) is a keyword-only dataclass (`@dataclass(kw_only=True)`). Pass `pathlib.Path` objects for filesystem paths, `int` for numeric IDs, and sequences (`list` or `tuple`) for multi-value fields even when selecting a single ID:

| Goal | Fields & Examples |
| --- | --- |
| Specify source | `client=Path(...)` (required). When `offline=True`, point `client` to an archived library, version, or target directory. The archive determines the audio language. Omit `locale`, or set `locale=None` when adapting a live request. |
| Set languages | `language="en"` selects English messages. `naming_language="en"` selects English automatic names. Each accepts `"en"` and `"zh"`, independently defaults to `"zh"`, and ignores browser, host and `LAU_CLI_LANG` settings |
| Select single object | `champion="Yasuo", skin_ids=[0], locale="en_US"` or `map=11` |
| Query roster or skins | `champions=""` (list all), `champions="Yasuo"` (filter roster), or `champion="Yasuo", skins=True` |
| Query events or media | Choose one: `search="R"`, `events="YasuoR"`, `event="<exact_name>"`, or `media=True` (`events=""` lists all event names; `None` leaves the mode unset) |
| Narrow scope | `category="Yasuo_Base_VO"`, `ownership=True`, `all_skins=True`, `lobby=True` |
| Select single track | `select_ids=[media_id]`, plus `source=loc["source"]` when multiple container locations exist |
| Play or save one track | `pcm=True` (probe), `play=True`, `wem=Path(...)`, or `wav=Path(...)`; `sample_format="pcm16"` by default |
| Batch target selection | `all_champions=True` selects every champion returned by `champions=""` with all skins. Standard and verified Classic entries are separate targets. Add `all_maps=True` for all maps. For a specific selection, use `target=["Yasuo:0", "Jade_Wukong:*", "map:11"]` |
| Batch export files | `export=Path("clips"), format="both", group_type=True` (always pass the output `Path` explicitly in Python) |
| Audit, archive, or diff | `audit=True`, `collect=Path("Library")`, or `compare=Path(...)` (`collect` and `compare` also accept `jobs` and `snapshot`) |
| Control verbosity | `summary=True` for media listings and batch tasks; `changes_only=True` for `compare` (mutually exclusive) |

`Request` retains its original selection rules. A single champion defaults to the base skin. Set `all_skins=True` for all skins and `lobby=True` to include lobby audio. The [new whole-champion default](cli_api.md#scope-selection) applies to the CLI. Always construct requests using `skin_ids`, `select_ids`, and `target` — do not pass derived response fields (`skin`, `select`, or the echoed `result["request"]` dict) directly back into `Request(...)`.

For example, `run(replace(hero, search="大招"))` searches the same English audio pack and uses English messages. For descriptive English file names in organized folders, pass `organized=True, descriptive=True, naming_language="en"` on an export request. The local text pack is reported as `metadata_locale`, which can be `default`.

## Return Value and Error Handling

~~~text
run(request, on_progress=None, *, wav_buffer=None, on_pcm=None)
~~~

[`run`](../../../lol_audio_unpack/app/run.py) executes synchronously and returns a `dict`. Check `result["status"]` first. Because response dicts may contain `Path` instances, pass `default=str` when serializing with `json.dumps(result, ensure_ascii=False, default=str)`.

Validation errors raised by the application carry `exc.error_code` and `exc.error_params`. During execution the same fields appear alongside the readable `error` string in the result or individual failures. A missing audio choice returns `audio_locale_required` and `choice="locale"`. An unavailable requested pack returns `audio_locale_unavailable`. See [error parameters](cli_api.md#reading-results-and-exit-codes). For ability queries, check `search.status` too. `unknown` means the input was unrecognized. `no_match` means the ability was recognized but had no matching event.

| Condition | How Callers Should Handle It |
| --- | --- |
| Invalid or conflicting `Request` options | Catch `ValueError` (full cross-field validation runs inside `run`, not during `Request` instantiation) |
| Missing files, lookup errors, or decode failures | Returns `"failed"` or `"partial"` in `result["status"]`; inspect `error` alongside any already-delivered items |
| Ambiguous selection requiring disambiguation | Inspect `result.get("choice")` (`"champions"`, `"locale"`, `"category"`, `"source"`, or `"skin"`), which the CLI turns into actionable flag hints |
| Partial completion in multi-target batch runs | Iterate over `result["targets"]` and inspect per-target `target`, `status`, `error`, and `batch` without discarding succeeded targets |
| Roster changes when comparing all champions or maps | Check `previous_only` and `current_only` in `target_changes`. Current-only targets have status `skipped` and no `batch`. Content counts cover shared targets only |
| Interrupted execution | Check `"cancelled"` status and completed items; already-published files remain intact on disk |

## Auditing With Progress Callbacks

`on_progress` receives progress dictionaries synchronously on the executing thread — return quickly without blocking or raising exceptions. Multi-target jobs emit `start` and `done` per target, larger media jobs emit `media` updates, and every request concludes with `finished`. Always treat the final dictionary returned by `run(...)` as the source of truth:

~~~python
def report(event):
    print(event["phase"], event.get("target"), event.get("status"))


audit = run(
    Request(
        client=client,
        locale="en_US",
        target=["Yasuo:0", "Annie:0"],
        audit=True,
        summary=True,
    ),
    on_progress=report,
)
print(audit["status"], audit.get("totals"), audit.get("error"))
~~~

For a single-target audit with `category` and `summary=True`, `relations["missing_media"]` counts event declarations with missing references. Check `unverified` in `event_counts` when comparing. Incomplete evidence for an event gives `status="partial"` even if the originals match.

For a champion event, `category` comes from its original declaration. Read `wad` and `path` in each entry of `candidates[].locations[]` for the actual file location. A single VO event can reference both a voice clip in the selected language pack and effects in the main archive.

## Streaming or Buffering Audio Bytes in Memory

`pcm=True` only probes metadata. To consume decoded audio directly in Python (for custom players or pipelines), pass either `wav_buffer` or `on_pcm` to `run(...)` for a single selected track (cannot be combined with batch tasks, `play=True`, or file output paths). **When reading from a live game client, both interfaces incrementally archive the raw original in the local media library** (offline runs read existing originals without writing):

| Keyword Argument | Data & Lifecycle |
| --- | --- |
| `wav_buffer=buffer` | Pass an empty `io.BytesIO()` and read the WAV with `buffer.getvalue()` on success. A non-seekable binary stream also works if `write(data)` returns the number of bytes accepted. The caller handles flushing and closing |
| `on_pcm=callback` | Signature: `callback(stream, block, check)`. Consume the already-decoded initial `block` first, then pull subsequent chunks via `stream.read_frames(4096)`. Call `check()` to verify that underlying source files have not changed mid-stream. The decoder closes automatically when `callback` returns |

The writer retries short writes and checks the final block and frame count. Use the WAV only when `status == "ok"`. A failed request may have written part of the stream. See [`delivery.py`](../../../lol_audio_unpack/app/delivery.py) for details.
