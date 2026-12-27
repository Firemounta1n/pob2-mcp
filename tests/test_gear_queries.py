"""Regression checks for offline, budget-bound search drafts."""

import json
import unittest
from pathlib import Path
from unittest.mock import patch

from pob2_mcp.filters import SlotFilter
from pob2_mcp.gear_queries import gear_queries
from pob2_mcp.item_filters import ItemFilters


def catalog():
    entries = [
        ("explicit.life", "# to maximum Life", "explicit"),
        ("explicit.lightning", "#% to Lightning Resistance", "explicit"),
        ("explicit.physical", "Adds # to # Physical Damage to Attacks", "explicit"),
        ("explicit.cold", "Adds # to # Cold damage to Attacks", "explicit"),
        ("explicit.speed", "#% increased Attack Speed (Local)", "explicit"),
        ("explicit.level", "# to Level of all Attack Skills", "explicit"),
        ("explicit.armour", "#% increased Armour (Local)", "explicit"),
        ("explicit.hybrid", "#% increased Armour and Evasion", "explicit"),
        ("explicit.movement", "#% increased Movement Speed", "explicit"),
        ("explicit.movement2", "#% increased Movement Speed", "explicit"),
        ("explicit.option|2", "Level # Support", "explicit"),
        ("explicit.range", "Gain # to #", "explicit"),
        ("pseudo.pseudo_total_lightning_resistance", "+#% total to Lightning Resistance", "pseudo"),
    ]
    categories = {
        "accessory.ring": ["Ring"],
        "weapon.spear": ["Spear"],
        "weapon.twoaxe": ["2HAxe"],
        "armour.boots": ["Boots"],
    }
    hints = {k: {"accessory.ring"} for k, _, _ in entries}
    hints["explicit.speed"] = {"weapon.spear", "weapon.twoaxe"}
    hints["explicit.level"] = {"weapon.spear"}
    hints["explicit.armour"] = hints["explicit.hybrid"] = {"armour.boots"}
    return entries, categories, hints, {"version": "test", "warnings": []}


RING = """Rarity: RARE
Fine Knot
Ring
Implicits: 1
+130 to maximum Life
{tags:physical}{prefix}Adds 7 to 16 Physical Damage to Attacks
{suffix}{range:0.5}+(80-100) to maximum Life
+40% to Lightning Resistance
"""


class GearQueries(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("pob2_mcp.gear_queries.Runtime"))
        self.local = self.enterContext(patch("pob2_mcp.gear_queries._load", return_value=catalog()))

    def query(self, texts, effects=(), budget=25, slots=None, **kw):
        report = gear_queries(Path("."), texts, slots or list(texts), effects, budget, "div", **kw)
        self.assertFalse(report["submitted"])
        json.dumps(report, allow_nan=False)
        for row in report["slots"]:
            for direction in row["directions"]:
                args = direction["arguments"]
                self.assertEqual(args["budget"], budget)
                self.assertEqual(args["currency"], "div")
                self.assertEqual(args["pages"], 10)
                if direction["tool"] == "pob_trade_filters":
                    spec = SlotFilter.model_validate(args["filters"][row["slot"]])
                    self.assertEqual(spec.category, row["category"])
                elif direction["tool"] == "pob_trade_items":
                    ItemFilters.model_validate(args["filters"])
                    self.assertNotIn("weights", args)
                else:
                    self.assertEqual(direction["tool"], "pob_trade_weights")
                    self.assertEqual(args["slots"], [row["slot"]])
        return report["slots"]

    def test_twin_ring_uses_stronger_reference_only_for_alternative_directions(self):
        effects = [
            {
                "slot": "Ring 1",
                "label": "+40% to Lightning Resistance",
                "variant": "without",
                "valuePercent": 3,
            },
            {
                "slot": "Ring 2",
                "label": "+80 to maximum Life",
                "variant": "without",
                "valuePercent": 99,
            },
        ]
        rows = self.query(
            {"Ring 1": RING, "Ring 2": RING.replace("7 to 16", "13 to 25")},
            effects,
            weights={"AverageDamage": 2.5},
        )
        directions = {d["purpose"]: d for d in rows[0]["directions"]}
        self.assertEqual(directions["measured"]["terms"][0]["valuePercent"], 3)
        cold = directions["alternative_flat_cold"]
        self.assertEqual(cold["arguments"]["weights"], {"AverageDamage": 2.5})
        stats = cold["arguments"]["filters"]["Ring 1"]["stats"]
        self.assertEqual(stats["explicit.physical"]["min"], 15.2)
        self.assertEqual(stats["explicit.cold"]["min"], 15.2)
        self.assertEqual(stats["pseudo.pseudo_total_lightning_resistance"]["min"], 32)
        self.assertIsNone(cold["terms"][1]["valuePercent"])
        guarded = directions["preserve_defences_and_requirements"]
        self.assertEqual(guarded["arguments"]["filters"]["Ring 1"]["stats"]["explicit.life"]["min"], 72)
        self.assertIn("allow_compensation_elsewhere", directions)
        self.assertIn("native_weights", directions)
        self.assertEqual(self.local.call_count, 1)

    def test_ignore_untrusted_option_ambiguous_negative_and_cross_category(self):
        raw = (
            RING
            + """+22% increased Attack Speed
20% increased Movement Speed
Level 7 Support
Gain 4 to 7
{custom}+900 to maximum Life
{enchant}{rune}+999 to maximum Life
"""
        )
        effects = [
            {
                "slot": "Ring 1",
                "label": "+40% to Lightning Resistance",
                "variant": "without",
                "valuePercent": -8,
            }
        ]
        row = self.query({"Ring 1": raw}, effects)[0]
        for direction in row["directions"]:
            if direction["tool"] != "pob_trade_filters":
                continue
            stats = direction["arguments"]["filters"]["Ring 1"]["stats"]
            self.assertLessEqual(set(stats), {"explicit.physical", "explicit.cold", "explicit.life"})
            if "explicit.life" in stats:
                self.assertEqual(stats["explicit.life"]["min"], 72)

    def test_weapon_slots_and_verified_types(self):
        with patch("pob2_mcp.gear_queries._weapon_labels", return_value={"A": "Spear", "B": "2HAxe"}):
            rows = self.query(
                {
                    "Weapon 1 Swap": "Rarity: RARE\nName\nA\n20% increased Attack Speed",
                    "Weapon 2 Set 3": "Rarity: RARE\nName\nB\n20% increased Attack Speed",
                    "Weapon 1": "Rarity: RARE\nName\nMystery Axe\n20% increased Attack Speed",
                }
            )
        self.assertEqual([r["category"] for r in rows], ["weapon.spear", "weapon.twoaxe", None])
        self.assertEqual(rows[1]["directions"][0]["terms"][0]["stat"], "#% increased attack speed")
        self.assertFalse(rows[-1]["directions"])

    def test_defence_alternative_and_preserving_skill_level(self):
        with patch("pob2_mcp.gear_queries._weapon_labels", return_value={"A": "Spear"}):
            w, boots = self.query(
                {
                    "Weapon 1": "Rarity: RARE\nName\nA\n+5 to Level of all Attack Skills",
                    "Boots": "Rarity: RARE\nName\nBase\n50% increased Armour",
                }
            )
        self.assertEqual(
            w["directions"][0]["arguments"]["filters"]["Weapon 1"]["stats"],
            {"explicit.level": {"min": 5}},
        )
        alternative = next(
            d for d in boots["directions"] if d["purpose"] == "alternative_armour_evasion"
        )
        self.assertEqual(
            alternative["arguments"]["filters"]["Boots"]["stats"], {"explicit.hybrid": {"min": 40}}
        )

    def test_limits_missing_catalog_and_uniques(self):
        rows = self.query(
            {"Ring 1": RING.replace("RARE", "UNIQUE"), "Boots": RING},
            slots=["Ring 1", "Ring 1", "Boots", "Amulet", "Odd"],
        )
        self.assertEqual(
            [r["status"] for r in rows], ["review_unique", "weighted_only", "empty", "empty"]
        )
        plans = rows[0]["directions"]
        self.assertEqual([d["arguments"]["filters"]["corrupted"] for d in plans], [False, True])
        self.assertTrue(all(d["arguments"]["filters"]["name"] == "Fine Knot" for d in plans))
        self.assertEqual(self.query({"Ring 1": RING}, budget=0)[0]["status"], "no_budget")
        with self.assertRaises(ValueError):
            self.query({"Ring 1": RING}, budget=-2)
        with self.assertRaises(ValueError):
            self.query({"Ring 1": RING}, weights={"DPS": 0})
        self.local.side_effect = ValueError("unverified")
        self.assertFalse(self.query({"Ring 1": RING})[0]["directions"])

    def test_bad_unique_or_ambiguous_label_never_becomes_an_exact_filter(self):
        unknown = self.query({"Ring 1": "Rarity: UNIQUE\nUnknown\nItem Level: 80"})[0]
        self.assertEqual(unknown["status"], "review_unique")
        self.assertFalse(unknown["directions"])
        s = self.query({"Ring 1": "Rarity: UNIQUE\nExample\nBase Ring\nCorrupted"})[0]
        self.assertTrue(s["directions"][0]["arguments"]["filters"]["corrupted"])
