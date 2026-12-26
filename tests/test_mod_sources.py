"""Modifier provenance, native gate checks and independent detached marginal probes."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from test_combat_inputs import XML
from test_upgrades import XML as EQUIPMENT
from test_weapon_native import XML as RANGER

from pob2_mcp.files import sha
from pob2_mcp.mod_sources import register_mod_sources
from pob2_mcp.runtime import Runtime
from pob2_mcp.server import READ

TOKEN = "a" * 32


class SourceProtocol(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.api = FastMCP("modifiers")
        self.rt = Mock(version="0.28.1")
        self.rt.live.return_value = {"xml": XML.decode()}
        register_mod_sources(self.api, self.rt, READ, character=False, live_export=True)
        self.args = {
            "build": {"source": "live", "token": TOKEN, "group": 1},
            "metrics": ["TotalDPS", "Missing"],
            "probes": [{"stat": "Damage", "kind": "INC", "value": 10}],
        }

    async def test_one_export_and_no_identity_leak(self):
        self.rt.worker.return_value = {
            "rows": [
                {"selection": {"group": 1}, "stats": {"TotalDPS": 100}, "limits": {}},
                {"selection": {"group": 1}, "stats": {"TotalDPS": 125}, "limits": {}},
            ]
        }
        _, r = await self.api.call_tool("pob_modifier_sources", self.args)
        self.rt.live.assert_called_once_with({"mode": "trade_export", "token": TOKEN})
        self.assertNotIn(TOKEN, str(r))
        self.assertNotIn(TOKEN, str(self.rt.worker.call_args))
        batch = self.rt.worker.call_args.args[0]["encounter"]
        self.assertEqual(len(batch), 2)
        self.assertNotIn("probe", batch[0])
        self.assertEqual(r["snapshotSha256"], sha(XML))
        self.assertEqual(r["probes"][0]["percent"], {"TotalDPS": 25})
        self.assertEqual(r["probes"][0]["missing"], ["Missing"])

    async def test_bad_probes_are_rejected_before_export(self):
        for args in [
            {"stat": None},
            {"stat": "^Life$"},
            {"scope": "code"},
            {"measure_nodes": True, "limit": 21},
            {"metrics": ["Life", "Life"]},
            {"probes": [{"stat": "SkillData", "kind": "BASE", "value": 10}]},
            {"probes": [{"stat": "Life", "kind": "LIST", "value": 1}]},
            {"probes": [{"stat": "Life", "kind": "INC", "value": float("inf")}]},
            {"probes": [{"stat": "PowerChargesMax", "kind": "BASE", "value": 0.4}]},
            {"probes": [{"stat": "Life", "kind": "INC", "value": 5, "flags": ["Aura"]}]},
        ]:
            with self.assertRaises(ToolError):
                await self.api.call_tool("pob_modifier_sources", dict(self.args, **args))
        self.rt.live.assert_not_called()
        self.rt.worker.assert_not_called()

    async def test_failure_does_not_return_partial_output(self):
        for rows in [
            [],
            [{}, {"error": "unknown"}],
            [{"selection": {"group": 1}}, {"selection": {"group": 2}}],
        ]:
            self.rt.worker.return_value = {"rows": rows}
            with self.assertRaises(ToolError):
                await self.api.call_tool("pob_modifier_sources", self.args)


@unittest.skipUnless(os.environ.get("POB2_TEST_HOME"), "Set POB2_TEST_HOME for real PoB reports")
class NativeSources(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "Example.xml"
        self.rt = Runtime(os.environ["POB2_TEST_HOME"], self.path.parent)
        self.api = FastMCP("modifiers")
        register_mod_sources(self.api, self.rt, READ, character=False, live_export=False)

    async def report(self, xml=XML, *, selection=None, **args):
        self.path.write_bytes(xml)
        build = {"name": "Example", "source": "saved", "sha256": sha(xml)}
        build.update(selection if selection is not None else {"group": 1, "config": 2})
        _, r = await self.api.call_tool("pob_modifier_sources", {"build": build, **args})
        self.assertEqual(self.path.read_bytes(), xml)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
        return r

    async def test_conditions_aggregate_and_identical_main_against_direct_bonus(self):
        d = await self.report(
            metrics=["AverageDamage", "NoSuchMetric"],
            probes=[
                {"stat": "Damage", "kind": "INC", "value": 10, "flags": [flag]}
                for flag in ["Spell", "Attack"]
            ],
        )
        self.assertEqual(d["selection"]["skill"], "Spark")
        self.assertEqual(d["combined"]["INC"], 100)
        asleep = next(r for r in d["rows"] if r["source"].get("name") == "Momentum")
        self.assertFalse(asleep["matched"])
        self.assertFalse(asleep["conditions"][0]["value"])
        self.assertEqual(d["missing"], ["NoSuchMetric"])
        spell, attack = d["probes"]
        self.assertGreater(spell["delta"]["AverageDamage"], 0)
        self.assertEqual(attack["delta"]["AverageDamage"], 0)
        control = await self.report(
            XML.replace(b"100% increased Spell", b"110% increased Spell"), metrics=["AverageDamage"]
        )
        self.assertAlmostEqual(spell["stats"]["AverageDamage"], control["stats"]["AverageDamage"])
        moved = await self.report(
            selection={"group": 1, "config": 2, "combat": {"momentumDamage": True}}, query="momentum"
        )
        self.assertEqual(moved["total"], 1)
        self.assertTrue(moved["rows"][0]["matched"])
        self.assertTrue(moved["rows"][0]["conditions"][0]["value"])
        self.assertAlmostEqual(moved["combined"]["MORE"], 1 + moved["rows"][0]["value"] / 100)
        self.assertEqual(moved["combined"]["INC"], 100)

    async def test_discovery_equipment_and_resistance_cap(self):
        gear = EQUIPMENT.replace(
            b"+50 to maximum Life", b"+50 to maximum Life\n+190% to Fire Resistance"
        )
        discovery = await self.report(
            gear, selection={}, stat=None, query="fire", scope="player", limit=1
        )
        self.assertGreater(discovery["total"], 1)
        self.assertEqual(len(discovery["rows"]), 1)
        self.assertIn("Fire", discovery["rows"][0]["stat"])
        r = await self.report(
            gear,
            selection={},
            scope="player",
            stat="FireResist",
            query="helmet",
            metrics=["FireResist", "FireResistTotal"],
            probes=[{"stat": "FireResist", "kind": "BASE", "value": 10}],
        )
        self.assertEqual(r["rows"][0]["source"]["id"], 1)
        self.assertEqual(r["rows"][0]["source"]["slot"], "Helmet")
        self.assertGreater(r["limits"]["FireResist"]["over"], 0)
        self.assertEqual(r["probes"][0]["delta"], {"FireResist": 0, "FireResistTotal": 10})

    async def test_passive_loss_against_power_calculator(self):
        if self.rt.version in ("0.26.0", "0.27.0"):
            self.skipTest("Fixture requires 0.28.1")
        d = self.rt.worker(
            {
                "xml": RANGER,
                "name": "Example",
                "analysis": {
                    "modeName": "weapon_scan",
                    "weapon_set": 1,
                    "metrics": ["Evasion"],
                    "distance": 2,
                    "refunds": 1,
                },
            }
        )
        paths = d["common"]["add"]
        first = next(r for r in paths["rows"] if r["points"] == 1 and r["delta"]["Evasion"] > 0)
        tree = (
            f'<Tree activeSpec="1"><Spec nodes="{first["id"]}" classInternalId="2" '
            f'ascendClassId="0" treeVersion="{paths["hero"]["treeVersion"]}"/></Tree>'
        )
        xml = RANGER.replace("</PathOfBuilding2>", tree + "</PathOfBuilding2>").encode()
        r = await self.report(
            xml,
            selection={"weapon_set": 1},
            scope="player",
            stat="Evasion",
            measure_nodes=True,
            metrics=["Evasion"],
            query="tree",
        )
        self.assertEqual(r["rows"][0]["source"]["id"], first["id"])
        self.assertEqual(len(r["passives"]["removals"]), 1)
        loss = r["passives"]["removals"][0]
        self.assertEqual(loss["node"], first["id"])
        self.assertAlmostEqual(loss["delta"]["Evasion"], -first["delta"]["Evasion"])
