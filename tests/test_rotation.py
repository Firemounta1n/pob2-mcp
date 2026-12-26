"""Protocol tests with synthetic triggers, native activation gates and snapshots."""

import unittest
from unittest.mock import Mock

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError

from pob2_mcp.rotation import register_rotation
from pob2_mcp.server import READ

TOKEN = "a" * 32
BASE = {"source": "live", "token": TOKEN, "config": 1}
BUILD = {"build": {**BASE, "group": 1}, "mode": "burst"}
GEN = {"build": {**BASE, "group": 2}, "mode": "utility", "gain": {"FrenzyCharges": 3}}
GLORY = {"build": {**BASE, "group": 3}, "mode": "dps"}


class RotationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.api = FastMCP("rotation")
        self.rt = Mock(version="0.28.1")
        self.rt.live.return_value = {"xml": '<PathOfBuilding2><Build level="40"/></PathOfBuilding2>'}
        self.rt.worker.side_effect = self.worker
        register_rotation(self.api, self.rt, READ, character=False, live_export=True)

    def worker(self, payload, timeout):
        rows = []
        for q in payload["encounter"]:
            group = q["group"]
            facts = {"available": True, "consumes": [], "blocked": [], "requires": []}
            if group == 1:
                facts.update(
                    consumes={"FrenzyCharges": True},
                    requires={"FrenzyCharges": 1},
                    blocked={"FrenzyCharges": True},
                    blockedDuring={"FrenzyCharges": True},
                )
            if group in (3, 4):
                facts["glory"] = 50 if group == 3 else 100
            damage = 200 if q.get("combat", {}).get("conditionEmpowered") else 100
            rows.append(
                {
                    "selection": {"group": group, "config": q["config"], "weaponSet": 1},
                    "facts": facts,
                    "triggered": False,
                    "proxy": False,
                    "stats": {
                        "ShowBurst": True,
                        "AverageBurstDamage": damage,
                        "TotalDPS": damage * 4,
                        "Time": 0.25,
                        "Duration": 1,
                        "ManaCost": 1,
                        "LifeCost": 0,
                        "LifeUnreserved": 500,
                        "ManaUnreserved": 500,
                        "LifeRegenRecovery": 0,
                        "ManaRegenRecovery": 0,
                        "RemovableFrenzyCharges": 3,
                        "FrenzyChargesMax": 4,
                        "FrenzyChargesMin": 1,
                        "FrenzyChargesDuration": 2,
                    },
                }
            )
        return {"rows": rows}

    async def report(self, opening, actions=None, **args):
        _, data = await self.api.call_tool(
            "pob_simulate_rotation",
            {
                "actions": actions or {"gen": GEN, "burst": BUILD},
                "seconds": 3,
                "rotations": [{"name": "test", "opening": opening}],
                **args,
            },
        )
        return data

    async def test_native_activation_gate_and_one_export(self):
        report = await self.report(["gen", "burst", "burst"])
        self.assertEqual(self.rt.live.call_count, 1)
        self.assertEqual(report["pools"]["FrenzyCharges"]["cap"], 3)
        row = report["rows"][0]
        self.assertEqual(row["completed"], {"gen": 1, "burst": 1})
        self.assertEqual(row["blocked"][0]["reason"], "FrenzyCharges")
        self.assertEqual(row["mana"], 498)
        self.assertNotIn(TOKEN, str(report))
        self.assertEqual((await self.report(["gen", {"wait": 2}, "burst"]))["rows"][0]["damage"], 0)
        with self.assertRaises(ToolError):
            await self.report(["burst"], {"burst": {**BUILD, "gain": {"FrenzyCharges": 1}}})

    async def test_glory_is_separate_and_cannot_recharge_while_active(self):
        producer = {**GEN, "gain": {"Glory3": 50, "Glory4": 50}}
        other = {**GLORY, "build": {**BASE, "group": 4}}
        data = await self.report(
            ["gen", "disk", "gen", "disk"], {"gen": producer, "disk": GLORY, "other": other}
        )
        row = data["rows"][0]
        self.assertEqual(row["counters"], {"Glory3": 0, "Glory4": 100})
        self.assertEqual(row["completed"]["disk"], 1)
        self.assertEqual(row["blocked"][0]["reason"], "Glory3")
        self.assertAlmostEqual(row["damage"], 400)
        data = await self.report(
            ["gen", "gen", "other"], {"gen": producer, "disk": GLORY, "other": other}
        )
        self.assertEqual(data["rows"][0]["blocked"][0]["reason"], "Glory4")
        data = await self.report(
            ["gen", {"wait": 16}, "disk"], {"gen": producer, "disk": GLORY, "other": other}, seconds=18
        )
        self.assertEqual(data["rows"][0]["blocked"][0]["reason"], "Glory3")

    async def test_counters_choose_a_fresh_snapshot_without_double_spending(self):
        gen = {**GEN, "gain": {"FrenzyCharges": 3, "Cry": 1}}
        burst = {
            **BUILD,
            "disabled_groups": [7],
            "conditions": [
                {
                    "when": {"Cry": 1},
                    "spend": {"Cry": 1},
                    "combat": {"conditionEmpowered": True},
                    "disabled_groups": [],
                }
            ],
        }
        report = await self.report(
            ["gen", "burst", "normal", "burst"],
            {"gen": gen, "normal": GEN, "burst": burst},
            pools={"Cry": {"cap": 1}},
        )
        self.assertEqual(report["distinctCalculations"], 3)
        q = self.rt.worker.call_args.args[0]["encounter"]
        self.assertEqual(q[1]["disabledGroups"], [7])
        self.assertNotIn("disabledGroups", q[2])
        self.assertEqual(report["rows"][0]["damage"], 300)

    async def test_preflight_incomplete_batch_and_safety(self):
        with self.assertRaises(ToolError):
            await self.report(["bad"])
        with self.assertRaises(ToolError):
            await self.report(
                ["gen"],
                {"gen": GEN, "burst": {**BUILD, "build": {**BASE, "token": "b" * 32, "group": 1}}},
            )
        with self.assertRaises(ToolError):
            await self.report(["gen"], checkpoints=[5])
        self.rt.live.assert_not_called()
        with self.assertRaises(ToolError):
            await self.report(["gen"], pools={"FrenzyCharges": {"cap": 99}})
        self.rt.worker.side_effect = lambda *a, **kw: {"rows": []}
        with self.assertRaises(ToolError):
            await self.report(["gen"])

    async def test_cannot_use_rules_to_bypass_charge_and_player_skill_checks(self):
        with self.assertRaisesRegex(ToolError, "blocked by its source"):
            await self.report(
                ["gen", "burst"],
                triggers={
                    "hidden": {
                        "event": "during",
                        "source": "burst",
                        "attempts": 2,
                        "gain": {"FrenzyCharges": 1},
                    }
                },
            )
        fake = {**GEN, "secondary": True}
        with self.assertRaisesRegex(ToolError, "triggerable"):
            await self.report(
                ["burst"],
                {"side": fake, "burst": BUILD},
                triggers={"wrong": {"event": "finish", "source": "burst", "effect": "side"}},
            )
        with self.assertRaisesRegex(ToolError, "manually"):
            await self.report(
                ["side"],
                {"side": fake},
                triggers={"wrong": {"event": "at", "times": [0], "effect": "side"}},
            )

    async def test_glory_recharge_follows_extended_duration(self):
        _, report = await self.api.call_tool(
            "pob_simulate_rotation",
            {
                "seconds": 3,
                "actions": {"disk": GLORY},
                "triggers": {
                    "longer": {
                        "event": "at",
                        "times": [0.5],
                        "extend": {"target": "disk", "fraction": 1, "max_extra": 1},
                    },
                    "refill": {"event": "at", "times": [1.5, 2.4], "gain": {"Glory3": 10}},
                },
                "rotations": [{"name": "extended", "opening": ["disk"], "initial": {"Glory3": 50}}],
            },
        )
        self.assertEqual(report["rows"][0]["counters"]["Glory3"], 10)
        self.assertAlmostEqual(report["rows"][0]["damage"], 800)

    async def test_delayed_gain_respects_active_charge_lock(self):
        x = await self.report(
            ["gen", "burst", "burst"],
            triggers={
                "delayed": {
                    "event": "finish",
                    "source": "gen",
                    "delay": 0.125,
                    "gain": {"FrenzyCharges": 3},
                }
            },
        )
        row = x["rows"][0]
        self.assertEqual(row["completed"]["burst"], 1)
        self.assertEqual(row["blocked"][0]["reason"], "FrenzyCharges")
        self.assertTrue(any(t["type"] == "gain_blocked" for t in row["timeline"]))
