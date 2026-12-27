import unittest

from pob2_mcp.gear_affixes import affix_trials

RING = """Rarity: RARE
Example
Ruby Ring
Unique ID: private-value
Crafted: true
Prefix: {range:0.1,0.2}AddedPhysicalDamage9
Suffix: {range:1}Dexterity7
Catalyst: Adaptive
CatalystQuality: 20
Implicits: 1
{tags:fire}{range:0.5}+(20-30)% to Fire Resistance
{tags:damage}{prefix}Adds 13 to 25 Physical Damage to Attacks
{tags:attribute}{suffix}{range:1}+(28-30) to Dexterity"""

HELM = """Rarity: Rare
Example
Champion Helm
Armour: 539
Sockets: S
Rune: Greater Body Rune
Implicits: 4
{enchant}{rune}+75 to maximum Life
{enchant}{rune}Bonded: +20 to maximum Life
{enchant}{rune}Bonded: +20 to maximum Mana
{enchant}+1 to Level of all Skills
{fractured}+40 to maximum Life
{desecrated}+42 to maximum Life
{crafted}+30% to Fire Resistance
Corrupted"""


class AffixTrialsTest(unittest.TestCase):
    def test_dual_roll_requires_matching_unscaled_recipe_and_values(self):
        affix = {
            "id": "AddedPhysicalDamage9",
            "kind": "Prefix",
            "tier": 1,
            "ranges": ["Adds (12-19) to (22-32) Physical Damage to Attacks"],
            "rollFractions": [0.142857, 0.3],
        }
        raw = RING.replace("0.1,0.2", "0.142857,0.3")

        def caps(text, affixes):
            inventory = {"slots": [{"slot": "Ring 1", "affixes": affixes}]}
            rows, _ = affix_trials({"Ring 1": text}, ["Ring 1"], 30, inventory)
            return [q for q in rows if q.get("rollSource") == "verified_recipe"]

        (row,) = caps(raw, [affix])
        self.assertEqual(row["raw"], row["controlRaw"].replace("13 to 25", "19 to 32"))
        self.assertEqual(row["upperLabel"], "Adds 19 to 32 Physical Damage to Attacks")
        self.assertEqual(caps(raw, [affix, affix]), [])
        self.assertEqual(caps(raw, [dict(affix, tier=None)]), [])
        self.assertEqual(caps(raw.replace("13 to 25", "15 to 30"), [affix]), [])
        self.assertEqual(caps(raw.replace("Damage9", "Damage8"), [affix]), [])

    def test_removal_preserves_magnitudes_but_not_recipe_or_identifiers(self):
        rows, report = affix_trials({"Ring 1": RING}, ["Ring 1"], 30)
        self.assertEqual(len(rows), 4)
        self.assertFalse(report["truncated"])
        self.assertEqual({row["controlRaw"] for row in rows}, {rows[0]["controlRaw"]})
        for raw in [rows[0]["controlRaw"], *(row["raw"] for row in rows)]:
            for field in ("Prefix:", "Suffix:", "Unique ID:", "private-value"):
                self.assertNotIn(field, raw)
            for metadata in ("Crafted: true", "CatalystQuality: 20"):
                self.assertIn(metadata, raw)
        implicit, physical, dexterity, upper = rows
        self.assertEqual(implicit["kind"], "implicit")
        self.assertIn("Implicits: 0", implicit["raw"])
        self.assertEqual(physical["line"], 12)
        self.assertEqual(physical["kind"], "prefix")
        self.assertNotIn("Adds 13", physical["raw"])
        self.assertIn("Implicits: 1", physical["raw"])
        self.assertEqual(dexterity["variant"], "without")
        self.assertEqual(upper["variant"], "max_roll")
        self.assertEqual(upper["raw"], upper["controlRaw"].replace("{range:0.5}", "{range:1}"))

    def test_socket_effects_are_one_probe_and_implicit_counts_stay_valid(self):
        rows, report = affix_trials({"Helmet": HELM}, ["Helmet"], 10)
        self.assertEqual(report["eligible"], 5)
        rune, enchant, fractured, desecrated, crafted = rows
        self.assertEqual(rune["kind"], "rune_set")
        self.assertEqual(rune["lines"], [8, 9, 10])
        self.assertNotIn("Rune:", rune["raw"])
        self.assertNotIn("{rune}", rune["raw"])
        self.assertIn("Sockets: S", rune["raw"])
        self.assertIn("Implicits: 1", rune["raw"])
        self.assertIn("Implicits: 3", enchant["raw"])
        self.assertIn("Rune: Greater Body Rune", enchant["raw"])
        self.assertIn("Implicits: 4", fractured["raw"])
        self.assertEqual(fractured["flags"], ["fractured"])
        self.assertEqual(desecrated["flags"], ["desecrated"])
        self.assertEqual(crafted["flags"], ["crafted"])
        self.assertTrue(all(row["raw"].endswith("Corrupted") for row in rows))

    def test_skip_structural_and_unsupported_lines(self):
        raw = """Rarity: Unique
Example
Amethyst Ring
Implicits: 2
Requires Class Duelist
Grants Skill: Level 17 Blood Pool
Has 2 Charm Slots
{disabled}+50 to Dexterity
+10 to Strength
Mirrored"""
        texts = {
            "Ring 1": raw,
            "Ring 2": raw.replace("Implicits: 2", "Implicits: 5"),
            "Helmet": HELM.replace("Implicits: 4", "Variant: First\nImplicits: 4"),
            "Boots": "Rarity: Rare\nExample\nBoots",
        }
        rows, report = affix_trials(texts, [*texts, "Belt"], 32)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["kind"], "explicit")
        self.assertEqual(rows[0]["raw"], raw.replace("+10 to Strength\n", ""))
        self.assertEqual(
            {entry["reason"] for entry in report["skipped"]},
            {
                "granted_skill_or_slot",
                "inactive_modifier",
                "invalid_modifier_count",
                "missing_or_ambiguous_implicits",
                "variant_selection",
                "empty_slot",
            },
        )

    def test_round_robin_limit_and_duplicate_lines(self):
        raw = "Rarity: Rare\nExample\nRuby Ring\nImplicits: 0\n+5 to Strength\n+5 to Strength"
        slots = ["Ring 1", "Ring 1", "Ring 2"]
        rows, info = affix_trials({"Ring 1": raw, "Ring 2": RING}, slots, 3)
        self.assertEqual([row["slot"] for row in rows], ["Ring 1", "Ring 2", "Ring 1"])
        self.assertEqual(rows[0]["raw"].count("+5 to Strength"), 1)
        self.assertNotEqual(rows[0]["line"], rows[2]["line"])
        self.assertEqual(info["eligible"], 6)
        self.assertTrue(info["truncated"])
        self.assertEqual(info["slots"]["Ring 1"], {"generated": 2, "eligible": 2})
        self.assertEqual(affix_trials({"Ring 1": raw}, slots, 0)[0], [])
        with self.assertRaises(ValueError):
            affix_trials({}, [], -1)
