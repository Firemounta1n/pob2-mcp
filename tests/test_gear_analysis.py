"""Regression tests for the free baseline, placement coverage and receipt binding."""

import hashlib
import os
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from pob2_mcp.budget import Pick, _include_staged, summarize
from pob2_mcp.gear_coverage import audit_coverage, budget_coverage
from pob2_mcp.gear_packages import arrangements, exclude_unchanged, ring_pool
from pob2_mcp.gear_positions import placements, ring_layouts
from pob2_mcp.models import Equip
from pob2_mcp.runtime import Runtime
from pob2_mcp.server import create

LEFT = "Ring 1"
RIGHT = "Ring 2"
RINGS = {LEFT: "old-a", RIGHT: "old-b"}


def ring(key, slot=LEFT, listing=None):
    return Pick(key, Decimal(1), [Equip(op="equip", slot=slot, text="Rarity: Rare\n" + key)], listing)


class GearPlacement(unittest.TestCase):
    def test_permutation_and_mirrored_hands(self):
        names = {
            **RINGS,
            "Weapon 1": "a",
            "Weapon 2": "b",
            "Weapon 1 Set 3": "t",
            "Weapon 2 Set 3": "t",
        }
        moves, capped = placements(names)
        self.assertEqual(len(moves), 3)
        self.assertFalse(capped)
        self.assertIn({LEFT: RIGHT, RIGHT: LEFT}, moves)
        self.assertNotIn("Weapon 1 Set 3", {k for move in moves for k in move})
        self.assertEqual(placements(names, [RIGHT]), ([{LEFT: RIGHT, RIGHT: LEFT}], False))
        self.assertEqual(placements(names, limit=1)[1], True)

    def test_real_copies_only(self):
        self.assertEqual(len(list(ring_layouts(RINGS, ["new"]))), 4)
        self.assertEqual(len(list(ring_layouts(RINGS, ["a", "b"]))), 2)
        self.assertEqual(len(list(ring_layouts({**RINGS, "Ring 3": "c"}, ["n"]))), 18)
        layouts = list(arrangements((ring("cold"),), RINGS, False))
        self.assertEqual(len(layouts), 4)
        self.assertTrue(all(sum(p.cost for p in combo) == 1 for combo in layouts))
        for combo in layouts:
            changes = [c.slot for p in combo for c in p.changes]
            self.assertEqual(len(set(changes)), len(changes))
        self.assertEqual(len(list(arrangements((ring("a"), ring("b")), RINGS, False))), 2)

    def test_identity_across_search_slots(self):
        source = {"key": "receipt", "slot": LEFT, "run_id": "run"}
        both = ring_pool([source], RINGS, False)
        self.assertEqual([x["slot"] for x in both], [LEFT, RIGHT])
        self.assertEqual(both[1]["receiptSlot"], LEFT)
        self.assertEqual(ring_pool(both, RINGS, False), both)
        self.assertEqual(ring_pool([source], RINGS, True), [source])
        layouts = list(arrangements((ring("n", listing=source),), RINGS, False))
        self.assertTrue(all(c[0].listing["receiptSlot"] == LEFT for c in layouts))
        self.assertEqual(len(list(arrangements((ring("n", listing=source),), RINGS, True))), 1)
        self.assertNotIn("receiptSlot", source)

    def test_gain_relative_to_one_best_free_combination(self):
        def row(name, price, gains):
            return {
                "keys": [name],
                "costs": {name: price},
                "cost": price,
                "categories": ["equipment"],
                "scorePercent": sum(gains) / 2,
                "_replay": [{"op": "equip", "slot": name}],
                "goals": [{"gainPercent": v, "delta": {"Life": v * 2}} for v in gains],
            }

        out = {
            "rows": [row("other", 0, [2, 6]), row("swap", 0, [10, 0]), row("buy", 20, [18, 1])],
            "manualReview": [],
        }
        summarize(out, [Decimal(0), Decimal(20)], Decimal(20), 5)
        self.assertEqual(out["decision"], "free")
        self.assertEqual(out["decisionBasis"]["pendingCost"], 0)
        self.assertEqual(out["freeReplay"]["keys"], ["swap"])
        a, b = out["current"]["best"]["gainVsFreePercent"]
        self.assertAlmostEqual(a, 100 * 8 / 110)
        self.assertAlmostEqual(b, 1)
        self.assertEqual(out["rows"][0]["goals"][0]["deltaVsFree"]["Life"], 16)

    def test_no_repurchase_of_staged_fixed_slot(self):
        belt = {"slot": "Belt", "raw": "Rare\r\nPaid"}
        new = {"slot": "Belt", "raw": "Rare\nBetter"}
        ring = {"slot": "Ring 1", "raw": "Rare\nTwin"}
        texts = {"Belt": "Rare\nPaid\n", "Ring 1": "Rare\nTwin"}
        self.assertEqual(exclude_unchanged([belt, new, ring], texts), [new, ring])

    def test_replay_includes_paid_baseline_once(self):
        belt = {"op": "equip", "slot": "Belt", "id": 2}
        boots = {"op": "equip", "slot": "Boots", "id": 3}
        ring = {"op": "equip", "slot": "Ring 1", "id": 4}
        replacement = {"op": "equip", "slot": "Belt", "id": 5}
        gem = {"op": "skill", "group": 1, "gem": 1, "level": 21}
        paid = {"changes": [replacement, gem]}
        owned = {"changes": [ring]}
        _include_staged({"freeReplay": owned, "current": {"replay": paid}}, [belt, boots])
        self.assertEqual(paid["fromOriginal"], [gem, boots, replacement])
        self.assertEqual(paid["after_equipping"], [boots, replacement])
        self.assertEqual(owned["fromOriginal"], [belt, boots, ring])
        self.assertEqual(paid["changes"], [replacement, gem])

    def test_coverage_never_counts_a_draft_as_a_market_check(self):
        out = {
            "stage": "searches",
            "inventory": {"slots": [{"slot": k, "state": "equipped"} for k in RINGS]},
            "affixCoverage": {"controlErrors": {}, "slots": {LEFT: {"generated": 1, "eligible": 2}}},
            "effects": [{"slot": LEFT, "valuePercent": None}],
            "searches": {"slots": [{"slot": LEFT, "directions": [{}]}]},
        }
        audit_coverage(out, [LEFT])
        self.assertFalse(out["coverage"]["marketChecked"])
        self.assertEqual(out["coverage"]["measured"], 0)
        self.assertIn("probe_limit", out["coverage"]["slots"][0]["gaps"])
        self.assertIn(RIGHT, out["coverage"]["incompleteSlots"])
        out.update(
            rows=[],
            replacedWarnings={},
            warnings=[],
            truncated=False,
            budget=20,
            manualReview=[],
            cache={
                "runs": [
                    {
                        "slots": {LEFT: 5},
                        "missingSlots": [],
                        "cappedSlots": [LEFT],
                        "stale": False,
                        "budget": 20,
                    }
                ]
            },
        )
        budget_coverage(out, RINGS, [], True)
        self.assertTrue(out["coverage"]["slots"][LEFT]["limitedReceipt"])
        self.assertEqual(out["coverage"]["uncheckedMarketSlots"], [RIGHT])
        self.assertTrue(out["coverage"]["partial"])


class AnalysisTool(unittest.IsolatedAsyncioTestCase):
    @unittest.skipUnless(os.environ.get("POB2_TEST_HOME"), "Native PoB required")
    async def test_real_belt_and_ring_orders(self):
        from test_trade_screen import SELECT, XML, ring

        belt = (
            "Rarity: RARE\nTest Clasp\nUtility Belt\nItem Level: 80\nImplicits: 0\n"
            "15% increased bonuses gained from left Equipped Ring"
        )
        xml = XML.replace(
            '<ItemSet id="1">',
            f'<Item id="4">{ring(98)}</Item>'
            f'<Item id="5">{belt}</Item><ItemSet id="1">'
            '<Slot name="Ring 2" itemId="4"/><Slot name="Belt" itemId="5"/>',
        )
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "Rings.xml"
            path.write_text(xml, encoding="utf-8")
            rt = Runtime(os.environ["POB2_TEST_HOME"], Path(folder))
            api = create(rt)
            goals = [{"build": {"source": "saved", "name": "Rings", **SELECT}, "metric": "Life"}]
            _, report = await api.call_tool(
                "pob_analyze_gear",
                {
                    "goals": goals,
                    "budget": 25,
                    "slots": [LEFT, RIGHT],
                },
            )
            self.assertEqual(report["bestFree"]["move"], {LEFT: RIGHT, RIGHT: LEFT})
            self.assertGreater(report["coverage"]["measured"], 0)
            self.assertTrue(report["coverage"]["directions"])
            _, chosen = await api.call_tool(
                "pob_optimize_budget",
                {
                    "goals": goals,
                    "budget": 25,
                    "options": [
                        {
                            "key": "new",
                            "cost": 25,
                            "changes": [{"op": "equip", "slot": LEFT, "text": ring(90)}],
                        }
                    ],
                },
            )
            self.assertEqual(chosen["relativeTo"], "best_free")
            self.assertGreater(chosen["bestFree"]["scorePercent"], 0)
            self.assertEqual(chosen["current"]["best"]["destinations"]["new"], [RIGHT])
            self.assertLess(
                chosen["current"]["best"]["gainVsFreePercent"][0],
                chosen["current"]["best"]["scorePercent"],
            )
            self.assertEqual(path.read_text(encoding="utf-8"), xml)

    async def test_saved_inventory_does_not_invoke_native_or_trade(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            (home / "manifest.xml").write_text('<PoBVersion><Version number="0.28.1"/></PoBVersion>')
            rt = Runtime(home, home)
            xml = b'<PathOfBuilding2><Build/><Items><Item id="1">Rarity: NORMAL\nIron Ring</Item><Slot name="Ring 1" itemId="1"/></Items></PathOfBuilding2>'
            (home / "Hero.xml").write_bytes(xml)
            args = {
                "goals": [{"build": {"source": "saved", "name": "Hero", "group": 1}}],
                "stage": "inventory",
            }
            with (
                patch.object(rt, "worker", side_effect=AssertionError),
                patch.object(rt, "live", side_effect=AssertionError),
            ):
                _, report = await create(rt).call_tool("pob_analyze_gear", args)
            self.assertEqual(report["inventory"]["coverage"]["equipped"], [LEFT])
            self.assertEqual(report["snapshotSha256"], hashlib.sha256(xml).hexdigest())
            self.assertFalse(report["submitted"])
            self.assertEqual((home / "Hero.xml").read_bytes(), xml)
