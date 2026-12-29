"""只检查便携包的启动契约，架构和真实依赖另由各平台构建验证。"""

import json
import sys
import tarfile
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

TOOLS = Path(__file__).resolve().parents[1] / "tools"
with patch.object(sys, "path", [str(TOOLS), *sys.path]):
    import release_packages
    from freeze.workbench import write_launcher


class PortableLaunchTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))

    def archive(self, system, entries, *, layout="unified", executable=True):
        root = f"lol-audio-unpack-4.0.0-pre.2-{system}"
        record = {"platform": system, "schema": 1}
        if layout:
            record["launcher_layout"] = layout
        data = {
            "BUILD.json": json.dumps(record).encode(),
            "lib/lol_audio_unpack/web/dist/index.html": b"page",
            **entries,
        }
        if system == "win-amd64":
            path = self.folder / f"{root}.zip"
            with ZipFile(path, "w") as archive:
                for name, content in data.items():
                    archive.writestr(f"{root}/{name}", content)
        else:
            path = self.folder / f"{root}.tar.gz"
            with tarfile.open(path, "w:gz") as archive:
                for name, content in data.items():
                    item = tarfile.TarInfo(f"{root}/{name}")
                    if name == "lau" or (name == "lau-web" and executable):
                        item.mode = 0o755
                    item.size = len(content)
                    archive.addfile(item, BytesIO(content))
        return path

    def test_dual_programs_cannot_pass_as_unified(self):
        for system, entries in (
            ("win-amd64", {"lau.exe": b"MZ", "lau-web.exe": b"MZ"}),
            ("linux-x86_64", {"lau": b"\x7fELF", "lau-web": b"\x7fELF"}),
        ):
            with self.subTest(platform=system):
                original = self.archive(system, entries, layout=None)
                with self.assertRaises(ValueError):
                    release_packages.read_build(original)
                legacy = release_packages.read_build(original, allow_legacy=True)
                self.assertEqual(legacy["platform"], system)
                mislabeled = self.archive(system, entries)
                with self.assertRaises(ValueError):
                    release_packages.read_build(mislabeled, allow_legacy=True)

    def test_script_matches_platform_and_keeps_all_arguments(self):
        for system, binary, header, script in (
            ("win-amd64", "lau.exe", b"MZ", "lau-web.bat"),
            ("linux-x86_64", "lau", b"\x7fELF", "lau-web"),
            ("macos-arm64", "lau", b"\xca\xfe\xba\xbe", "lau-web"),
        ):
            with self.subTest(platform=system):
                folder = self.folder / system
                folder.mkdir()
                write_launcher(folder, system)
                entries = {binary: header, script: (folder / script).read_bytes()}
                actual = release_packages.read_build(self.archive(system, entries))
                self.assertEqual(actual["launcher_layout"], "unified")
                if system == "win-amd64":
                    mixed = {**entries, "lau-web.exe": header}
                    with self.assertRaises(ValueError):
                        release_packages.read_build(self.archive(system, mixed))
                    entries[script] = b'@echo off\r\n"%~dp0lau.exe" web %1\r\n'
                else:
                    with self.assertRaises(ValueError):
                        release_packages.read_build(
                            self.archive(system, entries, executable=False)
                        )
                    entries[script] = b'#!/bin/sh\nexec ./lau web "$1"\n'
                with self.assertRaises(ValueError):
                    release_packages.read_build(self.archive(system, entries))
