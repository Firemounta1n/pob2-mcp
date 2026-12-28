"""Verify fast screening and exact re-equipping on synthetic PoB snapshots."""

import base64
import gzip
import json
import os
import unittest

from test_jewels import XML as JEWEL_XML

from pob2_mcp.checks import EXTRA_STATS
from pob2_mcp.market import METRICS
from pob2_mcp.runtime import Runtime
from pob2_mcp.trade_links import offer_urls


def wand(grant=False, damage=25):
    implicit = "Implicits: 1\nGrants Skill: Level 9 Chaos Bolt" if grant else "Implicits: 0"
    return (
        "Rarity: RARE\nTest Wand\nWithered Wand\nItem Level: 70\n"
        f"{implicit}\n{damage}% increased Spell Damage"
    )


def ring(life):
    return f"Rarity: RARE\nTest Ring\nIron Ring\nItem Level: 70\nImplicits: 0\n+{life} to maximum Life"


def offer_query(selector, price):
    url = offer_urls("Test", {"currency": "divine", "price": price}, selector)["tradeUrl"]
    payload = url.rsplit("/", 1)[1]
    return json.loads(gzip.decompress(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))))


# A weapon-granted group precedes the chosen spell. Changing weapons can remove
# this group or append an identically named skill from a different source.
XML = f"""<PathOfBuilding2><Build level="95" targetVersion="0_1" viewMode="TREE" mainSocketGroup="2"/>
<Skills activeSkillSet="1"><SkillSet id="1">
<Skill enabled="true" set1="true" set2="false" mainActiveSkill="1"
 slot="Weapon 1" source="Item:3:Test Wand, Withered Wand">
<Gem enabled="true" nameSpec="Chaos Bolt" skillId="WeaponGrantedChaosboltPlayer" level="1" quality="0"/>
</Skill>
<Skill enabled="true" mainActiveSkill="1">
<Gem nameSpec="Spark" level="9" quality="0" enabled="true"/>
<Gem nameSpec="Momentum" level="1" quality="0" enabled="true"/>
</Skill></SkillSet></Skills>
<Items activeItemSet="1"><Item id="2">
{ring(58)}
</Item><Item id="3">
{wand(True)}
</Item><ItemSet id="1">
<Slot name="Ring 1" itemId="2"/><Slot name="Weapon 1" itemId="3"/>
</ItemSet></Items>
<Config activeConfigSet="1"><ConfigSet id="1"/><ConfigSet id="2">
<CustomModifierBlock>+150 to all Attributes
120% increased Spell Damage</CustomModifierBlock></ConfigSet></Config></PathOfBuilding2>"""

WAND = {"slot": "Weapon 1", "raw": wand(damage=80)}
GRANT = {"slot": "Weapon 1", "raw": wand(True, 80).replace("Test Wand", "New Wand")}
RING = {"slot": "Ring 1", "raw": ring(95)}
SELECT = {
    "group": 2,
    "config": 2,
    "weapon_set": 2,
    "assume_weapons_from": 1,
    "group_sets": {"2": [2]},
    "combat": {"momentumDamage": True},
}
STATS = [*METRICS, *EXTRA_STATS, "LifeCost", "ManaCost", "AverageBurstDamage"]


@unittest.skipUnless(os.environ.get("POB2_TEST_HOME"), "Set POB2_TEST_HOME for real PoB reports")
class TradeScreen(unittest.TestCase):
    def setUp(self):
        self.runtime = Runtime(os.environ["POB2_TEST_HOME"])

    def run_report(self, **params):
        result = self.runtime.worker({"name": "Synthetic", "xml": XML, **params})
        self.assertNotIn("error", result)
        return result

    def exact(self, setup, groups):
        changes = [
            [{"op": "equip", "slot": x["slot"], "text": x["raw"]} for x in group]
            for group in groups
        ]
        return self.run_report(
            analysis=dict(setup, modeName="purchases"), tradeFinal=True, bundles=changes
        )["rows"]

    def screen(self, groups):
        return self.run_report(
            analysis=dict(SELECT, modeName="trade_screen", metrics=STATS, swaps=groups)
        )

    def test_jewel_offer_url_uses_the_jewel_mana_on_kill_filter(self):
        if self.runtime.version != "0.28.1":
            self.skipTest("Trade IDs and socket fixture verified on PoB 0.28.1")
        raw = """Rarity: Rare
Pandemonium Joy
Sapphire
Item Level: 71
Implicits: 0
18% increased Critical Damage Bonus
Recover 2% of maximum Mana on Kill
{desecrated}12% increased Elemental Damage
{crafted}19% increased maximum Energy Shield"""
        swaps = [[{"slot": "Jewel 31683", "raw": raw}]]
        result = self.runtime.worker(
            {"name": "Synthetic", "xml": JEWEL_XML, "market": {"swaps": swaps, "metrics": ["Life"]}}
        )
        selector = result["trials"][0]["selectors"][0]
        query = offer_query(selector, 25)
        self.assertEqual(query["type"], "Sapphire")
        self.assertEqual(
            {mod["id"]: mod["value"] for mod in query["stats"][0]["filters"]},
            {
                "explicit.stat_3556824919": {"min": 18, "max": 18},
                "explicit.stat_1604736568": {"min": 2, "max": 2},
                "desecrated.stat_3141070085": {"min": 12, "max": 12},
                "crafted.stat_2482852589": {"min": 19, "max": 19},
            },
        )

    def test_ring_keeps_the_generic_mana_on_kill_filter(self):
        raw = ring(95) + "\nRecover 2% of maximum Mana on Kill"
        report = self.screen([[{"slot": "Ring 1", "raw": raw}]])
        filters = report["trials"][0]["selectors"][0]["filters"]
        self.assertIn({"id": "explicit.stat_1030153674", "value": {"min": 2, "max": 2}}, filters)

    def test_gold_ring_offer_url_combines_explicit_rarity_only(self):
        raw = """Rarity: Rare
Miracle Band
Gold Ring
Item Level: 79
Implicits: 1
15% increased Rarity of Items found
Adds 1 to 48 Lightning damage to Attacks
+150 to maximum Mana
19% increased Rarity of Items found
+19% to all Elemental Resistances
{desecrated}+19% to Lightning and Chaos Resistances
{crafted}16% increased Rarity of Items found"""
        report = self.screen([[{"slot": "Ring 1", "raw": raw}]])
        selector = report["trials"][0]["selectors"][0]
        query = offer_query(selector, 32)
        self.assertEqual(query["type"], "Gold Ring")
        self.assertEqual(
            query["stats"][0]["filters"],
            [
                {"id": "implicit.stat_3917489142", "value": {"min": 15, "max": 15}},
                {"id": "explicit.stat_1050105434", "value": {"min": 150, "max": 150}},
                {"id": "explicit.stat_3917489142", "value": {"min": 35, "max": 35}},
                {"id": "explicit.stat_2901986750", "value": {"min": 19, "max": 19}},
                {"id": "desecrated.stat_3465022881", "value": {"min": 19, "max": 19}},
            ],
        )

    def test_explicit_total_includes_late_rolls_after_six_filters(self):
        raw = """Rarity: Rare
Test Ring
Gold Ring
Item Level: 79
Implicits: 1
15% increased Rarity of Items found
16% increased Rarity of Items found
+150 to maximum Mana
+90 to maximum Life
+16% to all Elemental Resistances
+20% to Chaos Resistance
19% increased Rarity of Items found"""
        groups = [
            [{"slot": "Ring 1", "raw": raw.replace("\n16% increased", "\n" + tag + "16% increased")}]
            for tag in ("", "{crafted}", "{fractured}{forgemarked}", "{desecrated}")
        ]
        for trial in self.screen(groups)["trials"]:
            filters = trial["selectors"][0]["filters"]
            self.assertEqual(len(filters), 6)
            self.assertEqual(
                filters[:2],
                [
                    {"id": "implicit.stat_3917489142", "value": {"min": 15, "max": 15}},
                    {"id": "explicit.stat_3917489142", "value": {"min": 35, "max": 35}},
                ],
            )

    def test_batch_matches_final_with_borrowed_weapon_and_shifted_groups(self):
        groups = [[WAND], [RING], [GRANT], [WAND, RING]]
        report = self.screen(groups)
        baseline, *rows = self.exact(SELECT, groups)
        self.assertEqual(report["selection"], baseline["selection"])
        self.assertEqual(report["selection"]["weaponSet"], 2)
        self.assertEqual(report["selection"]["combat"], SELECT["combat"])
        self.assertEqual(report["base"]["ReqStr"], 0)
        self.assertEqual([r.get("resolvedGroup", 2) for r in rows], [1, 2, 1, 1])
        self.assertGreater(report["trials"][0]["stats"]["TotalDPS"], report["base"]["TotalDPS"])
        self.assertEqual(report["trials"][1]["stats"]["Life"], report["base"]["Life"] + 37)
        for fast, exact in zip(report["trials"], rows, strict=True):
            self.assertEqual(exact["selection"], baseline["selection"])
            self.assertEqual(exact["applied"], [2])
            self.assertFalse(exact["issues"])
            self.assertTrue(fast["names"])
            self.assertTrue(fast["selectors"][0]["base"])
            self.assertFalse(fast["unparsed"])
            for stat in STATS:
                self.assertAlmostEqual(fast["stats"].get(stat), exact["stats"].get(stat), msg=stat)

    def test_lost_grant_never_falls_back_to_matching_name(self):
        rows = self.exact({"group": 1, "config": 2}, [[GRANT], [WAND], [RING]])
        self.assertEqual(rows[0]["selection"]["skill"], "Chaos Bolt")
        for row in rows[1:3]:
            self.assertEqual(row["error"], "lost_trade_group")
        self.assertEqual(rows[3]["selection"], rows[0]["selection"])

    def test_invalid_packages_do_not_contaminate_the_next_trial(self):
        invalid = dict(WAND, raw=ring(110))
        unknown = dict(RING, raw=ring(121) + "\nUnsupported test modifier")
        groups = [[RING], [WAND, WAND], [WAND, invalid], [invalid], [unknown], [RING]]
        results = self.screen(groups)["trials"]
        self.assertEqual(results[0], results[-1])
        self.assertTrue(results[-2]["unparsed"])
        self.assertTrue(all(r.get("error") for r in results[1:4]))

    def test_warn_about_unmodelled_mods_on_the_replaced_original(self):
        extra = "\n".join(f"Unsupported original modifier {i}" for i in range(10))
        source = XML.replace(ring(58), ring(58) + "\n" + extra)
        result = self.runtime.worker(
            {
                "name": "Synthetic",
                "xml": source,
                "analysis": dict(SELECT, modeName="trade_screen", metrics=STATS, swaps=[[RING]]),
            }
        )
        self.assertEqual(len(result["replacedWarnings"]["Ring 1"]), 6)
        self.assertFalse(result["trials"][0]["unparsed"])
