"""Static audit against a small PoB-shaped catalog. No installed game or Lua needed."""

import json
import tempfile
import unittest
from pathlib import Path

from pob2_mcp.gear_inventory import audit_inventory, equipped_texts

RING = """Rarity: RARE
Example
Test Ring
Unique ID: private-reference
Crafted: true
Prefix: {fractured}{range:0.2,0.9}Physical42
Suffix: None
Catalyst: Adaptive
CatalystQuality: 17
Item Level: 60
Implicits: 1
{range:0.6}+(10-15) to Dexterity
{prefix}Adds 3 to 9 Physical Damage to Attacks"""

SWORD = """Rarity: UNIQUE
Test Sword
Sword
Quality: 17
Sockets: S S
Rune: Test Rune
Rune: None
Implicits: 1
{enchant}{rune}+7 to maximum Life
Corrupted"""


def mod(mid, level, weight="1, 0", kind="Prefix"):
    return (
        f'["{mid}"] = {{ type = "{kind}", affix = "Example", "Adds (2-4) to (7-10) Physical Damage", '
        f'statOrder = {{ 831 }}, level = {level}, group = "Phys", weightKey = {{ "ring", "default", }}, '
        f'weightVal = {{ {weight} }}, modTags = {{ "physical" }} }},'
    )


def snapshot(slots, extra=""):
    return f"""<PathOfBuilding2><Build/><Items activeItemSet="2">
    <Item id="2">{RING}</Item><Item id="3">{SWORD}</Item>
    <ItemSet id="1"><Slot name="Ring 2" itemId="3"/></ItemSet>
    <ItemSet id="2" weaponSet="3">{slots}</ItemSet>{extra}</Items></PathOfBuilding2>"""


class InventoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        folder = self.home / "Data" / "Bases"
        folder.mkdir(parents=True)
        (folder / "ring.lua").write_text(
            'itemBases["Test/Ring"] = {\nname = "Test Ring",\n'
            "tags = { default = true, ring = true, },\n}\n",
            encoding="utf-8",
        )
        self.file = self.home / "Data" / "ModItem.lua"
        self.file.write_text(
            "\n".join(
                [
                    "return {",
                    mod("Physical42", 45),
                    mod("Physical2", 75),
                    mod("NotOnRing", 85, "0, 1"),
                    mod("OtherFamily", 85, kind="Suffix"),
                    "}",
                ]
            ),
            encoding="utf-8",
        )

    def test_exact_active_equipment_and_gaps(self):
        xml = snapshot(
            '<Slot name="Ring 2" itemId="2"/><Slot name="Ring 1" itemId="0"/>'
            '<Slot name="Weapon 1 Set 3" itemId="3"/><Slot name="Helmet" itemId="404"/>'
            '<Slot name="Jewel 44" itemId="3"/>'
        )
        report = audit_inventory(xml, self.home)
        rows = {r["slot"]: r for r in report["slots"]}
        self.assertEqual((report["itemSet"], report["weaponSet"]), (2, 3))
        self.assertEqual(rows["Ring 1"]["state"], "empty")
        self.assertIsNone(rows["Ring 1"]["itemId"])
        self.assertEqual(rows["Weapon 1 Swap"]["state"], "not_listed")
        self.assertEqual(report["coverage"]["missing"], ["Helmet"])
        self.assertNotIn("Jewel 44", rows)
        sword = rows["Weapon 1 Set 3"]
        self.assertEqual(sword["quality"], 17)
        self.assertEqual(sword["weaponSet"], 3)
        self.assertEqual(sword["runes"], ["Test Rune", None])
        self.assertIn("empty_rune_socket", sword["potential"])
        self.assertTrue(sword["corrupted"])
        texts = equipped_texts(xml)
        self.assertEqual(set(texts), {"Ring 2", "Weapon 1 Set 3"})
        self.assertNotIn("private-reference", json.dumps([report, texts]))
        self.assertIn("Prefix: {fractured}{range:0.2,0.9}Physical42", texts["Ring 2"])

    def test_staged_copy_is_distinct_from_current_inventory(self):
        xml = snapshot('<Slot name="Ring 2" itemId="2"/><Slot name="Ring 1" itemId="0"/>')
        replacement = RING.replace("Example", "Staged Ring").replace("\n", "\r\n")
        report = audit_inventory(xml, self.home, staged={"Ring 2": replacement, "Ring 1": RING})
        rows = {r["slot"]: r for r in report["slots"]}
        self.assertEqual(report["coverage"]["equipped"], ["Ring 1", "Ring 2"])
        self.assertTrue(rows["Ring 2"]["staged"])
        self.assertIsNone(rows["Ring 2"]["itemId"])
        self.assertEqual(rows["Ring 2"]["previousItemId"], 2)
        self.assertIsNone(rows["Ring 1"]["previousItemId"])
        self.assertEqual(rows["Ring 2"]["name"], "Staged Ring")
        self.assertNotIn("private-reference", json.dumps(report))
        self.assertNotIn("Staged Ring", equipped_texts(xml)["Ring 2"])
        for bad in [{"Made Up Slot": RING}, {"Ring 2": "not an item"}]:
            with self.assertRaises(ValueError):
                audit_inventory(xml, self.home, staged=bad)

    def test_tier_from_spawnable_group_not_id_or_owned_item_level(self):
        rows = audit_inventory(snapshot('<Slot name="Ring 2" itemId="2"/>'), self.home)["slots"]
        item = next(r for r in rows if r["slot"] == "Ring 2")
        self.assertEqual((item["base"], item["catalystQuality"]), ("Test Ring", 17))
        self.assertIn("unassigned_suffix", item["potential"])
        (affix,) = item["affixes"]
        self.assertEqual((affix["tier"], affix["tierCount"]), (2, 2))
        self.assertEqual(affix["rollFractions"], [0.2, 0.9])
        self.assertEqual(affix["flags"], ["fractured"])
        self.assertIn("topTierRanges", affix)
        self.assertIn("higher_tiers_on_base", item["potential"])

    def test_unknown_incomplete_ambiguous_data_cannot_invent_tier(self):
        xml = snapshot('<Slot name="Ring 2" itemId="2"/>')
        for variant in [
            "",
            mod("Physical42", 45) + "\nunsupported",
            mod("Physical42", 45) + "\n" + mod("Alias", 45),
        ]:
            with self.subTest(data=variant):
                self.file.write_text(variant, encoding="utf-8")
                report = audit_inventory(xml, self.home)
                item = next(r for r in report["slots"] if r["slot"] == "Ring 2")
                self.assertIsNone(item["affixes"][0]["tier"])
                self.assertIn("unverified_affix_tiers", item["potential"])

    def test_empty_legacy_malformed_and_ambiguous(self):
        blank = "<PathOfBuilding2><Build/></PathOfBuilding2>"
        self.assertEqual(equipped_texts(blank), {})
        self.assertIn("Ring 2", audit_inventory(blank, self.home)["coverage"]["not_listed"])
        legacy = blank.replace(
            "</PathOfBuilding2>",
            '<Items><Slot name="Boots" itemId="9"/><Item id="9">Rarity: NORMAL\n'
            "Old Boots\nSockets: S\nImplicits: 0</Item></Items></PathOfBuilding2>",
        )
        self.assertEqual(set(equipped_texts(legacy)), {"Boots"})
        boot = next(r for r in audit_inventory(legacy, self.home)["slots"] if r["slot"] == "Boots")
        self.assertIn("unconfirmed_rune_occupancy", boot["potential"])
        for bad in [
            snapshot("", '<ItemSet id="2"/>'),
            snapshot("", '<Item id="2">other</Item>'),
            snapshot('<Slot name="Ring 1"/><Slot name="Ring 1"/>'),
            "<!DOCTYPE a>" + blank,
        ]:
            with self.assertRaises(ValueError):
                equipped_texts(bad)
