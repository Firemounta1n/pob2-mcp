"""Detached weapon-tree replay on a synthetic, two-set Ranger."""

import os
import unittest

from pob2_mcp.runtime import Runtime

XML = """<PathOfBuilding2>
<Build level="40" targetVersion="0_1" viewMode="TREE"/>
<Items activeItemSet="1"><Item id="1">Rarity: RARE
Test Band
Iron Ring
Item Level: 35
Implicits: 0
+150 to Evasion Rating</Item>
<ItemSet id="1" title="Default"><Slot name="Ring 1" itemId="1"/></ItemSet></Items>
</PathOfBuilding2>"""


@unittest.skipUnless(os.environ.get("POB2_TEST_HOME"), "Set POB2_TEST_HOME to test the native engine")
class WeaponNativeTests(unittest.TestCase):
    def test_isolated_weapon_paths_and_costs(self):
        rt = Runtime(os.environ["POB2_TEST_HOME"])
        if rt.version in ("0.26.0", "0.27.0"):
            self.skipTest("Fixture targets PoB 0.28.1 weapon paths")
        scan = rt.worker(
            {
                "name": "Example",
                "xml": XML,
                "analysis": {
                    "modeName": "weapon_scan",
                    "weapon_set": 1,
                    "metrics": ["Evasion"],
                    "distance": 2,
                    "refunds": 1,
                },
            }
        )
        self.assertEqual(scan["gear"], {"Ring 1": 1})
        self.assertEqual(scan["points"]["unlockedSets"], 2)
        paths = scan["weapon"]["add"]
        rows = paths["rows"]
        self.assertEqual({row["set"] for row in rows}, {1})
        self.assertEqual({row["set"] for row in scan["common"]["add"]["rows"]}, {0})
        # Discover both initial branches from the current engine instead of pinning IDs.
        first = next(r for r in rows if r["points"] == 1 and r["delta"]["Evasion"] > 0)
        other = next(r for r in rows if r["points"] == 1 and not r["delta"]["Evasion"])
        parent = first["id"]
        child = next(r["id"] for r in rows if r["points"] == 2 and r["path"][0] == parent)
        start = first["root"]

        def replay(weapon_set, *plans, xml=XML):
            return rt.worker(
                {
                    "name": "Example",
                    "xml": xml,
                    "analysis": {"modeName": "weapon_check", "weapon_set": weapon_set},
                    "bundles": plans,
                }
            )["rows"]

        pair = {"refund": [], "add": [{"id": parent, "set": 1}, {"id": other["id"], "set": 2}]}
        cross = {"refund": [], "add": [{"id": parent, "set": 1}, {"id": child, "set": 2}]}
        base, blocked, illegal, left = replay(1, {"refund": [start], "add": []}, cross, pair)
        second, right = replay(2, pair)
        self.assertEqual(blocked["error"], "invalid_weapon_refund")
        self.assertEqual(illegal["error"], "invalid_weapon_path")
        self.assertEqual(base["nodes"], second["nodes"])
        self.assertEqual(left["nodes"], right["nodes"])
        self.assertEqual(left["nodes"], {**base["nodes"], str(parent): 1, str(other["id"]): 2})
        for result in (left, right):
            self.assertEqual(result["gear"], scan["gear"])
            self.assertEqual(result["points"]["bySet"], [1, 1, 0])
            self.assertEqual(result["points"]["used"], base["points"]["used"] + 1)
        gain = left["stats"]["Evasion"] - base["stats"]["Evasion"]
        self.assertEqual(gain, first["delta"]["Evasion"])
        self.assertEqual(right["stats"]["Evasion"], second["stats"]["Evasion"])

        # Moving an existing branch requires naming all its dependents.
        tree = (
            f'<Tree activeSpec="1"><Spec nodes="{parent},{child}" classInternalId="2" '
            f'ascendClassId="0" treeVersion="{paths["hero"]["treeVersion"]}"/></Tree>'
        )
        populated = XML.replace("</PathOfBuilding2>", tree + "</PathOfBuilding2>")
        move = {"refund": [parent, child], "add": [{"id": parent, "set": 2}, {"id": child, "set": 2}]}
        before, partial, after = replay(2, {"refund": [parent], "add": []}, move, xml=populated)
        self.assertEqual(partial["error"], "unlisted_weapon_dependency")
        self.assertEqual(after["points"]["bySet"], [0, 2, 0])
        self.assertEqual(after["anchors"][str(child)]["id"], parent)
        self.assertEqual(after["anchors"][str(child)]["set"], 2)
        self.assertEqual(after["points"]["used"], before["points"]["used"])
        self.assertEqual(after["stats"]["Evasion"], before["stats"]["Evasion"])
