"""Socket plans spend common points and retain all previously equipped jewels."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from test_jewels import XML, jewel

from pob2_mcp.purchases import Scenario
from pob2_mcp.runtime import Runtime
from pob2_mcp.server import READ
from pob2_mcp.socket_paths import (
    Jewel,
    _candidates,
    _changed,
    _routes,
    optimize_socket_paths,
    register_socket_paths,
)

BUILD = {"source": "saved", "name": "Example", "group": 1, "config": 2}
GOAL = {"build": BUILD, "metric": "AverageDamage"}


class Paths(unittest.TestCase):
    def test_refund_limit_protected_and_independent_donors(self):
        goals = [Scenario.model_validate(GOAL)]
        path = {
            "path": [7, 8, 9],
            "attributes": [7],
            "node": 9,
            "names": ["Attribute", "Small", "Jewel"],
            "fromNode": 1,
            "fromName": "Root",
        }
        catalog = {"routes": [path]}
        donors = {(i, (i,)): {"name": str(i), "delta": {"AverageDamage": 0}} for i in [1, 2, 3, 4]}
        scan = [{"base": {"AverageDamage": 1}, "remove": donors}]
        report = {}

        def choices(points=0, cap=3, protect=()):
            return _routes(catalog, scan, goals, points, cap, set(protect), set(), "Strength", report)

        self.assertEqual(choices(cap=2), [])
        self.assertEqual(report["nearMissing"][0]["missing"], 1)
        self.assertEqual(choices(protect=[8]), [])
        self.assertEqual(report["nearMissing"][0]["reason"], "protected_path")
        r = choices()[0]
        self.assertEqual(r["refunded"], [2, 3, 4])
        self.assertEqual(r["pointsUsed"], 0)
        self.assertEqual(
            r["changes"][4], {"op": "tree", "action": "attribute", "attribute": "Strength", "node": 7}
        )
        self.assertEqual(choices(points=1)[0]["refunded"], [2, 3])
        self.assertEqual(choices(points=2)[0]["refunded"], [2])
        self.assertEqual(choices(points=3)[0]["refunded"], [])

    def test_change_rejects_promotions_socket_loss_and_wrong_cost(self):
        counts = {
            "bySet": [1, 2, 3],
            "cap": 24,
            "unlockedSets": 3,
            "limit": 100,
            "level": 90,
            "ascendancy": 8,
            "secondaryAscendancy": 0,
            "common": 80,
            "used": 83,
        }
        base = {
            "nodes": {"1": 0, "2": 3, "3": 0},
            "sockets": {"3": 11},
            "selection": {},
            "points": counts,
            "grants": [],
        }
        result = dict(base, nodes={"2": 3, "3": 0, "4": 0}, sockets={"3": 11, "4": 12})
        plan = {"allocated": [4], "refunded": [1], "node": 4, "pointsUsed": 0, "kind": "socket"}
        self.assertIsNone(_changed(base, result, plan))
        self.assertEqual(_changed(base, result, plan, open_only=True), "unexpected_socket")
        self.assertEqual(
            _changed(base, dict(result, sockets={"4": 12}), plan), "existing_socket_changed"
        )
        self.assertEqual(
            _changed(base, dict(result, nodes={"2": 0, "3": 0, "4": 0}), plan), "unexpected_tree_change"
        )
        self.assertEqual(
            _changed(base, dict(result, points=dict(counts, used=84)), plan), "point_budget_changed"
        )
        self.assertEqual(_changed(base, dict(result, grants=["a"]), plan), "granted_skills_changed")
        self.assertEqual(_changed(base, result, dict(plan, refunded=[2])), "invalid_refund")

    def test_filter_unique_warnings_and_budget(self):
        item = {"limitKey": "Unique", "limit": 1, "valid": [4]}
        catalog = {
            "current": {"1": item},
            "candidates": [item, {"error": "unparsed_mods"}, {"valid": [4]}, {"valid": [4]}],
        }
        report = {}
        available = _candidates(
            catalog,
            [
                Jewel(key="a", id=2),
                Jewel(key="b", id=3),
                Jewel(key="c", text=jewel(30), cost=2),
                Jewel(key="d", text=jewel(20), cost=1),
            ],
            1,
            report,
        )
        self.assertEqual(available, {3: {4}})
        self.assertEqual(
            report["excluded"], {"a": "jewel_limit", "b": "unparsed_mods", "c": "over_budget"}
        )

    def test_one_source_timeout_and_missing_points(self):
        g = Scenario.model_validate(GOAL)
        rt = Mock()
        with self.assertRaisesRegex(ValueError, "free common points"):
            optimize_socket_paths(rt, [g])
        with self.assertRaisesRegex(ValueError, "one build"):
            optimize_socket_paths(
                rt, [g, Scenario.model_validate({"build": dict(BUILD, name="Other")})], points=1
            )
        rt.worker.side_effect = TimeoutError
        with patch("pob2_mcp.socket_paths.pin_snapshot", return_value=({}, {})):
            report = optimize_socket_paths(rt, [g], points=1)
        self.assertEqual(report["decision"], "incomplete")
        self.assertTrue(report["truncated"])
        self.assertEqual(report["rows"], [])
        self.assertEqual(report["frontier"], [])
        rt.live.assert_not_called()


@unittest.skipUnless(os.environ.get("POB2_TEST_HOME"), "Set POB2_TEST_HOME to test the native engine")
class NativeSocketPlans(unittest.IsolatedAsyncioTestCase):
    async def test_exact_common_refund_and_equipping_against_native_for_two_goals(self):
        with tempfile.TemporaryDirectory() as tmp:
            rt = Runtime(os.environ["POB2_TEST_HOME"], Path(tmp))
            if rt.version in ("0.26.0", "0.27.0"):
                self.skipTest("Jewel paths use the 1.0 tree")
            # Leave one branch missing its notable + socket, and another with a spare leaf.
            xml = XML.replace(",33989,63759,", ",22049,")
            path = Path(tmp) / "Example.xml"
            path.write_bytes(xml.encode())
            api = FastMCP("socket paths")
            register_socket_paths(api, rt, READ, character=False, live_export=False)
            options = {
                "goals": [GOAL, {"build": dict(BUILD, config=1), "metric": "TotalDPS", "weight": 0.5}],
                "points": 1,
                "max_refund": 1,
                "target_nodes": [33989],
                "budget": 2,
                "final_limit": 6,
                "candidates": [
                    {"key": "own", "id": 2},
                    {"key": "buy", "text": jewel(100), "cost": 2},
                    {
                        "key": "unknown",
                        "text": jewel(200) + "\nA deliberately unsupported test modifier",
                    },
                    {"key": "expensive", "text": jewel(300), "cost": 3},
                ],
            }
            _, r = await api.call_tool("pob_optimize_socket_paths", options)
            self.assertFalse(r["submitted"])
            self.assertEqual(r["coverage"]["reachable"], [33989])
            self.assertEqual(r["coverage"]["screened"], 2)
            self.assertEqual(r["excluded"], {"unknown": "unparsed_mods", "expensive": "over_budget"})
            self.assertIsNotNone(r["bestByKind"]["branch"])
            self.assertEqual(r["bestByKind"]["keep"]["scorePercent"], 0)
            choice = r["bestByKind"]["socket"]
            self.assertEqual(choice["key"], "buy")
            self.assertEqual(choice["allocated"], [63759, 33989])
            self.assertEqual(choice["refunded"], [22049])
            self.assertEqual(choice["cost"], 2)
            self.assertEqual(choice["left"], 0)
            self.assertEqual(choice["goals"][0]["delta"]["TotalEHP"], 0)
            for i, goal in enumerate(r["goals"]):
                ref = rt.evaluate(
                    "Example",
                    changes=[
                        {"op": "tree", "action": "remove", "node": 22049},
                        {"op": "tree", "action": "allocate", "node": 33989},
                        {"op": "equip", "slot": "Jewel 33989", "text": jewel(100)},
                    ],
                    analysis={"modeName": "purchases", "group": 1, "config": 2 - i},
                )
                self.assertAlmostEqual(
                    ref["stats"][goal["metric"]],
                    goal["base"] + choice["goals"][i]["delta"][goal["metric"]],
                )
            self.assertEqual(path.read_bytes(), xml.encode())
            with self.assertRaises(ToolError):
                await api.call_tool("pob_optimize_socket_paths", dict(options, max_refund=4))
            self.assertEqual(list(path.parent.iterdir()), [path])
