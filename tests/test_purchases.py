"""Bounded search, replay and price checks. No external market or live account."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mcp.server.fastmcp.exceptions import ToolError
from test_links import XML

from pob2_mcp.files import sha
from pob2_mcp.purchases import Option, packages
from pob2_mcp.runtime import Runtime
from pob2_mcp.server import create

BASE = {"source": "saved", "name": "Example", "config": 2, "sha256": sha(XML)}
RAPID = {"op": "skill", "group": 1, "gem": 2, "name": "Rapid Casting I"}
HELM = {
    "op": "equip",
    "slot": "Helmet",
    "text": "Rarity: RARE\nTest Cap\nSoldier Greathelm\nItem Level: 80\nImplicits: 0\n+50 to maximum Life",
}
OPTIONS = [
    {"key": "gem", "cost": 0.1, "changes": [RAPID]},
    {"key": "helm", "cost": 0.2, "changes": [HELM]},
]
ARGS = {"goals": [{"build": BASE}], "options": OPTIONS, "budget": 0.3, "currency": "div"}


class Purchases(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        (home / "manifest.xml").write_text('<PoBVersion><Version number="0.28.1"/></PoBVersion>')
        self.runtime = Runtime(home)
        self.runtime.main.parent.mkdir()
        self.runtime.main.write_bytes(b"-- test")
        self.runtime.builds.mkdir()
        (self.runtime.builds / "Example.xml").write_bytes(XML)
        self.s = create(self.runtime)

    def test_exact_cost_and_conflicts(self):
        opts = [Option(**row) for row in OPTIONS]
        self.assertEqual(len(packages(opts, 0.3, 2)), 3)
        self.assertEqual(len(packages(opts, 0.29, 2)), 2)
        with self.assertRaisesRegex(ValueError, "unique key"):
            packages(opts * 2, 1, 1)
        opts.append(Option(key="other", cost=0.1, changes=[dict(RAPID, name="Rapid Casting II")]))
        self.assertEqual(len(packages(opts, 0.3, 2)), 5)

    async def test_validation_before_worker(self):
        with patch.object(self.runtime, "worker") as worker:
            for kw in [
                {"goals": [{"build": BASE}, {"build": dict(BASE, name="Other")}]},
                {"goals": [{"build": {"source": "live", "token": "a" * 32}}]},
                {"options": [dict(OPTIONS[0], changes=[dict(RAPID, gem=1)])]},
                {"options": [dict(OPTIONS[0], cost=-1)]},
                {
                    "options": [
                        dict(OPTIONS[1], key=str(i), changes=[dict(HELM, slot=str(i))])
                        for i in range(6)
                    ],
                    "budget": 10,
                },
                {"currency": "bad"},
            ]:
                with self.subTest(kw=kw), self.assertRaises(ToolError):
                    await self.s.call_tool("pob_plan_upgrades", dict(ARGS, **kw))
            for kw in [
                {"sockets": [2, 2]},
                {"candidates": ["a", "a"]},
                {"candidates": ["a"], "exclude": ["a"]},
                {"minimum": {"Life": 10}, "maximum": {"Life": 9}},
                {"max_trials": 3001},
            ]:
                with self.subTest(kw=kw), self.assertRaises(ToolError):
                    await self.s.call_tool(
                        "pob_optimize_links", dict(build=BASE, metrics=["Life"], **kw)
                    )
            worker.assert_not_called()

    async def test_no_affordable_or_incomplete_winner(self):
        with patch.object(self.runtime, "worker", side_effect=TimeoutError) as worker:
            _, out = await self.s.call_tool("pob_plan_upgrades", dict(ARGS, budget=0))
            self.assertEqual(out["decision"], "keep")
            worker.assert_not_called()
            _, out = await self.s.call_tool("pob_plan_upgrades", ARGS)
            self.assertTrue(out["truncated"])
            self.assertEqual(out["decision"], "incomplete")
            self.assertEqual(out["rows"], [])

    @unittest.skipUnless(os.environ.get("POB2_TEST_HOME"), "Set POB2_TEST_HOME for real PoB reports")
    async def test_native_bundle_and_incompatible_gem(self):
        runtime = Runtime(os.environ["POB2_TEST_HOME"], self.runtime.builds)
        server = create(runtime)
        options = [
            *OPTIONS,
            {"key": "bad", "cost": 0, "changes": [dict(RAPID, name="Close Combat II")]},
        ]
        _, result = await server.call_tool("pob_plan_upgrades", dict(ARGS, options=options))
        self.assertEqual(result["checked"], 5)
        self.assertEqual(len(result["rejected"]), 2)
        self.assertTrue(all("bad" in row["keys"] for row in result["rejected"]))
        combined = next(r for r in result["rows"] if r["keys"] == ["gem", "helm"])
        self.assertEqual(combined["left"], 0)
        self.assertEqual(result["decision"], "upgrade")
        self.assertTrue(result["frontier"])
        self.assertGreater(combined["goals"][0]["delta"]["TotalDPS"], 0)
        self.assertEqual((self.runtime.builds / "Example.xml").read_bytes(), XML)
