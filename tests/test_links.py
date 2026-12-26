"""Native multi-support search against an independently loaded PoB build."""

import os
import tempfile
import unittest
from itertools import combinations
from pathlib import Path
from xml.etree import ElementTree as ET

from pob2_mcp.analysis import ReportBuild, evaluate_report
from pob2_mcp.files import sha
from pob2_mcp.models import Skill
from pob2_mcp.runtime import Runtime

# Deliberately leave a different configuration active in the saved build.
XML = b"""<PathOfBuilding2><Build level="95" targetVersion="0_1" viewMode="TREE" mainSocketGroup="1"/>
<Skills activeSkillSet="1"><SkillSet id="1"><Skill enabled="true" mainActiveSkill="1">
<Gem nameSpec="Spark" level="9" quality="0" enabled="true"/>
<Gem nameSpec="Pierce I" level="1" quality="0" enabled="true"/>
<Gem nameSpec="Projectile Acceleration" level="1" quality="0" enabled="true"/>
</Skill></SkillSet></Skills>
<Config activeConfigSet="1"><ConfigSet id="1"/><ConfigSet id="2">
<CustomModifierBlock>+130 to all Attributes
100% increased Spell Damage</CustomModifierBlock>
</ConfigSet></Config></PathOfBuilding2>"""

CURRENT = ["Pierce I", "Projectile Acceleration"]
CANDIDATES = ["Rapid Casting I", "Rapid Casting II", "Controlled Destruction", "Pierce II"]


@unittest.skipUnless(os.environ.get("POB2_TEST_HOME"), "Set POB2_TEST_HOME for real PoB reports")
class NativeLinks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        self.runtime = Runtime(os.environ["POB2_TEST_HOME"], home)
        self.path = home / "Example.xml"
        self.path.write_bytes(XML)
        self.build = ReportBuild(source="saved", name="Example", sha256=sha(XML), config=2)

    def tearDown(self):
        self.assertEqual(self.path.read_bytes(), XML)

    def search(self, sockets, candidates=CANDIDATES, **options):
        return evaluate_report(
            self.runtime,
            self.build,
            "links",
            metrics=["TotalDPS"],
            candidates=candidates,
            sockets=sockets,
            limit=16,
            **options,
        )

    def direct(self, changes=()):
        root = ET.fromstring(XML)
        root.find("Config").set("activeConfigSet", "2")
        gems = root.findall(".//Skill/Gem")
        for raw in changes:
            change = Skill.model_validate(raw)
            self.assertEqual(change.group, 1)
            gems[change.gem - 1].attrib.update(
                nameSpec=change.name, level=str(change.level), quality=str(change.quality)
            )
        self.path.with_name("Direct.xml").write_bytes(ET.tostring(root))
        return self.runtime.evaluate("Direct")["stats"]

    def test_exact_pairs_and_replay(self):
        out = self.search([2, 3])
        self.assertTrue(out["exhaustive"])
        self.assertEqual(out["current"], CURRENT)
        expected = {frozenset(pair) for pair in combinations(CURRENT + CANDIDATES, 2)}
        expected.remove(frozenset(CURRENT))
        expected.remove(frozenset(["Pierce I", "Pierce II"]))
        expected.remove(frozenset(["Rapid Casting I", "Rapid Casting II"]))
        rows = out["rows"]
        self.assertEqual(out["total"], len(expected))
        self.assertCountEqual([frozenset(row["supports"]) for row in rows], expected)
        scores = [row["stats"]["TotalDPS"] for row in rows]
        self.assertEqual(scores, sorted(scores, reverse=True))

        best = rows[0]
        self.assertCountEqual([op["gem"] for op in best["changes"]], [2, 3])
        for op in best["changes"]:
            self.assertEqual(op["name"], best["supports"][op["gem"] - 2])
        before, after = self.direct(), self.direct(best["changes"])
        self.assertAlmostEqual(out["baseline"]["TotalDPS"], before["TotalDPS"], places=4)
        self.assertAlmostEqual(best["stats"]["TotalDPS"], after["TotalDPS"], places=4)
        self.assertAlmostEqual(
            best["delta"]["TotalDPS"], after["TotalDPS"] - before["TotalDPS"], places=4
        )
        self.assertAlmostEqual(best["costs"]["ManaCost"], after["ManaCost"], places=4)
        self.assertEqual(best["flags"], [])

    def test_locked_support_still_blocks_its_family(self):
        out = self.search([3])
        self.assertTrue(out["exhaustive"])
        self.assertCountEqual(
            [row["supports"] for row in out["rows"]],
            [["Pierce I", name] for name in CANDIDATES if name != "Pierce II"],
        )
        for row in out["rows"]:
            self.assertEqual([op["gem"] for op in row["changes"]], [3])

    def test_trial_budget_is_not_an_exhaustive_result(self):
        out = self.search([2, 3], maxTrials=2)
        self.assertFalse(out["exhaustive"])
        self.assertTrue(out["truncated"])
        self.assertEqual(out["stopReason"], "max_trials")
        self.assertEqual(out["evaluated"], 2)

    def test_missing_socket_and_unknown_candidate(self):
        with self.assertRaisesRegex(ValueError, "bad_support_socket"):
            self.search([4])
        with self.assertRaisesRegex(ValueError, "unknown_or_ambiguous_support"):
            self.search([2], candidates=["No such support"])
