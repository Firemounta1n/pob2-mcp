"""One frozen build from trade screening through native rotation replay."""

import os
import unittest
from unittest.mock import patch

import test_trade_optimizer as fixtures
from mcp.server.fastmcp.exceptions import ToolError
from test_trade_cache import HERO, offer
from test_trade_screen import SELECT, XML, ring

from pob2_mcp.runtime import Runtime

BASE = fixtures.BASE
SPEC = {
    "seconds": 2,
    "actions": {"cast": {"mode": "hit", "build": BASE}},
    "rotations": [{"name": "Two casts", "opening": ["cast", "cast"]}],
}


class TradeRotationTests(unittest.IsolatedAsyncioTestCase):
    setUp = fixtures.TradeOptimizer.setUp
    bridge = fixtures.TradeOptimizer.bridge
    report = fixtures.TradeOptimizer.report
    save = fixtures.TradeOptimizer.save

    def fake(self, request, timeout):
        if "encounter" not in request:
            return fixtures.TradeOptimizer.fake(self, request, timeout)
        self.assertEqual(request["xml"], self.source)
        self.assertTrue(request["tradeFinal"])
        group = request.get("rotationBundle", [])
        # The static winner is two items. The second slows the second cast
        # past the window, while a helmet alone completes two improved hits.
        settings = []
        for q in request["encounter"]:
            stats = fixtures.TradeOptimizer.fake(
                self,
                {
                    "xml": self.source,
                    "analysis": {"modeName": "purchases"},
                    "tradeFinal": True,
                    "bundles": [],
                },
                timeout,
            )["rows"][0]["stats"]
            stats.update(
                AverageDamage=100 + 20 * len(group),
                Time=1.2 if any(x["slot"] == "Boots" for x in group) else 0.8,
                ManaCost=0,
                LifeCost=0,
                ManaRegenRecovery=0,
                LifeRegenRecovery=0,
                LifeUnreserved=100,
                ManaUnreserved=50,
            )
            settings.append(
                {
                    "stats": stats,
                    "facts": {"available": True},
                    "selection": {"group": 1, "weaponSet": 1, "config": 1, "skill": "Spark"},
                    "proxy": False,
                    "triggered": False,
                    "grantedSkills": [],
                    "issues": [],
                    "applied": [2],
                    "nodes": {},
                }
            )
        return {"rows": settings}

    def receipts(self, **kwargs):
        return [self.save({"Helmet": [offer(1)], "Boots": [offer(2)]}, **kwargs)]

    async def test_real_clock_changes_ranking_and_frontier(self):
        with patch.object(self.rt, "worker", side_effect=self.fake):
            r = await self.report(self.receipts(), rotation=SPEC)
        self.assertEqual(r["rotation"]["checked"], 3)
        self.assertEqual(r["rotation"]["baseline"][0]["damage"], 200)
        losers = r["rotation"]["belowFloor"]
        self.assertEqual(len(losers), 2)
        for result in losers:
            trial = result["rotation"][0]
            self.assertLess(trial["gainPercent"], 0)
            self.assertEqual(trial["gainPercent"], trial["timing"]["scores"]["strikeDamage"])
            self.assertTrue(trial["timing"]["windows"])
        self.assertEqual(r["scoreBasis"], "rotation")
        self.assertEqual(r["decision"], "upgrade")
        self.assertEqual(len(r["rows"]), 1)
        self.assertEqual(r["rows"][0]["offers"][0]["slot"], "Helmet")
        self.assertAlmostEqual(r["rows"][0]["staticScorePercent"], 10)
        self.assertAlmostEqual(r["rows"][0]["scorePercent"], 20)
        self.assertAlmostEqual(r["frontier"][0]["scorePercent"], 20)
        self.assertEqual(self.reads, [1])
        self.assertNotIn(HERO["token"], str(r))

    async def test_stale_and_truncated_remain_visible(self):
        with patch.object(self.rt, "worker", side_effect=self.fake):
            r = await self.report(
                self.receipts(token="a" * 32), rotation={**SPEC, "limit": 1}, allow_stale=True
            )
        self.assertTrue(r["truncated"])
        self.assertEqual(len(r["rotation"]["untested"]), 2)
        self.assertEqual(r["decision"], "replay_only")
        self.assertEqual(r["simulatedDecision"], "no_verified_package")
        self.assertFalse(r["frontier"])

    async def test_seeded_replay_scores_means_and_keeps_source_private(self):
        rotation = {
            **SPEC,
            "trials": 32,
            "seed": 923,
            "triggers": {"proc": {"event": "finish", "source": "cast", "chance": 0.4, "life_gain": 10}},
            "rotations": [
                {"name": "Normal", "weight": 2, "opening": ["cast", "cast"]},
                {"name": "Short", "weight": 1, "opening": ["cast"]},
            ],
        }
        with patch.object(self.rt, "worker", side_effect=self.fake):
            report = await self.report(self.receipts(), rotation=rotation)
        first = report["rows"][0]
        self.assertAlmostEqual(first["scorePercent"], 20)
        for result, baseline in zip(first["rotation"], report["rotation"]["baseline"], strict=True):
            self.assertEqual(result["distribution"]["meanProcs"], baseline["distribution"]["meanProcs"])
            self.assertEqual(result["damage"], result["distribution"]["meanDamage"])
        self.assertNotIn(HERO["token"], str(report))

    async def test_revision_and_bad_steps_rejected_before_export(self):
        bad = {**SPEC, "actions": {"cast": {"mode": "hit", "build": {**BASE, "token": "b" * 32}}}}
        with self.assertRaises(ToolError):
            await self.report(self.receipts(), rotation=bad)
        with self.assertRaises(ToolError):
            await self.report(
                self.receipts(), rotation={**SPEC, "rotations": [{"name": "test", "loop": ["bad"]}]}
            )
        self.assertFalse(self.reads)

    async def test_no_static_winner_after_timeout_or_partial_batch(self):
        def slow(request, timeout):
            if request.get("rotationBundle"):
                raise TimeoutError
            return self.fake(request, timeout)

        with patch.object(self.rt, "worker", side_effect=slow):
            r = await self.report(self.receipts(), rotation=SPEC)
        self.assertTrue(r["truncated"])
        self.assertEqual(r["decision"], "incomplete")
        self.assertFalse(r["rows"] or r["frontier"])

    async def test_ability_loss_and_cost_rejected_in_any_action(self):
        for fault in ("mana", "grant", "support", "group", "native"):

            def broken(request, timeout, fault=fault):
                x = self.fake(request, timeout)
                if request.get("rotationBundle"):
                    row = x["rows"][0]
                    if fault == "mana":
                        row["stats"]["ManaCost"] = 101
                    if fault == "support":
                        row["applied"] = []
                    if fault == "group":
                        row["selection"]["group"] = 2
                    if fault == "native":
                        return {"error": "lost_trade_group"}
                elif fault == "grant" and request.get("encounter"):
                    x["rows"][0]["grantedSkills"] = ["Helmet / Skill"]
                return x

            with self.subTest(fault=fault), patch.object(self.rt, "worker", side_effect=broken):
                r = await self.report(self.receipts(), rotation=SPEC)
                self.assertEqual(r["decision"], "no_verified_package")
                self.assertEqual(len(r["rejected"]), 3)

    @unittest.skipUnless(os.environ.get("POB2_TEST_HOME"), "Native PoB")
    async def test_native_moved_and_lost_groups_checked_for_every_button(self):
        worker = Runtime(os.environ["POB2_TEST_HOME"]).worker
        setup = {"modeName": "rotation", "config": 2, "group": 2, "skill": "Spark"}
        request = {
            "name": "Reference",
            "xml": XML,
            "tradeFinal": True,
            "encounter": [setup, dict(setup, combat={"momentumDamage": True})],
            "rotationBundle": [{"op": "equip", "slot": "Weapon 1", "text": fixtures.WAND["raw"]}],
        }
        rows = worker(request, timeout=30)["rows"]
        self.assertEqual(len(rows), 2)
        for r in rows:
            self.assertEqual(r["selection"]["group"], 2)
            self.assertEqual(r["facts"]["group"], 2)
            self.assertEqual(r["resolvedGroup"], 1)
            self.assertEqual(r["selection"]["skill"], "Spark")
        for q in (dict(setup, disabledGroups=[1]), dict(setup, group=1, skill="Chaos Bolt")):
            request["encounter"] = [setup, q]
            self.assertEqual(worker(request, timeout=30)["error"], "lost_trade_group")

    @unittest.skipUnless(os.environ.get("POB2_TEST_HOME"), "Native PoB")
    async def test_native_gear_covers_full_activation_with_borrowed_set(self):
        self.rt.worker = Runtime(os.environ["POB2_TEST_HOME"]).worker
        self.source = XML
        item = ring(80) + "\n25% increased Lightning Damage"
        run = self.save({"Ring 1": [offer(1, raw=item)]})
        build = {**BASE, **SELECT}
        spec = {**SPEC, "seconds": 4, "actions": {"cast": {"mode": "hit", "build": build}}}
        report = await self.report([run], rotation=spec, goals=[{"build": build, "metric": "Life"}])
        self.assertEqual(report["decision"], "upgrade", str(report.get("rejected")))
        self.assertEqual(self.reads, [1])
        self.assertEqual(report["rotation"]["selection"][0]["weaponSet"], 2)
        trial = report["rows"][0]["rotation"][0]
        self.assertEqual(trial["completed"], {"cast": 2})
        ref = self.rt.worker(
            {
                "name": "Reference",
                "xml": XML,
                "analysis": {"modeName": "purchases", **SELECT},
                "bundles": [[{"op": "equip", "slot": "Ring 1", "text": item}]],
            },
            timeout=30,
        )
        self.assertAlmostEqual(trial["damage"], 2 * ref["rows"][1]["stats"]["AverageDamage"])
