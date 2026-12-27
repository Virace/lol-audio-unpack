"""从跨组三处同号缩减。仅替换输入资源，验证生成与复核均能拒绝残缺证据。"""

import unittest
from copy import deepcopy
from types import SimpleNamespace

from riotmanifest import Chunk, Part, Plan

from tools.supplement_proof import build, encode, sha, verify_bytes
from tools.supplement_scan import Inventory


class SupplementTest(unittest.TestCase):
    def setUp(self):
        self.scope = {"alias": "Example", "skin": 1, "locale": "zh_CN"}
        self.sources = ["test.wad/" + name + ".wpk" for name in ("a", "b", "c")]
        first = self.sources[0]
        self.doc = {
            "events": [{"targets": [[42, first]]}],
            "tracks": [{"id": 42, "source": first}],
        }
        self.body = b"RIFF\x08\0\0\0WAVEabcd"
        self.inventory = Inventory(
            {"id": 2, "alias": "Example"},
            [0, 1, 2, 3],
            dict(zip(self.sources, [{0}, {2}, {3}], strict=True)),
            [(42, name, 32, len(self.body)) for name in self.sources],
            {
                (42, name): (32 + 64 * i, self.body)
                for i, name in enumerate(self.sources)
            },
        )

    def generate(self):
        def unique(path):
            i = self.sources.index("test.wad/" + path)
            record = SimpleNamespace(offset=64 * i, size=64, path_hash=i, sha256=i)
            return SimpleNamespace(record=record)

        def plan(ranges):
            ((start, size),) = ranges
            return Plan(1, (Part(0, start, size, 0, Chunk(2**63 + 1, 9, 0, 100, 192)),))

        return build(
            self.scope.copy(),
            self.inventory,
            self.doc,
            SimpleNamespace(unique=unique),
            {"test.wad": SimpleNamespace(plan=plan, hash_type=1)},
            [[42, self.sources[0], len(self.body), sha(self.body)]],
        )

    def test_late_conflict_and_preload(self):
        for data, reason in (
            (self.body[:-1] + b"z", "同号冲突"),
            (self.body[:-1], "预载"),
        ):
            with self.subTest(reason=reason):
                self.inventory.bodies[42, self.sources[-1]] = (160, data)
                with self.assertRaisesRegex(AssertionError, reason):
                    self.generate()

    def test_fixed_digest_and_independent_enumeration(self):
        reference = self.generate()
        rows = reference["media"][0]["candidates"]
        self.assertEqual([r["source"] for r in rows], self.sources)
        self.assertEqual(rows[-1]["parts"], [["8000000000000001", 192, 160, 16]])
        raw = encode(reference)
        verify_bytes(raw, sha(raw), reference)
        with self.assertRaisesRegex(AssertionError, "文件外摘要"):
            verify_bytes(raw, sha(b""), reference)
        for change in ("omit", "chunk", "conflict", "locale", "skin", "unknown"):
            with self.subTest(change=change):
                changed = deepcopy(reference)
                item = changed["media"][0]
                candidates = item["candidates"]
                if change == "omit":
                    candidates.pop()
                elif change == "chunk":
                    candidates[-1]["parts"][0][0] = "8000000000000000"
                elif change == "conflict":
                    candidates[-1]["sha256"] = sha(b"other")
                elif change == "locale":
                    changed["scope"]["locale"] = "en_US"
                elif change == "skin":
                    changed["scope"]["skin"] = 2
                else:
                    item["id"] = 43
                raw = encode(changed)
                with self.assertRaisesRegex(AssertionError, "独立完整枚举"):
                    verify_bytes(raw, sha(raw), reference)
