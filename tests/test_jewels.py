"""Independent socket moves, budget and native replays for passive jewels."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from mcp.server.fastmcp.exceptions import ToolError
from test_combat_inputs import XML as SPELL

from pob2_mcp.jewels import Board, Jewel, candidates_for
from pob2_mcp.runtime import Runtime
from pob2_mcp.server import create


def jewel(damage):
    return f"Rarity: RARE\nTest Jewel\nRuby\nItem Level: 35\nImplicits: 0\n{damage}% increased Spell Damage"


XML = SPELL.decode().replace(
    "</PathOfBuilding2>",
    f"""
<Tree activeSpec="1"><Spec nodes="31683,12611,44204,33729,45712,65009,60505,6772,16460,43746,38143,56651,33989,63759,24401,23608,6951,35901,63888,28050" classInternalId="2" ascendClassId="0" treeVersion="1_0">
<Sockets><Socket nodeId="31683" itemId="1"/></Sockets></Spec></Tree>
<Items activeItemSet="1"><Item id="1">{jewel(10)}</Item>
<Item id="2">{jewel(20)}</Item><ItemSet id="1"></ItemSet></Items>
</PathOfBuilding2>""",
)


class Boards(unittest.TestCase):
    def test_unknown_original_can_only_stay_or_be_replaced_for_manual_review(self):
        catalog = {
            "current": {"1": {"valid": [10, 20], "error": "unparsed_mods"}},
            "sockets": {"10": 1, "20": 0},
            "candidates": [{"valid": [10, 20]}],
        }
        items = [Jewel(key="a", text=jewel(30), cost=1)]
        self.assertEqual(Board(catalog, items, [], 1).locked, {10: "unparsed_mods"})
        board = Board(catalog, items, [], 1, True)
        self.assertNotIn(1, board.options[1])
        self.assertEqual(board.removed_opaque((-1, 0)), [10])
        self.assertEqual(board.removed_opaque((1, -1)), [])
        self.assertEqual(Board(catalog, items, [10], 1, True).nodes, [20])

    def board(self, locked=(), budget=0.3):
        ruby = {"valid": [10, 20]}
        limited = {**ruby, "limitKey": "one", "limit": 1}
        catalog = {
            "current": {"1": ruby, "2": limited},
            "sockets": {"10": 1, "20": 2},
            "candidates": [ruby, ruby, limited, {"error": "unparsed_mods"}, {"valid": [20]}],
        }
        items = [
            Jewel(key=str(i), text=jewel(i), cost=c) for i, c in enumerate([0.1, 0.2, 0.3, 0.1, 0.4])
        ]
        return Board(catalog, items, locked, budget)

    def test_exact_costs_and_uniqueness(self):
        board = self.board()
        plans = board.enumerate(100)
        self.assertIn((-1, -2), plans)
        self.assertIn((2, 1), plans)
        self.assertIn((1, -3), plans)
        self.assertNotIn((-3, 2), plans)
        self.assertNotIn((-3, -1), plans)
        self.assertNotIn((-1, -1), plans)
        self.assertEqual(board.unusable, {"3": "unparsed_mods", "4": "over_budget"})
        self.assertEqual([x.get("id") for x in board.changes((2, 1))], [0, 0, 2, 1])
        self.assertFalse(board.matches((2, 1), {"10": 1, "20": 2}))
        self.assertTrue(board.matches((2, 1), {"10": 2, "20": 1}))

    def test_budgeted_joint_search_and_locks(self):
        b = self.board()
        self.assertIsNone(b.enumerate(1))
        self.assertEqual(b.shortlist({(0, -1): 1, (1, -2): 2}, 1), [(-1, -2)])
        x = self.board([20])
        self.assertNotIn((-3,), x.enumerate(10))
        self.assertNotIn((2,), x.enumerate(10))
        with self.assertRaises(ValueError):
            self.board([30])

    def test_mixed_receipts_and_duplicate_key(self):
        first = Mock(source="live", token="a" * 32, sha256=None)
        rt = Mock()
        rt.live.return_value = {
            "hero": {"trade": "ready", "lastLeague": "league", "token": first.token}
        }
        rt.root = Path(".")
        offer = {"run_id": "run", "key": "x", "receivedAt": 1, "price": 0.2, "raw": jewel(20)}
        rows = [dict(offer, slot=slot) for slot in ["Jewel 10", "Jewel 20", "Ring 1"]]
        info = {"warnings": []}
        cache = {"runs": [{"run_id": "run", "link_locale": None, "rules": None}], "warnings": []}
        with patch("pob2_mcp.jewels.load_runs", return_value=(rows, cache)):
            args = ({"run"}, "div", 1, None, False, None, info)
            items, receipts, _ = candidates_for(rt, first, False, True, [], *args)
            self.assertEqual([i.key for i in items], ["x"])
            self.assertEqual(list(receipts), ["x"])
            self.assertEqual(info["cache"]["duplicateJewelListings"], 1)
            self.assertEqual(info["cache"]["skippedNonJewelSlots"], {"Ring 1": 1})
            with self.assertRaisesRegex(ValueError, "one key|One key"):
                candidates_for(rt, first, False, True, items, *args)

    def test_non_jewels_and_duplicate_ids(self):
        with self.assertRaises(ValueError):
            candidates_for(
                Mock(),
                None,
                False,
                False,
                [Jewel(key="a", id=2), Jewel(key="b", id=2)],
                [],
                "div",
                0,
                None,
                False,
                None,
                {},
            )
        with self.assertRaises(ValueError):
            Jewel(key="a", id=2, text=jewel(20))
        with self.assertRaises(ValueError):
            Jewel(key="equipped:1", id=1)
        with self.assertRaises(ValueError):
            Jewel(key="a", text=jewel(20) + "\nUnique ID: test")


@unittest.skipUnless(os.environ.get("POB2_TEST_HOME"), "Set POB2_TEST_HOME to test the native engine")
class JointJewels(unittest.IsolatedAsyncioTestCase):
    async def test_unparsed_original_removal_is_never_an_upgrade(self):
        with tempfile.TemporaryDirectory() as tmp:
            rt = Runtime(os.environ["POB2_TEST_HOME"], Path(tmp))
            if rt.version in ("0.26.0", "0.27.0"):
                self.skipTest("Jewel paths use the 1.0 tree")
            raw = XML.replace(jewel(10), jewel(10) + "\nA deliberately unsupported test modifier")
            path = Path(tmp) / "Example.xml"
            path.write_bytes(raw.encode())
            api = create(rt)
            opts = {
                "goals": [
                    {
                        "build": {"source": "saved", "name": "Example", "group": 1, "config": 2},
                        "metric": "AverageDamage",
                    }
                ],
                "locked_nodes": [33989],
                "review_unparsed_originals": True,
                "candidates": [{"key": "own", "id": 2}],
            }
            _, report = await api.call_tool("pob_optimize_jewels", opts)
            self.assertEqual(report["decision"], "manual_review")
            self.assertEqual(report["rows"], [])
            self.assertEqual(report["frontier"], [])
            self.assertEqual(report["manualReview"][0]["unmodeledNodes"], [31683])
            self.assertIn("unsupported test modifier", report["sockets"][0]["unparsed"][0])
            self.assertEqual(path.read_bytes(), raw.encode())

    async def test_empty_passive_socket_and_move(self):
        with tempfile.TemporaryDirectory() as tmp:
            rt = Runtime(os.environ["POB2_TEST_HOME"], Path(tmp))
            if rt.version in ("0.26.0", "0.27.0"):
                self.skipTest("Jewel paths use the 1.0 tree")
            path = Path(tmp) / "Example.xml"
            path.write_bytes(XML.encode())
            api = create(rt)
            build = {"source": "saved", "name": "Example", "group": 1, "config": 2}
            opts = {
                "goals": [{"build": build, "metric": "AverageDamage"}],
                "candidates": [
                    {"key": "own", "id": 2},
                    {"key": "buy", "text": jewel(30), "cost": 2},
                    {
                        "key": "gear",
                        "text": "Rarity: RARE\nTest\nIron Ring\nItem Level: 35\nImplicits: 0\n+20 to maximum Life",
                    },
                ],
                "budget": 2,
                "final_limit": 3,
            }
            _, report = await api.call_tool("pob_optimize_jewels", opts)
            self.assertEqual(report["decision"], "upgrade")
            self.assertEqual(report["editableNodes"], [31683, 33989])
            self.assertEqual(report["excluded"]["gear"], "not_a_passive_jewel")
            self.assertTrue(report["truncated"])
            self.assertEqual([r["cost"] for r in report["frontier"]], [0, 2])
            best = report["rows"][0]
            self.assertEqual(set(best["keys"]), {"own", "buy"})
            self.assertEqual(best["left"], 0)
            ref = rt.evaluate(
                "Example",
                changes=[
                    {"op": "equip", "slot": "Jewel 31683", "id": 2},
                    {"op": "equip", "slot": "Jewel 33989", "text": jewel(30)},
                ],
                analysis={"modeName": "purchases", "group": 1, "config": 2},
            )
            self.assertAlmostEqual(
                ref["stats"]["AverageDamage"],
                report["goals"][0]["base"] + best["goals"][0]["delta"]["AverageDamage"],
            )
            _, moves = await api.call_tool("pob_optimize_jewels", {"goals": opts["goals"]})
            self.assertEqual(moves["decision"], "keep")
            self.assertTrue(moves["exhaustive"])
            self.assertEqual(moves["rows"][0]["keys"], [None, "equipped:1"])
            self.assertEqual(path.read_bytes(), XML.encode())
            self.assertEqual(list(path.parent.iterdir()), [path])
            with self.assertRaises(ToolError):
                await api.call_tool(
                    "pob_optimize_jewels",
                    {**opts, "goals": [*opts["goals"], {"build": {**build, "name": "Other"}}]},
                )
