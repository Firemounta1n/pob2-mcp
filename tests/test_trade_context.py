"""Foreign saved heroes and stale plans must never reach authenticated search."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from mcp.server.fastmcp.exceptions import ToolError
from test_upgrades import XML

from pob2_mcp.analysis import ReportBuild
from pob2_mcp.context import context_id
from pob2_mcp.files import sha
from pob2_mcp.market import Market
from pob2_mcp.runtime import Runtime
from pob2_mcp.server import create

TOKEN = "a" * 32
HERO = {
    "token": TOKEN,
    "trade": "ready",
    "build": "Fixture",
    "maxTradePages": 10,
    "lastLeague": "League",
}
BASE = {"source": "live", "group": 1, "token": TOKEN, "profile": "boss"}
JOBS = [{"slot": "Helmet", "weights": [{"stat": "Life", "weightMult": 1}]}]
FILTER = {"Helmet": {"category": "armour.helmet", "stats": {"explicit.stat_123": {"min": 1}}}}


class TradeContext(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.rt = Mock(root=self.root, version="0.28.1")
        self.market = Market(self.rt, store=self.root)
        self.snapshot = {"hero": HERO}

    async def test_saved_and_unspecified_are_rejected_before_bridge(self):
        server = create(self.rt, live=True, trade=True)
        for key, arg in [("filters", {"filters": FILTER}), ("weights", {"slots": ["Helmet"]})]:
            for params in [{}, {"build": {"source": "saved", "name": "Friend", "group": 1}}]:
                with self.assertRaises(ToolError):
                    await server.call_tool(
                        "pob_trade_" + key,
                        dict(
                            arg,
                            **params,
                            currency="div",
                            budget=1,
                            context_id="7" * 64,
                            weights={"Life": 1},
                        ),
                    )
        self.rt.live.assert_not_called()

    def test_revision_and_goal_are_required(self):
        key = context_id(ReportBuild(**BASE), sha(XML))
        self.market.source = Mock(return_value={"xml": XML.decode()})
        for difference in [
            {"token": "b" * 32},
            {"group": 2},
            {"profile": "mapping"},
            {"full_dps_groups": [1]},
            {"combat": {"enemyDistance": 30}},
        ]:
            with self.assertRaises(ValueError):
                self.market.prepare(
                    self.snapshot,
                    JOBS,
                    "div",
                    2,
                    report_build=ReportBuild(**{**BASE, **difference}),
                    expected_context=key,
                )
        self.rt.worker.assert_not_called()
        self.assertFalse((self.root / "plans").exists())

    def test_public_start_requires_plan_context(self):
        folder = self.root / "plans"
        folder.mkdir()
        for plan in [{}, {"contextId": "c" * 64}]:
            raw = json.dumps(plan).encode()
            (folder / (sha(raw) + ".json")).write_bytes(raw)
            with self.assertRaisesRegex(ValueError, "another context"):
                self.market.start(sha(raw), expected_context="b" * 64)
        self.rt.live.assert_not_called()

    @unittest.skipUnless(os.environ.get("POB2_TEST_HOME"), "Native PoB")
    async def test_native_bound_plan_uses_same_dps_without_submission(self):
        rt = Runtime(os.environ["POB2_TEST_HOME"])
        rt.root = self.root

        def detached(cmd=None):
            if cmd is None:
                return self.snapshot
            self.assertEqual(cmd, {"mode": "trade_export", "token": TOKEN})
            return {"xml": XML.decode()}

        with patch.object(rt, "live", side_effect=detached):
            s = create(rt, live=True, trade=True, profiles=True)
            _, ctx = await s.call_tool("pob_context", {"build": dict(BASE, full_dps_groups=[1])})
            args = {
                "build": dict(ctx["build"], token=TOKEN),
                "context_id": ctx["contextId"],
                "budget": 2,
                "currency": "div",
                "filters": FILTER,
                "weights": {"FullDPS": 1},
            }
            _, result = await s.call_tool("pob_trade_filters", args)
            self.assertFalse(result["submitted"])
            self.assertEqual(result["contextId"], ctx["contextId"])
            self.assertEqual(result["selection"], ctx["selection"])
            self.assertAlmostEqual(result["base"]["FullDPS"], ctx["metrics"]["FullDPS"])
            self.assertFalse((rt.root / "market/runs").exists())
