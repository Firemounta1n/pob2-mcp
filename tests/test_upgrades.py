"""Game planner boundaries and native equipment/skill reports with synthetic inputs."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mcp.server.fastmcp.exceptions import ToolError

from pob2_mcp.analysis import ReportBuild, evaluate_report
from pob2_mcp.files import sha
from pob2_mcp.planner import list_plans, read_plan
from pob2_mcp.runtime import Runtime
from pob2_mcp.server import create

XML = b"""<PathOfBuilding2><Build level="95" targetVersion="0_1" viewMode="TREE" mainSocketGroup="1"/>
<Skills activeSkillSet="1"><SkillSet id="1"><Skill enabled="true" mainActiveSkill="1">
<Gem nameSpec="Spark" level="9" quality="0" enabled="true"/>
<Gem nameSpec="Pierce I" level="1" quality="0" enabled="true"/>
</Skill></SkillSet></Skills>
<Items activeItemSet="1"><Item id="1">
Rarity: RARE
Test Cap
Soldier Greathelm
Item Level: 80
Sockets: S
Rune: Greater Iron Rune
Implicits: 0
+50 to maximum Life
</Item>
<ItemSet id="1"><Slot name="Helmet" itemId="1"/></ItemSet></Items></PathOfBuilding2>"""

PLAN = {
    "author": "private",
    "link": "https://example.invalid",
    "description": "Never echo notes",
    "passives": [{"id": "test_id", "weapon_set": 3, "level_interval": [2, 100]}, "another_id"],
    "skills": [{"id": "Example", "additional_text": "unused", "support_skills": ["Support"]}],
}


class UpgradeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        (home / "manifest.xml").write_text('<PoBVersion><Version number="0.28.1"/></PoBVersion>')
        self.runtime = Runtime(home)
        self.runtime.main.parent.mkdir()
        self.runtime.main.write_bytes(b"-- test")
        self.runtime.builds.mkdir()
        self.saved = {"source": "saved", "name": "Base"}
        (self.runtime.builds / "Base.xml").write_bytes(XML)
        self.folder = home / "Plans"
        self.folder.mkdir()
        self.path = self.folder / "Цель 01.build"
        self.path.write_text(json.dumps(PLAN), encoding="utf-8-sig")

    def test_planner_boundary_and_normalization(self):
        plans = list_plans(self.folder, 1, 0)
        self.assertEqual(plans["total"], 1)
        data, info = read_plan(self.folder, self.path.name)
        self.assertEqual(plans["rows"][0], info)
        self.assertEqual(data["passives"][0]["weapon_set"], 3)
        self.assertEqual(data["passives"][1], {"id": "another_id"})
        self.assertEqual(data["skills"][0], {"id": "Example", "support_skills": [{"id": "Support"}]})
        self.assertEqual(set(data), {"passives", "skills"})
        for name in (
            "../plan.build",
            "D:plan.build",
            "..\\plan.build",
            "bad.xml",
            "CON.build",
            "x.build:stream",
        ):
            with self.subTest(name=name), self.assertRaises(ValueError):
                read_plan(self.folder, name)
        for doc in (
            {},
            {"skills": [None]},
            {"passives": [{"id": "a", "weapon_set": True}]},
            {"passives": [{"id": "a", "level_interval": [90, 15]}]},
            {"skills": [{"id": "A", "support_skills": ["x"] * 13}]},
            {"skills": ["v"] * 101},
        ):
            self.path.write_text(json.dumps(doc))
            with self.assertRaises(ValueError):
                read_plan(self.folder, self.path.name)
        self.path.write_bytes(b" " * (2097152 + 1))
        self.assertIn("error", list_plans(self.folder, 1, 0)["rows"][0])

    def test_exact_manual_hints_stay_separate(self):
        notes = [
            "Только III · вручную",
            "Только III · вручную · Сила +5",
            "I · Ловкость +5",
            "Интеллект +5",
            "Только III · вручную?",
            "Сила +5 или ловкость",
        ]
        entries = [{"id": str(i), "additional_text": t} for i, t in enumerate(notes)]
        entries.append({"id": "6", "weapon_set": 3, "additional_text": notes[0]})
        self.path.write_text(json.dumps({"passives": entries}))
        data, info = read_plan(self.folder, self.path.name)
        self.assertEqual(info["manualSet3Ids"], ["0", "1"])
        self.assertEqual(info["manualSet3Hints"], 2)
        self.assertNotIn("weapon_set", data["passives"][0])
        self.assertEqual(
            [v.get("manualAttribute") for v in data["passives"]],
            [None, "Strength", "Dexterity", "Intelligence", None, None, None],
        )

    async def test_opt_in_and_hash(self):
        plain = create(self.runtime)
        new_names = {"pob_support_gems", "pob_runes", "pob_full_dps", "pob_uniques"}
        catalog = {t.name: t for t in await plain.list_tools()}
        self.assertTrue(new_names <= set(catalog))
        self.assertNotIn("pob_compare_planner", catalog)
        self.assertNotIn("pob_planners", catalog)
        server = create(self.runtime, planner=self.folder)
        _, status = await server.call_tool("pob_status", {})
        self.assertTrue(status["reports"]["plannerEnabled"])
        for t in await server.list_tools():
            if t.name in status["reports"]["tools"]:
                self.assertTrue(t.annotations.readOnlyHint)
                self.assertFalse(t.annotations.openWorldHint)
        _, plans = await server.call_tool("pob_planners", {})
        args = {"build": self.saved, "filename": self.path.name, "sha256": plans["rows"][0]["sha256"]}
        with patch.object(self.runtime, "worker", return_value={"warnings": []}) as worker:
            _, out = await server.call_tool("pob_compare_planner", args)
            self.assertEqual(out["targetSource"], plans["rows"][0])
            self.assertNotIn("private", str(worker.call_args))
            self.path.write_bytes(b"{}")
            with self.assertRaisesRegex(ToolError, "changed"):
                await server.call_tool("pob_compare_planner", args)
            worker.assert_called_once()

    async def test_slot_limits_and_group_deduplication(self):
        server = create(self.runtime)
        for name, opts in [
            ("pob_support_gems", {"socket": 1, "metrics": ["Life"]}),
            ("pob_runes", {"socket": 0, "slot": "Helmet", "metrics": ["Life"]}),
            ("pob_runes", {"socket": 1, "slot": "Helmet", "metrics": []}),
            ("pob_full_dps", {"groups": [1, 1]}),
            ("pob_uniques", {"slot": "Helmet", "metrics": ["Life"], "limit": 1000}),
        ]:
            with self.subTest(name=name), self.assertRaises(ToolError):
                await server.call_tool(name, {"build": self.saved, **opts})


@unittest.skipUnless(os.environ.get("POB2_TEST_HOME"), "Set POB2_TEST_HOME for real PoB reports")
class NativeUpgrades(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.runtime = Runtime(os.environ["POB2_TEST_HOME"], self.root)
        self.path = self.root / "Example.xml"
        self.path.write_bytes(XML)
        self.build = ReportBuild(source="saved", name="Example", sha256=sha(XML))

    def report(self, mode, **opts):
        return evaluate_report(self.runtime, self.build, mode, limit=10, offset=0, sort="gain", **opts)

    def test_planner_unknown_and_no_fictitious_removals(self):
        plan = {"passives": [{"id": "not_a_node"}], "skills": [{"id": "not_a_gem"}]}
        module = self.runtime.home / "Modules/BuildExportPoE2.lua"
        if not module.exists() or b"ImportTree" not in module.read_bytes():
            with self.assertRaisesRegex(ValueError, "planner_import_unavailable"):
                self.report("planner", section="nodes", plan=plan)
            return
        out = self.report("planner", section="nodes", plan=plan)
        self.assertEqual(out["tree"]["unknownCount"], 1)
        self.assertEqual(out["skills"]["unknownCount"], 1)
        self.assertEqual(out["rows"], [])
        self.assertEqual(self.path.read_bytes(), XML)

    def test_full_dps_selection(self):
        out = self.report("full_dps", groups=[1])
        self.assertGreater(out["fullDPS"], 0)
        self.assertEqual(out["groups"][0]["name"], "Spark")
        self.assertAlmostEqual(
            out["fullDPS"], sum(row["contribution"] for row in out["rows"]), places=4
        )
        self.assertEqual(self.report("full_dps")["groups"], [])
        with self.assertRaisesRegex(ValueError, "invalid_full_dps_group"):
            self.report("full_dps", groups=[900])

    def test_support_replaces_old_gem(self):
        out = self.report("supports", metrics=["TotalDPS"], socket=2, query="Pierce")
        self.assertEqual(out["replaced"], "Pierce I")
        self.assertTrue(out["rows"])
        self.assertNotIn("Pierce I", [row["name"] for row in out["rows"]])
        row = out["rows"][0]
        (self.root / "Swap.xml").write_bytes(XML.replace(b"Pierce I", row["name"].encode()))
        stats = self.runtime.evaluate("Swap")["stats"]
        self.assertAlmostEqual(stats["TotalDPS"], row["stats"]["TotalDPS"], places=4)
        self.assertEqual(self.path.read_bytes(), XML)

    def test_rune_local_mod_replacement(self):
        out = self.report("runes", metrics=["Armour", "Life"], slot="Helmet", socket=1, query="Iron")
        self.assertEqual(out["current"], "Greater Iron Rune")
        row = next(row for row in out["rows"] if row["name"] == "Perfect Iron Rune")
        (self.root / "Upgrade.xml").write_bytes(XML.replace(b"Greater Iron Rune", b"Perfect Iron Rune"))
        stats = self.runtime.evaluate("Upgrade")["stats"]
        self.assertEqual(stats["Armour"], row["stats"]["Armour"])
        self.assertGreater(row["delta"]["Armour"], 0)
        self.assertEqual(self.path.read_bytes(), XML)

    def test_unique_default_and_exclusions(self):
        out = self.report("uniques", metrics=["Life"], slot="Helmet")
        self.assertTrue(out["rows"])
        self.assertGreaterEqual(out["rows"][0]["delta"]["Life"], out["rows"][-1]["delta"]["Life"])
        self.assertEqual(
            out["rows"][0]["delta"]["Life"], out["rows"][0]["stats"]["Life"] - out["baseline"]["Life"]
        )
        with self.assertRaisesRegex(ValueError, "bad_slot"):
            self.report("uniques", metrics=["Life"], slot="Missing Slot")
