"""Counts come from the player. Per-action values come from one detached snapshot."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mcp.server.fastmcp.exceptions import ToolError
from test_combat_inputs import XML

from pob2_mcp.files import sha
from pob2_mcp.runtime import Runtime
from pob2_mcp.server import create

BASE = {"source": "saved", "name": "Example", "sha256": sha(XML), "config": 2, "group": 1}
HIT = {"build": BASE, "mode": "hit", "paid_uses": 0, "events": 5}
MORE = dict(HIT, build=dict(BASE, combat={"momentumDamage": True}))
BURST = {"build": BASE, "mode": "burst", "paid_uses": 1, "events": 1}
DISK = {"build": dict(BASE, group=2), "mode": "dps", "paid_uses": 1, "active_seconds": 2}


def phase(*actions, seconds=4, recovery=1):
    return {"name": "test", "actions": list(actions), "seconds": seconds, "recovery_from": recovery}


def result(group=1, config=2, **stats):
    return {"selection": {"group": group, "config": config}, "stats": stats}


class Encounter(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        (home / "manifest.xml").write_text('<PoBVersion><Version number="0.28.1"/></PoBVersion>')
        self.runtime = Runtime(home)
        self.runtime.builds.mkdir()
        self.path = self.runtime.builds / "Example.xml"
        self.path.write_bytes(XML)
        self.server = create(self.runtime)

    async def report(self, *phases, server=None):
        _, out = await (server or self.server).call_tool("pob_encounter", {"phases": list(phases)})
        return out

    async def test_one_export_one_worker_and_recovery_only_once(self):
        server = create(self.runtime, live=True, trade=True)

        def live(a):
            return dict(a, build={"source": "live", "token": "a" * 32, "group": a["build"]["group"]})

        rows = [
            result(
                AverageBurstDamage=1000,
                ShowBurst=True,
                AverageBurstHits=30,
                LifeCost=421,
                LifePerSecondCost=3952,
                ManaCost=0,
                LifeRegenRecovery=-10,
                LifeDegen=10,
                NetManaRegen=0,
                ManaRegenRecovery=25,
                LifeLeechRateTotal=800,
            ),
            result(
                2,
                TotalDPS=150,
                LifeHasCost=False,
                ManaCost=80,
                ManaRegenRecovery=12,
                NetLifeRegen=20,
                LifeRegenRecovery=40,
            ),
        ]
        with (
            patch.object(self.runtime, "live", return_value={"xml": XML.decode()}) as export,
            patch.object(self.runtime, "worker", return_value={"rows": rows}) as worker,
        ):
            out = await self.report(
                phase(live(BURST), live(DISK)), phase(live(DISK), seconds=2), server=server
            )
            export.assert_called_once_with({"mode": "trade_export", "token": "a" * 32})
            worker.assert_called_once()
            self.assertEqual(len(worker.call_args.args[0]["encounter"]), 2)
            self.assertNotIn("token", str(out))
        self.assertEqual(out["evidence"], "assumed")
        self.assertEqual(out["damage"], 1600)
        self.assertEqual(out["averageDps"], 1600 / 6)
        self.assertEqual(out["resources"]["Life"]["upfront"], 421)
        self.assertEqual(out["resources"]["Life"]["balance"], -421)
        self.assertEqual(out["resources"]["Mana"]["extraRecoveryPerSecond"], 136 / 6)
        self.assertEqual(out["phases"][0]["actions"][1]["contactPercent"], 50)

    async def test_hit_rate_distinct_from_applications_and_missing_cost(self):
        rows = [result(AverageDamage=70, AverageHit=100, SkillTriggerRate=0, Speed=3.0)]
        with patch.object(self.runtime, "worker", return_value={"rows": rows}):
            out = await self.report(phase(HIT), phase(dict(HIT, paid_uses=1)))
        self.assertEqual(out["damage"], 700)
        self.assertEqual(out["phases"][0]["actions"][0]["eventsPerSecond"], 1.25)
        self.assertEqual(out["phases"][0]["resources"]["Life"]["upfront"], 0)
        self.assertIsNone(out["resources"]["Life"]["upfront"])
        self.assertIsNone(out["resources"]["Mana"]["balance"])
        self.assertTrue(out["phases"][0]["actions"][0]["warnings"])

    async def test_invalid_inputs_never_run(self):
        with patch.object(self.runtime, "worker") as worker:
            for entry in [
                phase(dict(HIT, events=-1)),
                phase(dict(HIT, events=True)),
                phase(dict(HIT, active_seconds=1)),
                phase(dict(DISK, active_seconds=10)),
                phase(HIT, recovery=2),
                phase(HIT, seconds=0),
                phase(dict(HIT, mode="utility")),
                phase(dict(HIT, build=dict(BASE, sha256="0" * 64))),
                phase(HIT, dict(DISK, build=dict(BASE, name="Other"))),
                phase(dict(HIT, build={"source": "live", "token": "a" * 32, "group": 1})),
            ]:
                with self.subTest(entry=entry), self.assertRaises(ToolError):
                    await self.report(entry)
            with self.assertRaises(ToolError):
                await self.report(*([phase(HIT, DISK, BURST)] * 6))
            worker.assert_not_called()

    async def test_refuse_duplicate_group_wrong_metric_and_partial_results(self):
        for case, response in [
            (phase(HIT, HIT), {"rows": [result(AverageDamage=8)]}),
            (phase(HIT, DISK), {"rows": [result(AverageDamage=8), result(2, 3, TotalDPS=10)]}),
            (phase(BURST), {"rows": [result(AverageBurstDamage=8, ShowBurst=False)]}),
            (phase(HIT), {"rows": [result(AverageDamage=float("inf"))]}),
            (phase(HIT), {"rows": [result()]}),
            (phase(HIT), {"error": "bad_config"}),
            (phase(HIT, DISK), {"rows": [result(AverageDamage=8)]}),
        ]:
            with (
                patch.object(self.runtime, "worker", return_value=response),
                self.assertRaises(ToolError),
            ):
                await self.report(case)

    @unittest.skipUnless(os.environ.get("POB2_TEST_HOME"), "Set POB2_TEST_HOME for real PoB reports")
    async def test_native_frozen_windows_match_standalone(self):
        rt = Runtime(os.environ["POB2_TEST_HOME"], self.runtime.builds)
        s = create(rt)
        out = await self.report(phase(MORE), phase(HIT, seconds=1), phase(MORE), server=s)
        self.assertEqual(out["distinctCalculations"], 2)
        metrics = ["AverageDamage"]
        counts = []
        for a in [MORE, HIT]:
            _, check = await s.call_tool(
                "pob_test_changes",
                {
                    "build": a["build"],
                    "metrics": metrics,
                    "variants": [[{"op": "skill", "group": 1, "gem": 2, "name": "Rapid Casting I"}]],
                },
            )
            counts.append(check["rows"][0]["stats"]["AverageDamage"])
        self.assertGreater(counts[0], counts[1])
        self.assertAlmostEqual(out["damage"], 5 * (counts[0] * 2 + counts[1]))
        self.assertEqual(self.path.read_bytes(), XML)
