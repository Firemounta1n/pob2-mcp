"""The standalone market must not touch a character, editor snapshot or simulator."""

import base64
import gzip
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from pob2_mcp.item_filters import ItemFilters
from pob2_mcp.market import Market
from pob2_mcp.trade_items import prepare_items, review_items
from pob2_mcp.trade_links import TradeLocale


def decode(url):
    return json.loads(gzip.decompress(base64.urlsafe_b64decode(url.split("/")[-1] + "===")))


def listing(key, price, uses):
    return {
        "key": key,
        "price": price,
        "raw": f"Breach Tablet\n{uses}",
        "currency": "divine",
        "ilvl": 80,
    }


class StandaloneTrade(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.runtime = Mock()
        self.market = Market(self.runtime, Path(temp.name))
        self.rows = []
        self.calls = []
        self.runtime.live.side_effect = self.bridge

    def bridge(self, command):
        mode = command["mode"]
        self.calls.append(mode)
        self.assertFalse(command.get("token"))
        if mode == "trade_items_status":
            return {"trade": "ready"}  # No implicit league, build or token.
        if mode == "trade_items_start":
            self.assertEqual(len(command["jobs"]), 1)
            self.assertEqual(set(command["jobs"][0]), {"body"})
            self.assertEqual(command["league"], "Example")
            return {"state": "pending"}
        if mode == "trade_items_results":
            return {"run_id": command["id"], "state": "complete", "results": [{"rows": self.rows}]}
        if mode == "trade_items_collect":
            return {"ok": True}
        raise AssertionError(mode)

    def prepare(self, **filters):
        return prepare_items(
            self.market,
            "Example",
            ItemFilters(base="Breach Tablet", **filters),
            "div",
            2,
            link_locale=TradeLocale(language="ru", bases={"Breach Tablet": "Плитка Разлома"}),
        )

    def test_submit_once_and_rank_cached_items_without_pob(self):
        plan = self.prepare()
        self.assertFalse(plan["submitted"])
        self.runtime.live.assert_not_called()
        self.assertEqual(decode(plan["tradeUrl"]), plan["query"])
        self.assertEqual(decode(plan["localizedTradeUrl"])["type"], "Плитка Разлома")
        key = plan["plan_id"]
        with self.assertRaisesRegex(ValueError, "workflow"):
            self.market.start(key)
        run = self.market.start(key, items=True)["run_id"]
        self.assertTrue(self.market.start(key, items=True)["repeated"])
        self.assertEqual(self.calls.count("trade_items_start"), 1)
        self.rows = [
            listing("A", 2, "10 uses remaining"),
            listing("B", 1, "1 use remaining"),
            listing("C", 1.2, "Uses remaining: 8"),
            listing("D", 1, ""),
            listing("A", 2, "10 uses remaining"),
            listing("E", 3, "10 uses remaining"),
            dict(listing("F", 1, ""), currency="chaos"),
        ]
        with self.assertRaisesRegex(ValueError, "workflow"):
            self.market.read(run)
        result = review_items(self.market, run)
        self.assertEqual(result["offers"][0]["price"], 1)
        self.assertEqual(self.calls[-1], "trade_items_collect")
        self.runtime.live.side_effect = AssertionError("Cache must work offline")
        ranked = review_items(self.market, run, sort_by="price_per_use")
        self.assertEqual([o["key"] for o in ranked["offers"]], list("CABD"))
        self.assertEqual((ranked["received"], ranked["matched"], ranked["rejected"]), (7, 4, 3))
        self.assertIsNone(ranked["offers"][-1]["pricePerUse"])
        self.assertAlmostEqual(ranked["offers"][0]["pricePerUse"], 0.15)
        narrowed = decode(ranked["offers"][0]["tradeUrl"])
        self.assertEqual(narrowed["stats"][0]["filters"][0]["value"], {"min": 8, "max": 8})
        self.assertEqual(narrowed["filters"]["trade_filters"]["filters"]["price"]["min"], 1.2)
        self.assertEqual(decode(ranked["tradeUrl"]), plan["query"])
        self.runtime.worker.assert_not_called()

    def test_remaining_mismatch_and_empty_results(self):
        plan = self.prepare(uses_remaining=10)
        run = self.market.start(plan["plan_id"], items=True)["run_id"]
        self.rows = [listing("A", 1, "2 uses remaining"), listing("B", 1, "unknown")]
        self.assertEqual(review_items(self.market, run)["offers"], [])
        self.rows.clear()
        other = self.market.start(self.prepare()["plan_id"], items=True)
        self.assertEqual(review_items(self.market, other["run_id"])["matched"], 0)

    def test_receipt_mismatch_never_collected(self):
        run = self.market.start(self.prepare()["plan_id"], items=True)["run_id"]
        self.runtime.live.side_effect = [{"run_id": "wrong", "state": "complete", "results": []}]
        with self.assertRaisesRegex(ValueError, "Mismatched"):
            review_items(self.market, run)
        self.assertFalse((self.market.store / "runs" / run / "results.json").exists())

    def test_expired_or_changed_plan_never_submits(self):
        key = self.prepare()["plan_id"]
        with patch("time.time_ns", return_value=10**22), self.assertRaisesRegex(ValueError, "expired"):
            self.market.start(key, items=True)
        (self.market.store / "plans" / f"{key}.json").write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.market.start(key, items=True)
        self.runtime.live.assert_not_called()

    def test_timeout_keeps_receipt(self):
        key = self.prepare()["plan_id"]
        self.runtime.live.side_effect = [{"trade": "ready"}, TimeoutError("busy")]
        self.assertEqual(self.market.start(key, items=True)["state"], "unconfirmed")
        self.assertTrue(self.market.start(key, items=True)["repeated"])
        self.assertEqual(self.runtime.live.call_count, 2)
