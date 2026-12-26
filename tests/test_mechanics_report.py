"""Use the selected native effect and distinguish event assumptions from observed facts."""

import os
import tempfile
import unittest
from pathlib import Path

from test_combat_inputs import XML
from test_secondary_native import CURSE

from pob2_mcp.analysis import ReportBuild
from pob2_mcp.context import describe
from pob2_mcp.mechanics_report import summarize_mechanics
from pob2_mcp.runtime import Runtime


def report(traits, **stats):
    return summarize_mechanics(
        {
            "selection": {"group": 17, "skill": "Unrelated name", "statSet": 3},
            "mechanics": {"traits": {"available": True, **traits}},
            "stats": stats,
        }
    )


class MechanicsReportTests(unittest.TestCase):
    def test_partial_worker_result_does_not_invent_zero_metrics(self):
        row = summarize_mechanics({"stats": {}, "selection": {"group": 1}})
        self.assertEqual(row["damage"], {})
        self.assertIsNone(row["recommendation"]["mode"])
        self.assertIsNone(row["resources"]["Mana"]["upfront"])

    def test_independent_ticks_and_dual_wield_pairs_are_not_a_strike_series(self):
        traits = {"showBurst": True, "simultaneousHits": 2}
        stats = {"TotalDPS": 70, "AverageDamage": 5, "AverageBurstDamage": 10}
        ticks = report(
            traits,
            **stats,
            AverageBurstHits=2,
            Duration=19.272,
            HitSpeed=6.666,
            Speed=1.33,
            Time=0.7497,
        )
        self.assertEqual(ticks["recommendation"]["mode"], "dps")
        self.assertEqual(ticks["recommendation"]["metric"], "TotalDPS")
        self.assertIn("uptime", " ".join(ticks["warnings"]))
        series = report(traits, **stats, AverageBurstHits=30)
        self.assertEqual(series["recommendation"]["mode"], "burst")
        pair = report(traits, **stats, AverageBurstHits=2)
        self.assertNotEqual(pair["recommendation"]["mode"], "burst")

    def test_burst_needs_a_native_flag_and_counts_simultaneous_hits_once(self):
        stats = {"AverageDamage": 7, "AverageBurstDamage": 39, "AverageBurstHits": 6}
        burst = report({"showBurst": True, "simultaneousHits": 2}, **stats)
        self.assertEqual(burst["recommendation"]["mode"], "burst")
        self.assertEqual(burst["damage"]["AverageBurstDamage"], 39)
        self.assertEqual(burst["traits"]["simultaneousHits"], 2)
        self.assertEqual(report({}, **stats)["recommendation"]["mode"], "hit")
        secondary = report({"showBurst": True, "triggered": True}, **stats)
        self.assertEqual(secondary["recommendation"]["mode"], "hit")
        self.assertTrue(secondary["recommendation"]["secondary"])

    def test_full_dps_without_direct_damage_requires_group_review(self):
        row = report({}, TotalDPS=0, FullDPS=3500, AverageDamage=20, FullDotDPS=500)
        self.assertEqual(row["recommendation"]["tool"], "pob_full_dps")
        self.assertEqual(row["recommendation"]["metric"], "FullDPS")
        self.assertIsNone(row["recommendation"]["mode"])
        self.assertEqual(row["damage"]["TotalDPS"], 0)
        self.assertEqual(row["damage"]["FullDPS"], 3500)
        self.assertNotIn("TotalDPS", report({}, FullDPS=40)["damage"])

    def test_proxy_minion_and_inactive_effect_exclude_manual_rotations(self):
        for traits in ({"proxy": True, "trap": True}, {"minion": True}, {"available": False}):
            with self.subTest(traits=traits):
                row = report(traits, AverageDamage=10, TotalDPS=50, TrapCooldown=0.25)
                self.assertIsNone(row["recommendation"]["mode"])
                self.assertEqual(row["timing"]["TrapCooldown"], 0.25)
                if traits.get("trap"):
                    self.assertIn("arming", " ".join(row["warnings"]))

    def test_only_a_triggered_instance_suggests_secondary_dot(self):
        stats = {"TotalDotInstance": 37, "TotalDot": 91, "Duration": 2}
        ordinary = report({"triggerable": True}, **stats)
        self.assertIsNone(ordinary["recommendation"]["mode"])
        self.assertIn("Triggerable alone", " ".join(ordinary["warnings"]))
        triggered = report({"triggered": True}, SkillTriggerRate=0, **stats)
        self.assertEqual(triggered["recommendation"]["metric"], "TotalDotInstance")
        self.assertEqual(triggered["recommendation"]["mode"], "dot")
        self.assertTrue(triggered["recommendation"]["secondary"])
        self.assertIn("zero trigger rate", " ".join(triggered["warnings"]))
        aggregate = report({"triggered": True}, PoisonDPS=19)
        self.assertIsNone(aggregate["recommendation"]["mode"])

    def test_resource_costs_recovery_and_contact_are_separate(self):
        row = report(
            {},
            TotalDPS=100,
            ManaUnreserved=3,
            ManaCost=4,
            ManaPerSecondCost=12,
            RageCost=5,
            NetManaRegen=-3,
            ManaRegenRecovery=10,
            LifeRegenRecovery=0,
            LifeHasCost=False,
        )
        self.assertEqual(row["recommendation"]["tool"], "pob_encounter")
        self.assertEqual(row["recommendation"]["mode"], "dps")
        pools = row["resources"]
        self.assertEqual(pools["Mana"]["upfront"], 4)
        self.assertEqual(pools["Mana"]["recovery"], -3)
        self.assertEqual(pools["Life"]["recoverySource"], "LifeRegenRecovery")
        self.assertEqual(pools["Life"]["upfront"], 0)
        self.assertEqual(pools["other"], {"RageCost": 5})
        self.assertIn("exceeds", " ".join(row["warnings"]))
        unknown = report({}, LifeCost=False, NetLifeRegen=float("nan"), TotalDPS=float("inf"))
        self.assertIsNone(unknown["resources"]["Life"]["upfront"])
        self.assertIsNone(unknown["resources"]["Life"]["recovery"])
        self.assertNotIn("TotalDPS", unknown["damage"])


@unittest.skipUnless(os.environ.get("POB2_TEST_HOME"), "Native PoB")
class NativeMechanicsReportTests(unittest.TestCase):
    def test_native_trap_throw_and_trigger_are_distinct(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "Example.xml"
            runtime = Runtime(os.environ["POB2_TEST_HOME"], path.parent)
            for name, kind in ((b"Weaver's Trap", "throwsTrap"), (b"Poison Trap", "triggeredByTrap")):
                with self.subTest(name=name):
                    path.write_bytes(XML.replace(b"Spark", name))
                    build = ReportBuild(source="saved", name="Example", config=2, group=1)
                    result = describe(runtime, build, False, False)["mechanics"]
                    self.assertTrue(result["traits"]["trap"])
                    self.assertTrue(result["traits"]["proxy"])
                    self.assertTrue(result["traits"][kind])
                    self.assertIsNone(result["recommendation"]["mode"])

    def test_selecting_a_second_effect_in_the_same_group(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "Example.xml"
            path.write_bytes(CURSE)
            runtime = Runtime(os.environ["POB2_TEST_HOME"], path.parent)
            build = ReportBuild(source="saved", name="Example", config=2, group=1, skill="Despair")
            cast = describe(runtime, build, False, False)
            blast = describe(runtime, build.model_copy(update={"skill": "Doom Blast"}), False, False)
            self.assertNotEqual(cast["contextId"], blast["contextId"])
            self.assertFalse(cast["mechanics"]["traits"]["triggered"])
            self.assertTrue(blast["mechanics"]["traits"]["triggered"])
            self.assertEqual(blast["build"]["skill"], "Doom Blast")
            self.assertEqual(blast["selection"]["group"], 1)
            self.assertEqual(blast["selection"]["config"], 2)
            self.assertIn("Doom Blast", blast["mechanics"]["effects"])
            self.assertEqual(blast["mechanics"]["recommendation"]["mode"], "hit")
            self.assertTrue(blast["mechanics"]["recommendation"]["secondary"])
            self.assertGreater(blast["mechanics"]["damage"]["AverageDamage"], 0)
            self.assertEqual(path.read_bytes(), CURSE)
            self.assertEqual(list(path.parent.iterdir()), [path])
