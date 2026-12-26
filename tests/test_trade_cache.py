"""Replay only completed local receipts, with no side effects on the Trader."""

import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock

from pob2_mcp.files import sha
from pob2_mcp.market import Market, encode
from pob2_mcp.trade_cache import load_runs

HERO = {"token": "1" * 32, "lastLeague": "Standard"}
CHAR = "2" * 64
ITEM = "Rarity: Rare\nSample\nIron Ring\nItem Level: 80\nImplicits: 0\n+10 to Strength"


def offer(k, price=1, **overrides):
    return {"key": f"{k:040x}", "currency": "divine", "price": price, "raw": ITEM, **overrides}


class TradeCache(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.market = Market(Mock(), store=Path(root.name), allow_character=True)
        self.now = int(time.time())

    def tearDown(self):
        self.assertEqual(self.market.runtime.mock_calls, [])

    def save(self, slots, *, when=0, plan=None, result=None):
        jobs = [{"slot": s} for s in slots]
        metadata = {
            "league": HERO["lastLeague"],
            "token": HERO["token"],
            "character_sha256": None,
            "jobs": jobs,
            "inputs": jobs,
            "currency": "div",
            "budget": 20,
            "created": (self.now - when - 10) * 10**9,
            "pages": 10,
            **(plan or {}),
        }
        raw = encode(metadata)
        run = sha(raw)[:24]
        folder = self.market.store / "runs" / run
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "plan.json").write_bytes(raw)
        groups = [{"slot": k, "receivedAt": self.now - when, "rows": v} for k, v in slots.items()]
        results = {"run_id": run, "state": "complete", "results": groups, **(result or {})}
        (folder / "results.json").write_bytes(encode(results))
        return run

    def load(self, *runs, char=None, budget=10, stale=False):
        return load_runs(self.market, list(runs), HERO, char, "div", budget, allow_stale=stale)

    def test_newest_duplicate_only_and_two_assignments_for_one_listing(self):
        newer = self.save({"Ring 1": [offer(1, 0.8)], "Ring 2": [offer(1, 0.8)]})
        older = self.save({"Ring 1": [offer(1, 0.8)]}, when=30)
        for runs in ((older, newer), (newer, older)):
            items, info = self.load(*runs)
            self.assertEqual({i["slot"] for i in items}, {"Ring 1", "Ring 2"})
            self.assertTrue(all(i["run_id"] == newer and i["price"] == 0.8 for i in items))
            self.assertEqual(info["received"], 3)
            self.assertEqual(info["excludedByReason"], {"duplicate": 1})
            self.assertFalse(info["stale"] or info["partial"])
            self.assertGreaterEqual(max(r["ageSeconds"] for r in info["runs"]), 30)

    def test_reject_conflicts_across_slots_even_when_new_price_exceeds_budget(self):
        a = self.save({"Ring 1": [offer(1), offer(2), offer(3), offer(4, 10)]})
        b = self.save({"Ring 2": [offer(1, 11), offer(2, raw=ITEM + "0"), offer(3, 0.5)]})
        items, info = self.load(a, b)
        self.assertEqual([x["key"] for x in items], [offer(4)["key"]])
        self.assertEqual(info["excludedByReason"], {"conflicting_listing": 5, "over_budget": 1})

    def test_exclude_malformed_offers(self):
        offers = [
            offer(1, True),
            offer(2, 0),
            offer(3, "1"),
            offer(4, 21),
            offer(5, 11),
            offer(6, currency="chaos"),
            offer(7, raw=""),
            offer(8, raw=ITEM + "\x00"),
            offer(9, raw=ITEM + "a" * 16000),
            offer(10, key=""),
            offer(11),
        ]
        rows, info = self.load(self.save({"Ring 1": offers}))
        self.assertEqual([r["key"] for r in rows], [offer(11)["key"]])
        self.assertEqual(
            info["excludedByReason"],
            {
                "over_budget": 1,
                "invalid_price": 4,
                "wrong_currency": 1,
                "invalid_item": 3,
                "invalid_key": 1,
            },
        )

    def test_revision_and_access(self):
        char = self.save({"Ring 1": [offer(1)]}, plan={"character_sha256": CHAR})
        self.assertFalse(self.load(char, char=CHAR)[1]["stale"])
        old = self.save({"Ring 2": [offer(1)]}, plan={"token": "3" * 32})
        for run, digest in [(char, None), (char, "4" * 64), (old, None)]:
            with self.assertRaisesRegex(ValueError, "revision"):
                self.load(run, char=digest)
            info = self.load(run, char=digest, stale=True)[1]
            self.assertTrue(info["stale"] and info["runs"][0]["stale"])
        self.market.allow_character = False
        with self.assertRaisesRegex(ValueError, "character"):
            self.load(char, stale=True)
        for override in [{"league": "Wrong"}, {"currency": "ex"}]:
            with self.assertRaisesRegex(ValueError, "league and currency"):
                self.load(self.save({"Ring 1": []}, plan=override), stale=True)

    def test_incomplete_coverage_and_preserved_metadata(self):
        groups = [{"slot": "Ring 1", "receivedAt": self.now, "rows": [offer(k) for k in range(10)]}]
        run = self.save(
            {"Ring 1": [], "Ring 2": []},
            plan={
                "pages": 1,
                "rules": {"resists": {"Chaos": "ignore"}},
                "link_locale": {"language": "ru"},
            },
            result={"results": groups},
        )
        _, info = self.load(run)
        self.assertTrue(info["partial"])
        summary = info["runs"][0]
        self.assertEqual(summary["missingSlots"], ["Ring 2"])
        self.assertEqual(summary["cappedSlots"], ["Ring 1"])
        self.assertEqual(summary["link_locale"]["language"], "ru")
        self.assertEqual(summary["rules"]["resists"], {"Chaos": "ignore"})
        self.assertTrue(self.load(self.save({"Ring 1": []}), budget=21)[1]["partial"])

    def test_untrusted_receipts(self):
        slot = {"Ring 1": [offer(1)]}
        foreign = {"slot": "Ring 2", "receivedAt": self.now, "rows": []}
        for patch in [
            {"result": {"state": "pending"}},
            {"result": {"run_id": "0" * 24}},
            {"result": {"results": [foreign]}},
            {"plan": {"inputs": [{"slot": "Ring 2"}]}},
            {"plan": {"token": "opaque"}},
            {"plan": {"created": (self.now + 80) * 10**9}},
            {"plan": {"pages": 11}},
            {"plan": {"character_sha256": "opaque"}},
        ]:
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                self.load(self.save(slot, **patch), stale=True)
        run = self.save(slot)
        for runs in [[], ["../" + "a" * 21], [run, run], [f"{i:024x}" for i in range(7)]]:
            with self.assertRaisesRegex(ValueError, "run IDs"):
                self.load(*runs)
        folder = self.market.store / "runs" / run
        (folder / "plan.json").write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "digest"):
            self.load(run)
        self.save(slot)
        (folder / "results.json").unlink()
        with self.assertRaisesRegex(ValueError, "pob_trade_review"):
            self.load(run)
        self.assertFalse((folder / "results.json").exists())

    def test_combined_limit(self):
        full = self.save({f"Jewel {n}": [offer(i) for i in range(100)] for n in range(11)})
        extra = self.save({"Ring 1": [offer(100)]})
        self.assertEqual(len(self.load(full)[0]), 1100)
        with self.assertRaisesRegex(ValueError, "1,100"):
            self.load(full, extra)
