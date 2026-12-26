"""Joint pool accounting, search, validation and replay without private build data."""

import unittest
from unittest.mock import Mock

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from test_tree_search import route, stats

from pob2_mcp.server import READ
from pob2_mcp.weapon_tree import register_weapon_tree


def power(rows):
    return {
        "rows": rows,
        "baseline": stats(100),
        "evaluated": len(rows),
        "matched": len(rows),
        "skipped": 0,
        "truncated": False,
    }


class WeaponTreeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.api = FastMCP("weapon")
        self.rt = Mock(version="0.28.1")
        self.rt.live.return_value = {"xml": '<PathOfBuilding2><Build level="40"/></PathOfBuilding2>'}
        self.rt.worker.side_effect = self.worker
        self.goals = [
            {"build": {"source": "live", "group": s, "weapon_set": s, "token": "a" * 32}, "weight": s}
            for s in (1, 2, 3)
        ]
        self.limit = 2
        self.modify = lambda row, s: None
        register_weapon_tree(self.api, self.rt, READ, character=False, live_export=True)

    def worker(self, payload, timeout):
        self.assertGreater(timeout, 0)
        q = payload["analysis"]
        s = q["weapon_set"]

        def compute(plan=None):
            nodes = {"9": 0, "11": 1, "12": 2, "13": 3}
            if plan:
                for n in plan["refund"]:
                    nodes.pop(str(n))
                for step in plan["add"]:
                    nodes[str(step["id"])] = step["set"]
            by = [list(nodes.values()).count(i) for i in [1, 2, 3]]
            common = list(nodes.values()).count(0)
            used = common + max(by)
            dps = 100 + (s * 10 if nodes.get(str(s)) == s else 0)
            row = {
                "points": {
                    "bySet": by,
                    "native": {"bySet": [v + 1 for v in by]},
                    "common": common,
                    "used": used,
                    "cap": 2,
                    "limit": self.limit,
                    "free": self.limit - used,
                    "level": 40,
                    "maxLimit": 120,
                    "ascendancy": 0,
                    "secondaryAscendancy": 0,
                    "unlockedSets": 3,
                    "sets": 3,
                },
                "selection": {"weaponSet": s},
                "nodes": nodes,
                "stats": stats(dps),
                "gear": {"Weapon": s},
                "names": nodes,
            }
            if plan:
                self.modify(row, s)
            return row

        if q["modeName"] == "weapon_scan":
            return {
                **compute(),
                "common": {"add": power([]), "refund": power([route(9, 0)])},
                "weapon": {"add": power([route(s, 10, set=s)]), "refund": power([])},
            }
        self.assertEqual(q["modeName"], "weapon_check")
        return {"rows": [compute()] + [compute(p) for p in payload["bundles"]]}

    async def call(self, **params):
        _, data = await self.api.call_tool("pob_optimize_weapon_tree", {"goals": self.goals, **params})
        return data

    async def test_one_shared_refund_funds_three_specialized_paths(self):
        data = await self.call()
        self.rt.live.assert_called_once_with({"mode": "trade_export", "token": "a" * 32})
        self.assertNotIn("a" * 32, str(data))
        best = data["rows"][0]
        self.assertEqual(best["plan"]["refund"], [9])
        self.assertEqual(best["pointsUsed"], 0)
        self.assertEqual(best["points"]["bySet"], [2, 2, 2])
        self.assertAlmostEqual(best["scorePercent"], 140 / 6)
        self.assertEqual([x["gainPercent"] for x in best["goals"]], [10, 20, 30])
        checked = await self.call(plans=[best["plan"]])
        self.assertEqual(checked["rows"][0]["inputIndex"], 1)
        self.assertFalse(checked["partialSearch"])
        self.assertFalse((await self.call(protect=[9]))["rows"])
        self.assertFalse((await self.call(lock_common=True))["rows"])

    async def test_unconfirmed_credit_never_silently_spent(self):
        self.limit = 1
        data = await self.call(points=2)
        self.assertEqual(data["ceiling"], 2)
        self.assertEqual(data["rows"], [])
        self.assertIn("confirm_total_points", data["review"][0]["reviewReasons"])
        confirmed = await self.call(bonus_points=1)
        self.assertEqual(confirmed["ceiling"], 2)
        self.assertEqual(confirmed["budget"]["limit"], 1)
        self.assertTrue(confirmed["rows"])
        self.assertFalse(confirmed["review"])

    async def test_every_goal_and_path_checked_after_replay(self):
        plan = {"refund": [9], "add": [{"id": 1, "set": 1}]}
        for key, sub, change, reason in (
            ("nodes", "12", 1, "path_changed"),
            ("selection", "weaponSet", 1, "selection_changed"),
            ("stats", "Dex", 1, "constraint:Dex"),
            ("stats", "MissingColdResist", 9, "constraint:MissingColdResist"),
            ("points", "cap", 3, "point_source_changed"),
            ("gear", "Weapon", 1, "equipment_changed"),
        ):

            def modify(row, s, k=key, name=sub, v=change):
                if s == 3:
                    row[k][name] = v

            self.modify = modify
            result = await self.call(plans=[plan])
            self.assertEqual(result["rejected"], {"3:" + reason: 1})
            self.assertFalse(result["rows"])
        self.modify = lambda row, s: row["stats"].update(TotalEHP=1499) if s == 2 else None
        data = await self.call(plans=[plan])
        self.assertEqual(data["review"][0]["reviewReasons"], ["2:ehp_loss"])
        self.assertFalse(data["rows"])
        self.assertTrue((await self.call(plans=[plan], max_ehp_loss_percent=1))["rows"])

    async def test_no_hidden_spend_or_unprotected_replay(self):
        gain = {"refund": [], "add": [{"id": 1, "set": 1}]}
        self.assertEqual((await self.call(plans=[gain]))["rejected"], {"1:point_budget": 1})
        self.limit = 3
        self.assertTrue((await self.call(plans=[gain], points=1))["rows"])
        swap = {"refund": [9], "add": [{"id": 1, "set": 1}]}
        self.assertEqual(
            (await self.call(plans=[swap], protect=[9]))["rejected"], {"1:protected_node": 1}
        )
        self.assertEqual(
            (await self.call(plans=[swap], lock_common=True))["rejected"], {"1:common_locked": 1}
        )
        self.assertEqual(
            (await self.call(plans=[swap], max_refund=0))["rejected"], {"1:change_limit": 1}
        )

    async def test_preflight_and_timeout(self):
        with self.assertRaises(ToolError):
            await self.call(goals=list(reversed(self.goals)))
        self.goals[1]["build"]["token"] = "b" * 32
        with self.assertRaises(ToolError):
            await self.call()
        self.rt.live.assert_not_called()
        self.goals[1]["build"]["token"] = "a" * 32
        with self.assertRaises(ToolError):
            await self.call(goals=self.goals[:2])
        self.rt.worker.side_effect = TimeoutError
        data = await self.call()
        self.assertTrue(data["truncated"])
        self.assertFalse(data["rows"])
        self.assertFalse(data["review"])

    async def test_shared_connector_is_paid_once_and_a_leaf_cannot_be_in_two_sets(self):
        def branch(payload, timeout):
            report = self.worker(payload, timeout)
            if payload["analysis"]["modeName"] == "weapon_scan":
                s = payload["analysis"]["weapon_set"]
                rows = [route(7, 5, set=s), route(s, 10, set=s, path=[7, s])]
                if s == 3:
                    rows.append(route(8, 9, set=s, path=[7, 8]))
                report["weapon"]["add"] = power(rows)
            else:
                for row in report["rows"]:
                    row["points"]["cap"] = 4
            if "points" in report:
                report["points"]["cap"] = 4
            return report

        self.limit = 5
        self.rt.worker.side_effect = branch
        data = await self.call(points=3, lock_common=True, max_refund=0)
        plan = data["rows"][0]["plan"]
        self.assertEqual([x["id"] for x in plan["add"]], [7, 3, 8])
        self.assertTrue(all(x["set"] == 3 for x in plan["add"]))
        self.assertEqual(data["noRefund"]["plan"], plan)

    async def test_utility_losses_are_explicit_even_with_positive_damage(self):
        def update(row, s):
            if s == 2:
                row["stats"].update(Cooldown=1, TotalDPS=99)

        self.modify = update
        plan = {"refund": [9], "add": [{"id": 1, "set": 1}]}
        data = await self.call(plans=[plan])
        self.assertFalse(data["rows"])
        self.assertEqual(data["review"][0]["reviewReasons"], ["2:metric_loss", "2:longer_cooldown"])
        self.assertEqual(data["review"][0]["goals"][1]["gainPercent"], -1)
