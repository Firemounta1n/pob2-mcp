"""Full DPS selection on detached copies, including item-granted skill shifts."""

import os
import unittest
from unittest.mock import patch

from test_trade_screen import GRANT, RING, SELECT, WAND, XML

from pob2_mcp.analysis import ReportBuild, evaluate_report
from pob2_mcp.context import describe
from pob2_mcp.files import sha
from pob2_mcp.optimization import SOURCE_FIELDS
from pob2_mcp.runtime import Runtime


def build(groups, **params):
    return ReportBuild(source="saved", name="Synthetic", full_dps_groups=groups, **params)


def options(scenario, mode):
    return dict(scenario.model_dump(exclude=SOURCE_FIELDS, exclude_none=True), modeName=mode)


def equip(item):
    return [{"op": "equip", "slot": item["slot"], "text": item["raw"]}]


class FullGroups(unittest.TestCase):
    def test_strict_unique_positions_and_single_source(self):
        for groups in ([], [0], [1, 1], [True], ["1"], list(range(1, 34))):
            with self.subTest(groups=groups), self.assertRaises(ValueError):
                build(groups)
        with self.assertRaisesRegex(ValueError, "either groups"):
            evaluate_report(None, build([1]), "full_dps", groups=[2])


@unittest.skipUnless(os.environ.get("POB2_TEST_HOME"), "Set POB2_TEST_HOME for real PoB reports")
class NativeFullGroups(unittest.TestCase):
    def setUp(self):
        self.runtime = Runtime(os.environ["POB2_TEST_HOME"])
        self.snapshot = {"name": "Synthetic", "xml": XML}

    def run_report(self, **params):
        report = self.runtime.worker(dict(self.snapshot, **params))
        self.assertNotIn("error", report)
        return report["rows"]

    def test_per_goal_context_profile_and_legacy_groups(self):
        spark = build(
            [2],
            group=2,
            profile="boss",
            overrides={"conditionEnemyShocked": True},
            combat={"momentumDamage": True},
        )
        source = sha(XML.encode())
        with patch(
            "pob2_mcp.context.pin_snapshot",
            return_value=(self.snapshot, {"sha256": source, "snapshotSha256": source}),
        ):
            context = describe(self.runtime, spark, False, False)
        self.assertEqual(context["build"]["full_dps_groups"], [2])
        self.assertEqual(context["selection"]["fullDpsGroups"], [2])
        self.assertTrue(context["profile"]["settings"]["conditionEnemyShocked"])
        self.assertEqual(context["target"]["enemyIsBoss"], "Pinnacle")
        self.assertGreater(context["metrics"]["FullDPS"], 0)
        old = spark.model_copy(update={"full_dps_groups": None})
        report, grant, legacy, default = self.run_report(
            encounter=[
                options(spark, "full_dps"),
                options(build([1], group=2, profile="mapping"), "full_dps"),
                dict(options(old, "full_dps"), groups=[2]),
                {"modeName": "full_dps", "group": 2},
            ]
        )
        self.assertEqual(report["groups"][0]["name"], "Spark")
        self.assertEqual(grant["groups"][0]["name"], "Chaos Bolt")
        self.assertGreater(grant["fullDPS"], 0)
        self.assertTrue(report["simulated"])
        self.assertAlmostEqual(report["fullDPS"], context["metrics"]["FullDPS"])
        self.assertAlmostEqual(report["fullDPS"], legacy["fullDPS"])
        self.assertFalse(default["simulated"])
        self.assertEqual(default["groups"], [])

    def test_support_and_passive_calculators_agree_with_native_baseline(self):
        setup = build([1, 2], group=2, config=2, profile="mapping")
        controls = {"metrics": ["FullDPS"], "limit": 1, "offset": 0, "sort": "gain"}
        both, supports, power = self.run_report(
            encounter=[
                options(setup, "full_dps"),
                dict(options(setup, "supports"), socket=2, query="Pierce", **controls),
                dict(
                    options(setup, "power"), scope="common", mode="unallocated", distance=1, **controls
                ),
            ]
        )
        self.assertTrue(supports["rows"])
        for calc in (power, supports):
            self.assertEqual(calc["selection"], both["selection"])
            self.assertAlmostEqual(calc["baseline"]["FullDPS"], both["fullDPS"])

    def test_trade_screen_and_cross_set_groups(self):
        setup = build([1, 2], group=2, group_sets={"2": [2]}, weapon_set=2)
        spell = build([2], group=2, group_sets={"2": [2]}, weapon_set=2)
        both, spark, preview, report = self.run_report(
            encounter=[
                options(setup, "full_dps"),
                options(spell, "full_dps"),
                options(setup, "trade_screen"),
                dict(
                    options(setup, "trade_screen"),
                    swaps=[[RING], [GRANT], [WAND]],
                    metrics=["FullDPS"],
                ),
            ]
        )
        self.assertEqual([x["weaponSet"] for x in both["groups"]], [1, 2])
        self.assertGreater(both["fullDPS"], spark["fullDPS"])
        self.assertAlmostEqual(preview["base"]["FullDPS"], both["fullDPS"])
        ring, replaced, lost = report["trials"]
        self.assertAlmostEqual(ring["stats"]["FullDPS"], both["fullDPS"])
        self.assertEqual(replaced["error"], "lost_full_dps_group")
        self.assertEqual(lost["error"], "lost_full_dps_group")

    def test_missing_disabled_and_inactive_groups_fail(self):
        for groups in ([900], [2, 2]):
            out = self.runtime.worker(
                dict(self.snapshot, analysis={"modeName": "context", "full_dps_groups": groups})
            )
            self.assertEqual(out["error"], "invalid_full_dps_group")
        base, disabled, gem, valid = self.run_report(
            analysis=options(build([2], group=1), "bundles"),
            bundles=[
                [{"op": "skill", "group": 2, "group_enabled": False}],
                [{"op": "skill", "group": 2, "gem": 1, "enabled": False}],
                equip(RING),
            ],
        )
        for row in (disabled, gem):
            self.assertEqual(row["error"], "inactive_full_dps_group")
        self.assertGreater(base["stats"]["FullDPS"], 0)
        self.assertEqual(base["selection"], valid["selection"])
        self.assertAlmostEqual(base["stats"]["FullDPS"], valid["stats"]["FullDPS"])
        wrong_weapon = self.runtime.worker(
            dict(
                self.snapshot,
                xml=XML.replace('nameSpec="Spark"', 'nameSpec="Lightning Arrow"'),
                analysis=options(build([1, 2], group=1), "context"),
            )
        )
        self.assertEqual(wrong_weapon.get("error"), "inactive_full_dps_group")

    def test_preserve_original_groups_after_reindexing(self):
        for flags in ({}, {"tradeFinal": True}, {"tradeFinal": True, "budget": True}):
            with self.subTest(flags=flags):
                base, changed, ring = self.run_report(
                    analysis=options(build([2], **SELECT), "purchases"),
                    bundles=[equip(WAND), equip(RING)],
                    **flags,
                )
                self.assertEqual(base["selection"], changed["selection"])
                self.assertEqual(changed["resolvedFullDpsGroups"], [1])
                self.assertEqual(changed["selection"]["fullDpsGroups"], [2])
                self.assertGreater(changed["stats"]["FullDPS"], base["stats"]["FullDPS"])
                self.assertNotIn("resolvedFullDpsGroups", ring)
                self.assertEqual(base["selection"], ring["selection"])

    def test_normal_gear_bundle_rebinds_original_skill_and_rejects_lost_grant(self):
        opts = {"modeName": "bundles", "group": 2, "metrics": ["TotalDPS"]}
        base, shifted, unchanged = self.run_report(analysis=opts, bundles=[equip(WAND), equip(RING)])
        self.assertEqual(shifted["resolvedGroup"], 1)
        self.assertEqual(base["selection"], shifted["selection"])
        self.assertEqual(unchanged["selection"], shifted["selection"])
        self.assertEqual(shifted["selection"]["skill"], "Spark")
        base, missing = self.run_report(analysis=dict(opts, group=1), bundles=[equip(WAND)])
        self.assertEqual(base["selection"]["skill"], "Chaos Bolt")
        self.assertEqual(missing["error"], "lost_trade_group")
        self.assertNotIn("stats", missing)

    def test_ordinary_replay_flags_unparsed_gear_and_keeps_partial_stats(self):
        opts = {"modeName": "bundles", "group": 2, "metrics": ["TotalDPS"]}
        bad = dict(RING, raw=RING["raw"] + "\nBonded: unknown modifier for audit")
        base, incomplete, valid = self.run_report(analysis=opts, bundles=[equip(bad), equip(RING)])
        self.assertNotIn("issues", base)
        self.assertNotIn("issues", valid)
        self.assertIn("stats", incomplete)
        self.assertIn("unparsed_mods", incomplete["issues"])
        self.assertEqual(
            incomplete["unparsed"], [{"kind": "explicitModLines", "index": 2, "slot": "Ring 1"}]
        )
        self.assertNotIn("unknown modifier", str(incomplete))

    def test_mixed_gear_and_gem_replay_rebinds_the_same_group_twice(self):
        opts = {"modeName": "bundles", "group": 2, "metrics": ["TotalDPS"]}
        gem = [{"op": "skill", "group": 2, "gem": 1, "level": 11}]
        _, plain, first, last = self.run_report(
            analysis=opts, bundles=[equip(WAND), equip(WAND) + gem, gem + equip(WAND)]
        )
        self.assertEqual(first["resolvedGroup"], 1)
        self.assertEqual(first["selection"]["group"], 2)
        self.assertEqual(first["selection"]["skill"], "Spark")
        self.assertGreater(first["stats"]["TotalDPS"], plain["stats"]["TotalDPS"])
        self.assertAlmostEqual(first["stats"]["TotalDPS"], last["stats"]["TotalDPS"])

    def test_flattened_sword_requires_an_augment_identity(self):
        opts = {"modeName": "bundles", "group": 2, "metrics": ["TotalDPS"]}
        prefix = "Rarity: RARE\nTest Blade\nGreatsword\nItem Level: 82\n"
        line = "+1 to Level of all Strike Skill Gems"
        rune = "Jiquani's Soul Core of Severing"
        flat = {"slot": "Weapon 1", "raw": prefix + "Two Hand Sword\n" + line}
        actual = {
            "slot": "Weapon 1",
            "raw": prefix + f"Sockets: S\nRune: {rune}\nImplicits: 1\n" + "{enchant}{rune}" + line,
        }
        _, incomplete, known = self.run_report(analysis=opts, bundles=[equip(flat), equip(actual)])
        self.assertIn("unverified_limited_augment", incomplete["issues"])
        self.assertIn({"name": rune, "limit": 1, "slot": "Weapon 1"}, incomplete["unresolvedAugments"])
        self.assertIn("stats", known)
        self.assertNotIn("unresolvedAugments", known)

    def test_lost_grant_never_uses_another_copy_or_a_partial_total(self):
        for flags in ({}, {"tradeFinal": True}, {"tradeFinal": True, "budget": True}):
            with self.subTest(flags=flags):
                base, removed, replaced, valid = self.run_report(
                    analysis=options(build([1, 2], group=2), "purchases"),
                    bundles=[equip(WAND), equip(GRANT), equip(RING)],
                    **flags,
                )
                for row in (removed, replaced):
                    self.assertEqual(row["error"], "lost_full_dps_group")
                    self.assertNotIn("stats", row)
                self.assertEqual(base["selection"], valid["selection"])
                self.assertAlmostEqual(base["stats"]["FullDPS"], valid["stats"]["FullDPS"])
