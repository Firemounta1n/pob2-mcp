"""Only synthetic receipts and a local stand-in for PoB's authenticated Trader."""

import asyncio
import base64
import gzip
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from mcp.server.fastmcp import FastMCP

from pob2_mcp.files import sha
from pob2_mcp.market import Market, encode
from pob2_mcp.trade_links import TradeLocale
from pob2_mcp.trade_recheck import Package, recheck, register_trade_recheck

TOKEN = "a" * 32
OTHER = "b" * 32
LEAGUE = "Test"
RING = "Ring 1"
SWORD = "Weapon 1"
STAT = "explicit.stat_123"


def item(n, cost=1, roll=5):
    return {
        "key": f"{n:040x}",
        "raw": f"Rarity: Rare\nSample\nIron Ring\nItem Level: 80\nImplicits: 0\n+{roll} to Strength",
        "price": cost,
        "currency": "divine",
    }


def package(run, *choices, extra=0):
    return Package(
        offers=[{"run_id": run, "slot": slot, "key": item(n)["key"]} for slot, n in choices],
        extra_cost=extra,
    )


class Recheck(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.market = Market(Mock(), store=self.root)
        self.hero = {"token": TOKEN, "lastLeague": LEAGUE, "trade": "ready", "maxTradePages": 10}
        self.market.snapshot = Mock(side_effect=lambda: {"hero": self.hero.copy()})
        self.market.source = Mock(return_value={})
        self.market.evaluate = Mock(side_effect=self.evaluate)
        self.market.request = Mock(side_effect=self.request)
        self.answers = []
        self.starts = []
        self.pending = False
        self.timeout = False
        self.no_selector = False

    def request(self, token, mode, **kw):
        self.assertEqual(token, TOKEN)
        if mode == "start":
            self.starts.append(kw)
            if self.timeout:
                raise RuntimeError("untrusted detail")
            return {"state": "pending"}
        if mode == "results":
            if self.pending:
                return {"run_id": kw["id"], "state": "pending"}
            return self.receipt(kw["id"], self.answers.pop(0))
        self.assertEqual(mode, "collect")
        return {"ok": True}

    def evaluate(self, source, **kw):
        if "swaps" not in kw:
            return {"hero": {}, "base": {"Life": 100}}
        trials = []
        for swap in kw["swaps"]:
            value = int(swap[0]["raw"].split("+")[-1].split()[0])
            stat = {"id": STAT, "value": {"min": value, "max": value}}
            trials.append(
                {
                    "selectors": [
                        {
                            "base": "Iron Ring",
                            "itemLevel": 80,
                            "filters": [] if self.no_selector else [stat],
                        }
                    ]
                }
            )
        return {"trials": trials}

    @staticmethod
    def receipt(run, offers, age=0):
        return {
            "run_id": run,
            "state": "complete",
            "results": [
                {"slot": k, "receivedAt": int(time.time()) - age, "rows": v} for k, v in offers.items()
            ],
        }

    def save(self, offers, age=10, token=TOKEN, currency="div", league=LEAGUE, character=None):
        def job(slot):
            query = {
                "filters": {"type_filters": {"filters": {"category": {"option": "accessory.ring"}}}},
                "stats": [{"type": "and", "filters": [{"id": STAT, "value": {"min": 2}}]}],
            }
            return {
                "slot": slot,
                "custom": True,
                "body": encode({"query": query, "unused": "untrusted marker"}).decode(),
            }

        slots = list(offers)
        raw = encode(
            {
                "token": token,
                "league": league,
                "currency": currency,
                "budget": 30,
                "pages": 10,
                "created": time.time_ns() - (age + 60) * 10**9,
                "character_sha256": character,
                "jobs": [job(s) for s in slots],
                "params": {"group": 3, "skill": None, "noBanner": False},
                "inputs": [{"slot": s, "weights": [{"stat": "Life", "weightMult": 1}]} for s in slots],
            }
        )
        run = sha(raw)[:24]
        folder = self.root / "runs" / run
        folder.mkdir(parents=True)
        (folder / "plan.json").write_bytes(raw)
        (folder / "results.json").write_bytes(encode(self.receipt(run, offers, age)))
        return run

    def draft(self, *pkgs, budget=10, **kw):
        return recheck(
            self.market, packages=list(pkgs), token=TOKEN, currency="div", budget=budget, **kw
        )

    def send(self, draft, **kw):
        return recheck(self.market, check_id=draft["check_id"], token=TOKEN, submit=True, **kw)

    def test_exact_package_ranking_and_reuse(self):
        run = self.save({RING: [item(1, 2), item(3, 3), item(4, 4)], SWORD: [item(2, 5)]})
        main = package(run, (RING, 1), (SWORD, 2), extra=0.3)
        second = package(run, (RING, 3), (SWORD, 2))
        third = package(run, (RING, 4))
        locale = TradeLocale(language="ru", bases={"Iron Ring": "Железное кольцо"})
        draft = self.draft(main, second, third, link_locale=locale)
        self.assertEqual(draft["batches"], 1)
        self.assertFalse(draft["submitted"])
        self.assertEqual(draft["state"], "prepared")
        self.assertEqual(len(draft["queries"]), 2)
        self.assertEqual(recheck(self.market, check_id=draft["check_id"])["state"], "needs_submit")
        self.market.request.assert_not_called()
        self.answers = [{RING: [item(1, 4.9), item(3, 3)], SWORD: [item(2, 5)]}]
        result = self.send(draft)
        self.assertEqual(result["state"], "complete")
        self.assertEqual(result["selection"], 2)
        a, b, c = result["rows"]
        self.assertEqual(a["cost"], 10.2)
        self.assertEqual(a["left"], -0.2)
        self.assertEqual(a["originalCost"], 7.3)
        link = a["offers"][0]["localizedTradeUrl"]
        self.assertTrue(link.startswith("https://ru.pathofexile.com/"))
        decoded = json.loads(gzip.decompress(base64.urlsafe_b64decode(link.rsplit("/", 1)[1] + "==")))
        self.assertEqual(decoded["type"], "Железное кольцо")
        self.assertEqual(
            decoded["filters"]["trade_filters"]["filters"]["price"],
            {"max": 4.9, "option": "divine", "min": 4.9},
        )
        self.assertFalse(a["withinBudget"])
        self.assertTrue(b["availabilityVerified"])
        self.assertEqual(c["offers"][0]["status"], "not_returned")
        self.assertIsNone(c["cost"])
        self.assertEqual(self.starts[0]["pages"], 10)
        query = json.loads(self.starts[0]["jobs"][0]["body"])["query"]
        self.assertEqual(query["stats"][0]["filters"][0]["value"], {"min": 5, "max": 5})
        self.assertEqual(
            query["filters"]["trade_filters"]["filters"]["price"], {"max": 10, "option": "divine"}
        )
        self.assertEqual(query["filters"]["type_filters"]["filters"]["ilvl"], {"min": 80, "max": 80})
        self.assertNotIn(TOKEN, str((draft, result)))
        self.assertNotIn("Rarity:", str((draft, result)))
        self.assertNotIn("untrusted marker", str(self.starts))
        self.assertEqual(result["run_ids"], [self.starts[0]["id"]])
        self.assertFalse(self.send(draft)["submitted"])
        self.assertEqual(len(self.starts), 1)
        with patch("pob2_mcp.trade_recheck.time.time", return_value=time.time() + 180):
            aged = self.send(draft)
        self.assertIsNone(aged["selection"])
        self.assertEqual(aged["rows"][0]["offers"][0]["status"], "aged")

    def test_special_rolls_use_one_source_query_and_still_require_item_identity(self):
        run = self.save({SWORD: [item(1), item(2, roll=7)]})

        def special(source, **kw):
            data = self.evaluate(source, **kw)
            for trial in data.get("trials", []):
                trial["selectors"][0]["filters"][0]["id"] = "crafted.stat_123"
            return data

        self.market.evaluate.side_effect = special
        draft = self.draft(package(run, (SWORD, 1)), package(run, (SWORD, 2)))
        self.assertEqual(draft["batches"], 1)
        self.assertEqual(draft["queries"][0]["mode"], "original_search")
        self.answers = [{SWORD: [item(20), item(2, roll=7)]}]
        result = self.send(draft)
        self.assertEqual(result["selection"], 2)
        self.assertEqual(len(self.starts), 1)

    def test_pending_and_conflicting_repeated_slot(self):
        run = self.save({RING: [item(1), item(2, roll=7)]})
        draft = self.draft(package(run, (RING, 1)), package(run, (RING, 2)))
        self.assertEqual(draft["batches"], 2)
        self.pending = True
        self.assertEqual(self.send(draft, wait_seconds=0)["state"], "pending")
        self.assertEqual(self.send(draft, wait_seconds=0)["state"], "pending")
        self.assertEqual(len(self.starts), 1)
        self.pending = False
        self.answers = [{RING: [item(1, 1)]}, {RING: [item(1, 3), item(2, roll=7)]}]
        paused = recheck(self.market, check_id=draft["check_id"])
        self.assertEqual(paused["state"], "needs_submit")
        self.assertIsNone(paused["selection"])
        self.assertEqual(len(self.starts), 1)
        result = self.send(draft)
        self.assertEqual(len(self.starts), 2)
        self.assertEqual(result["selection"], 2)
        self.assertEqual(result["rows"][0]["offers"][0]["status"], "conflicting_listing")

    def test_changed_item_missing_slot_invalid_row(self):
        run = self.save({RING: [item(1), item(2)], SWORD: [item(3)]})
        draft = self.draft(package(run, (RING, 1)), package(run, (RING, 2)), package(run, (SWORD, 3)))
        self.answers = [{RING: [item(1, roll=4), item(5), item(2, 0)]}]
        result = self.send(draft)
        self.assertTrue(result["coverage"][0]["partial"])
        self.assertIsNone(result["selection"])
        self.assertEqual(
            [x["offers"][0]["status"] for x in result["rows"]],
            ["item_changed", "invalid_listing", "not_returned"],
        )
        self.assertNotIn("sold", str(result))

    def test_archive_offline_never_confirms(self):
        run = self.save({RING: [item(1)]}, token=OTHER)
        candidate = package(run, (RING, 1))
        other = self.save({RING: [item(1, 0.4)]})
        report = self.draft(candidate, replay_run_ids=[other], allow_stale=True)
        self.assertEqual(report["rows"][0]["cost"], 0.4)
        self.assertIsNone(report["selection"])
        self.assertFalse(report["rows"][0]["availabilityVerified"])
        self.assertEqual(report["run_ids"], [])
        self.market.snapshot.assert_not_called()
        with self.assertRaisesRegex(ValueError, "Source revision"):
            self.draft(candidate)
        draft = self.draft(candidate, allow_stale=True)
        self.assertEqual(draft["state"], "replay_only")
        with self.assertRaisesRegex(ValueError, "archive"):
            self.send(draft)
        replay = recheck(self.market, check_id=draft["check_id"], replay_run_ids=[other])
        self.assertEqual(replay["state"], "replay_only")
        self.market.request.assert_not_called()

    def test_no_selector_falls_back_to_typed_search(self):
        self.no_selector = True
        run = self.save({RING: [item(1)]})
        draft = self.draft(package(run, (RING, 1)))
        self.assertEqual(draft["queries"][0]["mode"], "original_search")
        self.answers = [{RING: []}]
        result = self.send(draft)
        self.assertIsNone(result["selection"])
        self.assertNotIn("untrusted marker", str(self.starts))

    def test_unconfirmed_repeated_hero_and_integrity(self):
        run = self.save({RING: [item(1)]})
        draft = self.draft(package(run, (RING, 1)))
        self.timeout = self.pending = True
        self.assertEqual(self.send(draft, wait_seconds=0)["state"], "unconfirmed")
        self.assertEqual(self.send(draft, wait_seconds=0)["state"], "pending")
        self.assertEqual(len(self.starts), 1)
        self.hero["token"] = OTHER
        with self.assertRaisesRegex(ValueError, "live hero changed"):
            self.send(draft)
        self.hero["token"] = TOKEN
        (self.root / "runs" / run / "results.json").write_bytes(
            encode(self.receipt(run, {RING: [item(1, 3)]}))
        )
        with self.assertRaisesRegex(ValueError, "Original result changed"):
            self.send(draft)
        self.assertEqual(len(self.starts), 1)

    def test_input_guards_and_registration(self):
        run = self.save({RING: [item(1)]})
        for kw in ({"currency": "c"}, {"token": OTHER}, {"league": "Other"}, {"character": "0" * 64}):
            wrong = self.save({RING: [item(1)]}, **kw)
            with self.assertRaises(ValueError):
                self.draft(package(run, (RING, 1)), replay_run_ids=[wrong])
        with self.assertRaises(ValueError):
            package(run, (RING, 1), (SWORD, 1))
        with self.assertRaises(ValueError):
            self.draft(package(run, (SWORD, 1)))
        with self.assertRaises(ValueError):
            self.draft(package(run, (RING, 1)), submit=True)
        server = FastMCP("recheck")
        register_trade_recheck(server, self.market)
        tool = asyncio.run(server.list_tools())[0]
        self.assertTrue(tool.annotations.openWorldHint)
        self.assertFalse(tool.annotations.readOnlyHint)
        self.assertFalse(tool.inputSchema["properties"]["submit"]["default"])
        self.assertEqual(tool.inputSchema["properties"]["pages"]["default"], 10)
        _, result = asyncio.run(
            server.call_tool(
                tool.name,
                {
                    "token": TOKEN,
                    "currency": "div",
                    "budget": 10,
                    "packages": [package(run, (RING, 1)).model_dump()],
                    "replay_run_ids": [run],
                },
            )
        )
        self.assertFalse(result["submitted"])
        self.assertEqual(result["state"], "replay_only")
        self.market.request.assert_not_called()
