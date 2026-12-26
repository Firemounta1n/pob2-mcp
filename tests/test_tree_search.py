"""Bounded shared-tree optimization fixtures. No player or account data."""

import unittest
from unittest.mock import Mock

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError

from pob2_mcp.server import READ
from pob2_mcp.tree_search import register_tree_search


def stats(dps):
    return {
        "TotalDPS": dps,
        "Life": 1200,
        "TotalEHP": 1500,
        "FireResistTotal": 80,
        "ColdResistTotal": 77,
        "LightningResistTotal": 79,
        "ChaosResistTotal": 55,
        "MissingFireResist": 0,
        "MissingColdResist": 0,
        "MissingLightningResist": 0,
        "MissingChaosResist": 20,
        "Str": 30,
        "Dex": 30,
        "Int": 30,
        "ReqStr": 20,
        "ReqDex": 20,
        "ReqInt": 20,
        "Spirit": 0,
        "Mana": 0,
    }


def route(node, gain, **fields):
    return {
        "id": node,
        "path": [node],
        "name": str(node),
        "kind": "Normal",
        "set": 0,
        "delta": {"TotalDPS": gain, "TotalEHP": 0},
        **fields,
    }


class TreeSearchTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.api = FastMCP("tree-search")
        self.runtime = Mock()
        self.xml = '<PathOfBuilding2><Build level="40"/></PathOfBuilding2>'
        self.runtime.live.return_value = {"xml": self.xml}
        self.runtime.version = "0.28.1"
        self.runtime.worker.side_effect = self.worker
        self.build = {"source": "live", "group": 1, "token": "a" * 32}
        register_tree_search(self.api, self.runtime, READ, character=False, live_export=True)

    def worker(self, payload, timeout):
        self.assertGreater(timeout, 0)
        self.assertEqual(payload["xml"], self.xml)
        opts = payload["analysis"]
        selection = {"group": opts["group"]}
        first = opts["group"] == 1
        if opts["modeName"] == "power":
            self.assertEqual(opts["scope"], "common")
            if opts["mode"] == "allocated":
                rows = [route(8, -1), route(7, 20), route(6, 35, protectedPath=True)]
            else:
                rows = [
                    route(1, 10 if first else 1),
                    route(2, 2 if first else 12),
                    route(3, 50, hasChoice=True),
                    route(4, 70, kind="Keystone"),
                    route(5, 90, set=1),
                ]
            return {
                "rows": rows,
                "evaluated": len(rows),
                "skipped": 0,
                "truncated": False,
                "baseline": {"TotalDPS": 100, "TotalEHP": 1500},
                "selection": selection,
            }
        self.assertEqual(opts["modeName"], "bundles")
        rows = [{"selection": selection, "nodes": {"7": 0, "8": 0}, "stats": stats(100)}]
        for actions in payload["bundles"]:
            node = actions[-1]["node"]
            self.assertIn(node, [1, 2])
            actual = 112 if (node == 2) == first else 102
            nodes = {"7": 0, str(node): 0}
            if len(actions) > 1:
                self.assertEqual(actions[0], {"op": "tree", "node": 8, "action": "remove"})
                actual -= 1
            else:
                nodes["8"] = 0
            rows.append({"selection": selection, "nodes": nodes, "stats": stats(actual)})
        return {"rows": rows}

    async def call(self, **params):
        _, data = await self.api.call_tool(
            "pob_optimize_tree", {"build": self.build, "protect": [7], **params}
        )
        return data

    async def test_weighted_exact_swaps_use_one_snapshot(self):
        data = await self.call(additional=[{"build": {**self.build, "group": 2}, "weight": 3}])
        self.runtime.live.assert_called_once_with({"mode": "trade_export", "token": "a" * 32})
        self.assertEqual(data["verified"], 2)
        best = data["rows"][0]
        self.assertEqual(best["refunded"], [8])
        self.assertEqual(best["allocated"], [1])
        self.assertAlmostEqual(best["scorePercent"], 8.5)
        self.assertNotIn("token", str(data))

    async def test_point_only_and_missing_or_illegal_changes(self):
        result = await self.call(points=1, max_refund=0)
        self.assertEqual(result["rows"][0]["refunded"], [])
        self.assertEqual(result["rows"][0]["allocated"], [2])

        def bad(payload, timeout):
            report = self.worker(payload, timeout)
            if "bundles" in payload:
                report["rows"][1]["nodes"]["9"] = 1
                report["rows"][2]["stats"]["MissingColdResist"] = 12
            return report

        self.runtime.worker.side_effect = bad
        result = await self.call(points=1, max_refund=0)
        self.assertEqual(result["rows"], [])
        self.assertEqual(
            result["rejected"], {"specialized_points": 1, "constraint:MissingColdResist": 1}
        )

    async def test_identity_deadline_and_access(self):
        with self.assertRaises(ToolError):
            await self.call(additional=[{"build": {**self.build, "token": "b" * 32}}])
        with self.assertRaises(ToolError):
            await self.call(points=0, max_refund=0)
        self.runtime.live.assert_not_called()
        self.runtime.worker.side_effect = TimeoutError()
        data = await self.call()
        self.assertTrue(data["truncated"])
        self.assertFalse(data["rows"])

    async def test_exact_context_and_paths_override_predictions(self):
        def changed(payload, timeout):
            report = self.worker(payload, timeout)
            if "bundles" in payload:
                report["rows"][1]["selection"] = {"group": 2}
                report["rows"][2]["nodes"] = {"7": 0, "9": 0}
            return report

        self.runtime.worker.side_effect = changed
        data = await self.call()
        self.assertEqual(data["rows"], [])
        self.assertEqual(data["rejected"], {"selection_changed": 1, "path_changed": 1})

    async def test_no_recommendations_below_requested_floor(self):
        data = await self.call(rules={"minimums": {"Life": 1201}})
        self.assertEqual(data["rows"], [])
        self.assertEqual(data["rejected"], {"constraint:Life": 2})
