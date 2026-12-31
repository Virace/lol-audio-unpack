"""按 16.24 的英雄归属和同名声明核对选择。只替换游戏资源，不模拟二进制解析。"""

import unittest
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from league_tools import EventResult, FormatError, PlaybackResult

from lol_audio_unpack.app import Request, run
from lol_audio_unpack.lookup.events import EventIndex
from lol_audio_unpack.lookup.game_files import GameFiles
from lol_audio_unpack.lookup.name_tables import data_path
from lol_audio_unpack.lookup.query import game_versions
from lol_audio_unpack.lookup.resources import Client, Clip
from tests.test_classic import manifest, open_archive, roster

CAST = "Play_vo_Annie_AnnieR_cast3D"


class UnifiedLookupTests(unittest.TestCase):
    def setUp(self):
        self.rows, self.details = roster()
        self.details["champions/1"] = dict(
            self.rows[0],
            skins=[{"id": 1000 + number, "name": str(number)} for number in range(3)],
        )
        original = manifest()
        self.root = GameFiles(
            "game",
            {},
            [f for f in original.tree.files.values() if f.name.endswith(".wad.client")],
            None,
            prefetch=None,
            assets=[
                SimpleNamespace(name=f"{language}-assets.wad", id=language, size=1)
                for language in ("zh_CN", "default")
            ],
        ).root
        self.games = []
        self.assets = []
        self.metadata = []
        self.broken = set()
        self.second_part = set()

        def mount(client, path):
            client.track(path)
            (self.games if path.name.endswith(".wad.client") else self.assets).append(
                path.name
            )
            if path.name in self.broken:
                raise FormatError("bad header")
            if path.name.endswith(".wad.client"):
                client.files[path] = SimpleNamespace(
                    requested_bytes=0,
                    find_entries=lambda key: self.audio(path.name, key),
                    open_entry=lambda record: nullcontext(record),
                )
                return
            open_archive(self.rows, self.details, client, path)
            wad = client.files[path]
            wad.requested_bytes = 0
            default = wad.find_entries
            read_entry = wad.read_entry

            def read(key):
                self.metadata.append(key)
                return read_entry(key)

            def find(key):
                if path.name.startswith("zh_CN-assets") and (
                    (path.name == "zh_CN-assets2.wad") != (key in self.second_part)
                ):
                    return []
                if key.endswith("/1.ogg"):
                    if f"/global/{path.name.partition('-')[0]}/" not in key:
                        return []
                    if any(part in key for part in self.broken):
                        return []
                    return [SimpleNamespace(size=24)]
                return default(key)

            wad.find_entries = find
            wad.read_entry = read

        self.enterContext(patch.object(Client, "add", mount))

    def ask(self, **options):
        return run(
            Request(
                client=self.root,
                locale="zh_CN",
                unified=True,
                champion="Annie",
                **options,
            )
        )

    def audio(self, name, key):
        if name != "Annie.wad.client" or not key.endswith(
            (".wpk", "skin0.bin", "skin1.bin", "skin2.bin")
        ):
            return []
        if key in self.broken:
            raise FormatError("bad media directory")
        return [SimpleNamespace(type=0, path_hash=1)]

    @staticmethod
    def media(stream, origin, stack, wanted=None, **kwargs):
        path = origin["path"]
        # 43 与目标事件在同一目录，未被其播放动作引用。
        for number in (42, 43):
            if wanted is None or number in wanted:
                yield number, Clip(dict(origin, bytes=4, source=path), lambda: b"data")

    def game_only(self, omit=None):
        files = [
            f
            for f in manifest(omit).tree.files.values()
            if f.name.endswith(".wad.client")
        ]
        self.root = GameFiles("game", {}, files, None, prefetch=None).root

    def split_assets(self, *details):
        files = self.root.tree.files.values()
        self.second_part.update(data_path("zh_CN", key) for key in details)
        second = SimpleNamespace(name="zh_CN-assets2.wad", id="part2", size=24)
        self.root = GameFiles(
            "game",
            {},
            [f for f in files if f.name.endswith(".wad.client")],
            None,
            prefetch=None,
            assets=[f for f in files if f.name.endswith(".wad")] + [second],
        ).root
        return second.name

    def test_shared_missing_voice_archive_is_one_problem_in_read_only_queries(self):
        # 普通与经典英雄都依赖同一配音包。其他英雄的 zh_CN 仍然可用。
        self.details["champions/60001"]["skins"] = [{"id": 60001000, "name": "base"}]
        for audit in (False, True):
            with self.subTest(audit=audit):
                result = run(
                    Request(
                        client=manifest("Annie.zh_CN"),
                        locale="zh_CN",
                        unified=True,
                        target=["Annie:0", "Jade_Annie:0"],
                        audit=audit,
                    )
                )
                self.assertEqual(result["totals"]["statuses"], {"failed": 2})
                first, second = result["targets"]
                self.assertEqual(first["error_code"], "game_archive_missing")
                self.assertEqual(
                    first["error_params"]["archive"], "Annie.zh_CN.wad.client"
                )
                self.assertEqual(second["shared_with"], first["target"])
                self.assertFalse(self.games)

    def test_broken_extra_assets_only_affect_missing_entries(self):
        part = self.split_assets()
        self.broken.add(part)
        self.declarations(events=False)
        with patch("lol_audio_unpack.lookup.resources.media", self.media):
            game = self.ask(media=True, skin_ids=[0])
        self.assertEqual(game["status"], "ok")
        self.assertEqual([c["id"] for c in game["candidates"]], [42, 43])
        self.assertEqual(self.ask(media=True, category="Lobby")["status"], "ok")
        self.broken.add("champion-ban-vo")
        self.assets.clear()
        missing = self.ask(media=True, category="Lobby")
        self.assertEqual(self.assets.count(part), 1)
        self.assertEqual(missing["status"], "partial")
        self.assertEqual(missing["lobby_missing_kinds"], ["ban"])
        self.assertEqual(missing["issues"][0]["error_params"]["archive"], part)
        self.assertCountEqual(
            [item["lobby"] for item in missing["candidates"][0]["locations"]],
            ["choose", "sfx"],
        )

    def test_split_metadata_keeps_required_details_and_unknown_classic_visible(self):
        part = self.split_assets("champions/1", "champions/60001")
        source = {"client": self.root, "locale": "zh_CN", "unified": True}
        self.assertEqual([s["skin"] for s in self.ask(skins=True)["skins"]], [0, 1, 2])
        self.assertCountEqual(
            [h["alias"] for h in run(Request(**source, champions=""))["champions"]],
            ["Annie", "Jade_Annie", "MonkeyKing", "Jade_Wukong"],
        )
        self.broken.add(part)
        detail = self.ask(skins=True)
        self.assertEqual(detail["status"], "failed")
        self.assertEqual(detail["error_params"]["archive"], part)
        self.assertIn("champions/1.json", detail["error_params"]["path"])
        roster = run(Request(**source, champions=""))
        self.assertEqual(roster["status"], "partial")
        self.assertEqual(
            [h["alias"] for h in roster["missing_champions"]], ["Jade_Annie"]
        )
        batch = run(Request(**source, all_champions=True, category="Lobby"))
        self.assertEqual(batch["totals"]["planned"], 4)
        rows = {row["target"]: row for row in batch["targets"]}
        self.assertEqual(rows["Annie"]["status"], "ok")
        self.assertEqual(rows["Jade_Annie"]["error_params"]["archive"], part)
        self.assertFalse(self.games)

    def test_unreadable_required_roster_is_not_replaced_by_game_filenames(self):
        self.broken.add("zh_CN-assets.wad")
        result = self.ask(media=True, skin_ids=[0])
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["error_code"], "game_archive_invalid")
        self.assertEqual(result["error_params"]["archive"], "zh_CN-assets.wad")
        self.assertFalse(self.games)

    def test_absent_version_file_is_distinct_from_invalid_metadata(self):
        client = SimpleNamespace(track=lambda path: False)
        self.assertEqual(game_versions(Path("Game"), client), {})
        client.track = lambda path: path.name == "content-metadata.json"
        for value in ("{", "null", "{}", '{"version": 1}', '{"version": " "}'):
            with (
                self.subTest(value=value),
                patch.object(Path, "read_text", return_value=value),
                self.assertRaises(ValueError) as caught,
            ):
                game_versions(Path("Game"), client)
            self.assertEqual(caught.exception.error_code, "game_metadata_invalid")
            self.assertEqual(
                caught.exception.error_params["file"], "content-metadata.json"
            )

    def test_roster_distinguishes_missing_package_and_shared_classic(self):
        result = run(
            Request(
                client=manifest("Annie"), locale="zh_CN", unified=True, champions=""
            )
        )
        self.assertEqual(result["status"], "partial")
        self.assertEqual(
            {row["alias"] for row in result["champions"]},
            {"MonkeyKing", "Jade_Wukong"},
        )
        aliases = {row["alias"] for row in result["missing_champions"]}
        self.assertEqual(aliases, {"Annie", "Jade_Annie"})
        (issue,) = result["issues"]
        self.assertEqual(issue["error_params"]["archive"], "Annie.wad.client")
        self.assertEqual(set(issue["targets"]), aliases)
        self.root = manifest("Annie")
        details = self.ask(skins=True)
        self.assertEqual(details["status"], "partial")
        self.assertEqual([row["skin"] for row in details["skins"]], [0, 1, 2])
        self.assertEqual(details["issues"][0]["error_code"], "game_archive_missing")
        self.assertFalse(self.games)

    def test_game_only_roster_reports_known_missing_packages_without_opening_wads(self):
        for omit in ("Annie", "Annie.zh_CN"):
            with self.subTest(omit=omit):
                self.game_only(omit)
                result = run(
                    Request(
                        client=self.root, locale="zh_CN", unified=True, champions=""
                    )
                )
                self.assertEqual(result["status"], "partial")
                self.assertEqual(
                    [c["alias"] for c in result["champions"]], ["MonkeyKing"]
                )
                self.assertEqual(
                    [c["alias"] for c in result["missing_champions"]], ["Annie"]
                )
                self.assertEqual(
                    result["issues"][0]["error_params"]["archive"], f"{omit}.wad.client"
                )
                self.assertFalse(self.games)

    def test_lobby_survives_missing_or_broken_skins(self):
        self.broken.add("Annie.wad.client")
        only = self.ask(media=True, category="Lobby")
        self.assertEqual(only["status"], "ok")
        self.assertFalse(self.games)
        for skin, code in [(999, "skin_unavailable"), (1, "game_archive_invalid")]:
            with self.subTest(skin=skin):
                combined = self.ask(media=True, skin_ids=[skin], category="Lobby")
                self.assertEqual(combined["status"], "partial")
                self.assertEqual(combined["issues"][0]["error_code"], code)
                self.assertEqual(combined["candidates"], only["candidates"])
                alone = self.ask(media=True, skin_ids=[skin])
                self.assertEqual(
                    (alone["status"], alone["error_code"]), ("failed", code)
                )

    def test_lobby_fault_is_limited_to_requested_categories(self):
        self.broken.add("champion-sfx-audios")
        result = self.ask(media=True, category="Lobby")
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["lobby_missing_kinds"], ["sfx"])
        voice = self.ask(
            media=True,
            category="Lobby",
            lobby=True,
            web_selection=True,
            lobby_kinds=("choose", "ban"),
        )
        self.assertEqual(voice["status"], "ok")
        (candidate,) = voice["candidates"]
        self.assertEqual(
            {row["lobby"] for row in candidate["locations"]}, {"choose", "ban"}
        )

    def test_broken_lobby_archive_is_not_retried_for_the_linked_champion(self):
        self.broken.add("default-assets.wad")
        result = run(
            Request(
                client=self.root,
                locale="zh_CN",
                unified=True,
                target=["Annie", "Jade_Annie"],
                category="Lobby",
            )
        )
        self.assertFalse(self.games)
        self.assertCountEqual(self.assets, ["zh_CN-assets.wad", "default-assets.wad"])
        self.assertEqual(result["totals"]["positions"], 4)
        for row in result["targets"]:
            self.assertEqual(row["status"], "partial")
            (issue,) = row["issues"]
            self.assertEqual(issue["error_code"], "game_archive_invalid")
            self.assertEqual(issue["lobby_missing_kinds"], ["sfx"])
        self.assertEqual(result["targets"][1]["issues"][0]["shared_with"], "Annie")

    def declarations(self, *, events=True):
        # 两款皮肤共用同一声明，另一款在自己的库中声明同名事件和同号媒体。
        def units(client, path):
            if path in self.broken:
                raise FormatError("bad BIN")
            bank = "other" if events and path.endswith("skin2.bin") else "base"
            unit = SimpleNamespace(
                category="Annie_Base_VO",
                bank_path=[f"{bank}_events.bnk", f"{bank}.wpk"]
                if events
                else [f"{bank}.wpk"],
                events=[SimpleNamespace(string=CAST, hash=3968515430)]
                if events
                else [],
            )
            return {"path": path}, [unit]

        self.enterContext(patch("lol_audio_unpack.lookup.ownership.read_units", units))

    def test_game_only_whole_hero_has_no_implicit_lobby_failure(self):
        self.game_only()
        self.declarations(events=False)
        only = self.ask(media=True, category="Lobby")
        self.assertEqual(
            (only["status"], only["error_code"]), ("failed", "lobby_metadata_required")
        )
        self.assertFalse(self.games)
        with patch("lol_audio_unpack.lookup.resources.media", self.media):
            whole = self.ask(media=True)
            self.assertEqual(self.games, ["Annie.wad.client", "Annie.zh_CN.wad.client"])
            combined = self.ask(media=True, skin_ids=[1], category="Lobby")
        self.assertEqual(whole["status"], "ok")
        self.assertNotIn("issues", whole)
        self.assertEqual(whole["skin_ids"], [0, 1, 2])
        self.assertEqual(combined["status"], "partial")
        self.assertEqual(combined["issues"][0]["error_code"], "lobby_metadata_required")
        self.assertEqual(
            combined["candidates"][0]["locations"][0]["source"], "base.wpk"
        )

    def test_broken_bin_reports_its_own_selection_or_ownership_only(self):
        self.declarations(events=False)
        self.broken.add("data/characters/annie/skins/skin2.bin")
        with patch("lol_audio_unpack.lookup.resources.media", self.media):
            mixed = self.ask(media=True, skin_ids=[0, 2])
            healthy = self.ask(media=True, skin_ids=[0, 1])
            broken = self.ask(media=True, skin_ids=[2])
        self.assertEqual(mixed["status"], "partial")
        self.assertEqual(mixed["issues"][0]["skins"], [2])
        self.assertEqual(mixed["skin_ids"], [0])
        self.assertNotIn("issues", healthy)
        self.assertEqual(
            healthy["ownership_issues_details"][0]["error_code"], "skin_bin_invalid"
        )
        self.assertEqual(healthy["ownership"]["containers"], [])
        self.assertEqual(
            (broken["status"], broken["error_code"]), ("failed", "skin_bin_invalid")
        )

    def test_exact_position_does_not_report_other_lobby_faults(self):
        self.broken.add("champion-sfx-audios")
        self.declarations(events=False)
        only = self.ask(media=True, category="Lobby")
        source = only["candidates"][0]["locations"][0]["source"]
        with (
            patch("lol_audio_unpack.app.run.deliver"),
            patch("lol_audio_unpack.lookup.resources.media", self.media),
            patch("lol_audio_unpack.lookup.lobby._read", return_value=b"OggS" * 6),
        ):
            chosen = self.ask(category="Lobby", select_ids=[1], source=source, pcm=True)
            ingame = self.ask(category="Lobby", skin_ids=[1], select_ids=[42], pcm=True)
        for result in (chosen, ingame):
            self.assertEqual(result["status"], "ok")
            self.assertNotIn("lobby_missing", result)
            self.assertNotIn("issues", result)

    def test_search_preserves_declarations_and_does_not_read_audio(self):
        self.declarations()
        # 名单来自资料包，单独阻断游戏中的事件图和媒体读取。
        with (
            patch.object(
                EventIndex, "load", side_effect=AssertionError("unexpected bank read")
            ),
            patch(
                "lol_audio_unpack.lookup.resources.media",
                side_effect=AssertionError("unexpected media read"),
            ),
        ):
            found = self.ask(search="R", skin_ids=[2, 1, 0, 1, 999])
            unknown = self.ask(search="not-a-skill")
        self.assertEqual(
            sum(path.endswith("/champions/1.json") for path in self.metadata), 2
        )
        self.assertEqual(found["status"], "partial")
        self.assertEqual(found["issues"][0]["error_params"]["skins"], [999])
        self.assertEqual(found["search"]["status"], "matched")
        self.assertEqual(
            [(r["name"], r["skins"]) for r in found["events"]],
            [(CAST, [0, 1]), (CAST, [2])],
        )
        self.assertEqual(
            (unknown["status"], unknown["search"]["status"]), ("ok", "unknown")
        )
        self.assertEqual(unknown["events"], [])

    def test_exact_event_matches_only_the_sources_of_each_skin(self):
        self.declarations()

        def resolve(index, declaration):
            bank, path = declaration.banks
            event = EventResult(declaration.hash, bank, "complete", media_ids=(42,))
            return {"path": bank}, PlaybackResult(event, event), {42: {path}}

        with (
            patch.object(EventIndex, "resolve", resolve),
            patch("lol_audio_unpack.lookup.resources.media", self.media),
        ):
            both = self.ask(event=CAST)
            self.broken.add("other.wpk")
            damaged = self.ask(event=CAST)
            only_damaged = self.ask(event=CAST, skin_ids=[2])
        (candidate,) = both["candidates"]
        self.assertEqual(candidate["id"], 42)
        self.assertEqual(
            {row["source"]: row["skins"] for row in candidate["locations"]},
            {"base.wpk": [0, 1], "other.wpk": [2]},
        )
        self.assertEqual(damaged["status"], "partial")
        (remaining,) = damaged["candidates"][0]["locations"]
        self.assertEqual(
            (remaining["source"], remaining["skins"]), ("base.wpk", [0, 1])
        )
        self.assertEqual(damaged["issues"][0]["path"], "other.wpk")
        self.assertEqual(damaged["issues"][0]["error_code"], "media_container_invalid")
        self.assertEqual(only_damaged["status"], "failed")
        self.assertEqual(
            only_damaged["issues"][0]["error_code"], "media_container_invalid"
        )

    def test_same_skin_unresolved_names_do_not_contribute_candidates(self):
        # Evelynn 原皮同名事件分列在 VO、SFX。令两条声明分别引用不同的媒体编号。
        units = [
            SimpleNamespace(
                category=kind,
                bank_path=[f"{kind}_events.bnk", f"{kind}.wpk"],
                events=[SimpleNamespace(string=CAST, hash=3968515430)],
            )
            for kind in ("VO", "SFX")
        ]
        unresolved = set()

        def resolve(index, declaration):
            bank, path = declaration.banks
            number = 42 if declaration.category == "VO" else 43
            status = "partial" if number in unresolved else "complete"
            event = EventResult(declaration.hash, bank, status, media_ids=(number,))
            return {"path": bank}, PlaybackResult(event, event), {number: {path}}

        with (
            patch(
                "lol_audio_unpack.lookup.ownership.read_units", return_value=({}, units)
            ),
            patch.object(EventIndex, "resolve", resolve),
            patch("lol_audio_unpack.lookup.resources.media", self.media),
        ):
            both = self.ask(event=CAST, skin_ids=[0])
            voice = self.ask(event=CAST, skin_ids=[0], category="VO")
            unresolved.add(43)
            partial = self.ask(event=CAST, skin_ids=[0])
            unresolved.add(42)
            failed = self.ask(event=CAST, skin_ids=[0])
        self.assertEqual(both["status"], "ok")
        self.assertEqual([c["id"] for c in both["candidates"]], [42, 43])
        self.assertEqual([c["id"] for c in voice["candidates"]], [42])
        self.assertEqual(partial["status"], "partial")
        self.assertEqual([c["id"] for c in partial["candidates"]], [42])
        self.assertEqual(partial["issues"][0]["category"], "SFX")
        self.assertEqual(partial["issues"][0]["skins"], [0])
        self.assertNotIn("unresolved", partial)
        self.assertEqual(
            (failed["status"], failed["error_code"]), ("failed", "playback_unresolved")
        )
        self.assertNotIn("candidates", failed)

    def test_supplement_can_use_first_selected_skin_without_reopening_bins(self):
        # 皮肤 2 的播放引用需要在皮肤 0 的目录补查。只有皮肤 2 声明这个事件。
        reads = []

        def units(client, path):
            name = Path(path).stem
            reads.append(name)
            entry = SimpleNamespace(category="VO", bank_path=[f"{name}.wpk"], events=[])
            if name == "skin2":
                entry.bank_path.insert(0, "skin2_events.bnk")
                entry.events.append(SimpleNamespace(string=CAST, hash=3968515430))
            return {"path": path}, [entry]

        def resolve(index, declaration):
            bank, path = declaration.banks
            event = EventResult(declaration.hash, bank, "complete", media_ids=(42,))
            return {"path": bank}, PlaybackResult(event, event), {42: {path}}

        def media(stream, origin, *args, **kwargs):
            if origin["path"] == "skin0.wpk":
                yield from self.media(stream, origin, *args, **kwargs)

        with (
            patch("lol_audio_unpack.lookup.ownership.read_units", units),
            patch("lol_audio_unpack.lookup.hero_media.read_units", units),
            patch.object(EventIndex, "resolve", resolve),
            patch.object(EventIndex, "companions", return_value=[]),
            patch("lol_audio_unpack.lookup.resources.media", media),
        ):
            result = self.ask(event=CAST, skin_ids=[2, 0])
        self.assertEqual(result["status"], "ok")
        (candidate,) = result["candidates"]
        (location,) = candidate["locations"]
        self.assertEqual(
            (candidate["id"], location["source"], location["skins"]),
            (42, "skin0.wpk", [2]),
        )
        self.assertCountEqual(reads, ["skin0", "skin1", "skin2"])
