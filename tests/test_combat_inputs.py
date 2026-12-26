"""Detached combat assumptions must not mutate the source or leak into later trials."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from xml.etree import ElementTree as ET

from pydantic import ValidationError

from pob2_mcp.analysis import ReportBuild, evaluate_report
from pob2_mcp.files import sha
from pob2_mcp.models import Config, Inputs, Skill
from pob2_mcp.runtime import Runtime

XML = b"""<PathOfBuilding2><Build level="95" targetVersion="0_1" viewMode="TREE" mainSocketGroup="1"/>
<Skills activeSkillSet="1"><SkillSet id="1"><Skill enabled="true" mainActiveSkill="1">
<Gem nameSpec="Spark" level="9" quality="0" enabled="true"/>
<Gem nameSpec="Momentum" level="1" quality="0" enabled="true"/>
</Skill></SkillSet></Skills>
<Config activeConfigSet="1"><ConfigSet id="1"/><ConfigSet id="2">
<CustomModifierBlock>+130 to all Attributes
100% increased Spell Damage</CustomModifierBlock>
</ConfigSet></Config></PathOfBuilding2>"""


class CombatSchema(unittest.TestCase):
    def test_strict_bounded_map(self):
        for combat in (
            {},
            {"momentumDamage": "true"},
            {"enemyDistance": 10.0},
            {"multiplierRage": -1},
            {"a": 10001},
            {"a b": True},
            {"a": None},
            {f"flag{i}": True for i in range(25)},
        ):
            with self.subTest(combat=combat), self.assertRaises(ValidationError):
                ReportBuild(source="saved", name="Base", combat=combat)

    def test_report_forwards_false_and_zero_alongside_set_copy(self):
        combat = {"momentumDamage": False, "enemyDistance": 10, "multiplierRage": 0}
        build = ReportBuild(
            source="saved", name="Base", weapon_set=2, assume_weapons_from=1, combat=combat
        )
        runtime = Mock(spec=Runtime)
        runtime.evaluate.return_value = {}
        report = evaluate_report(runtime, build, "power")
        self.assertEqual(runtime.evaluate.call_args.kwargs["analysis"]["combat"], combat)
        self.assertEqual(report["assumptions"]["combat"], combat)
        self.assertEqual(report["assumptions"]["weaponsFrom"], 1)


@unittest.skipUnless(os.environ.get("POB2_TEST_HOME"), "Set POB2_TEST_HOME for real PoB reports")
class NativeCombat(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        self.runtime = Runtime(os.environ["POB2_TEST_HOME"], home)
        self.path = home / "Example.xml"
        self.path.write_bytes(XML)

    def tearDown(self):
        self.assertEqual(self.path.read_bytes(), XML)

    def build(self, combat):
        return ReportBuild(source="saved", name="Example", sha256=sha(XML), config=2, combat=combat)

    def direct(self, enabled):
        root = ET.fromstring(XML)
        root.find("Config").set("activeConfigSet", "2")
        config = root.find(".//ConfigSet[@id='2']")
        ET.SubElement(config, "Input", name="momentumDamage", boolean="true")
        ET.SubElement(config, "Input", name="enemyDistance", number="10")
        if not enabled:
            root.find(".//Skill").remove(root.find(".//Gem[@nameSpec='Momentum']"))
        self.path.with_name("Direct.xml").write_bytes(ET.tostring(root))
        return self.runtime.evaluate("Direct")["stats"]["TotalDPS"]

    def test_selection_then_assumptions_then_support_swap(self):
        combat = {"momentumDamage": True, "enemyDistance": 10, "usePowerCharges": False}
        report = evaluate_report(
            self.runtime,
            self.build(combat),
            "bundles",
            metrics=["TotalDPS"],
            bundles=[
                [Skill(op="skill", group=1, gem=2, remove=True)],
                [Config(op="config", values=Inputs(usePowerCharges=True))],
            ],
        )
        base, swapped, conflict = report["rows"]
        self.assertEqual(conflict["error"], "conflicting_combat_input_usePowerCharges")
        self.assertEqual(base["selection"]["config"], 2)
        self.assertEqual(base["selection"]["combat"], combat)
        self.assertEqual(swapped["selection"], base["selection"])
        self.assertGreater(base["stats"]["TotalDPS"], swapped["stats"]["TotalDPS"])
        self.assertAlmostEqual(base["stats"]["TotalDPS"], self.direct(True), places=5)
        self.assertAlmostEqual(swapped["stats"]["TotalDPS"], self.direct(False), places=5)

    def test_encounter_is_detached_and_has_no_nodes(self):
        combat = {"momentumDamage": True, "enemyDistance": 10}
        report = evaluate_report(self.runtime, self.build(combat), "encounter")
        self.assertEqual(report["selection"]["combat"], combat)
        self.assertNotIn("nodes", report)
        self.assertAlmostEqual(report["stats"]["TotalDPS"], self.direct(True), places=5)
        self.direct(False)
        unsupported = ReportBuild(source="saved", name="Direct", combat=combat)
        with self.assertRaisesRegex(ValueError, "invalid_combat_input_momentumDamage"):
            evaluate_report(self.runtime, unsupported, "encounter")

    def test_invalid_inputs_are_not_ignored(self):
        for key, value in (
            ("enemyDistance", 0),
            ("momentumDamage", 1),
            ("resistancePenalty", 0),
            ("questReward", True),
            ("bogusField", False),
        ):
            with (
                self.subTest(key=key),
                self.assertRaisesRegex(ValueError, "invalid_combat_input_" + key),
            ):
                evaluate_report(self.runtime, self.build({key: value}), "weapons")
