"""Cross-category budget fixture with complete detached replays and no external searches."""

import os
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import test_trade_optimizer as fixture
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from test_jewels import XML as JEWELS
from test_jewels import jewel
from test_purchases import BASE, HELM, RAPID, XML
from test_trade_cache import HERO, offer
from test_trade_screen import SELECT, WAND, ring

from pob2_mcp.budget import (
    BudgetOption,
    Pick,
    compatible,
    manual_picks,
    market_priority,
    register_budget,
    schedule,
    summarize,
)
from pob2_mcp.models import Equip
from pob2_mcp.runtime import Runtime
from pob2_mcp.server import READ

ACTIVE = {"op": "skill", "group": 1, "gem": 1, "level": 10, "quality": 10}
OPTS = [
    {"key": "active", "changes": [ACTIVE], "cost": 0.1},
    {"key": "support", "changes": [RAPID], "cost": 0.2},
]


def api(rt, live=False):
    s = FastMCP("budget fixture")
    register_budget(s, rt, READ, character=False, live_export=live)
    return s


class Budget(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        (home / "manifest.xml").write_text('<PoBVersion><Version number="0.28.1"/></PoBVersion>')
        self.rt = Runtime(home)
        self.rt.builds.mkdir()
        (self.rt.builds / "Example.xml").write_bytes(XML)
        self.api = api(self.rt)
        self.params = {"goals": [{"build": BASE}], "budget": 0.3, "options": OPTS}

    async def test_validation_precedes_worker(self):
        with patch.object(self.rt, "worker") as worker:
            for kw in [
                {"goals": [{"build": BASE}, {"build": dict(BASE, name="Other")}]},
                {"run_ids": ["0" * 24]},
                {"slot_costs": {"Ring 1": 0.1}},
                {"options": OPTS * 2},
                {"options": [dict(OPTS[0], changes=[dict(ACTIVE, name="Different")])]},
                {"options": [dict(OPTS[0], changes=[dict(ACTIVE, level=99)])]},
                {
                    "options": [
                        dict(OPTS[0], changes=[dict(HELM, text="Rarity: Rare\nUnique ID: example")])
                    ]
                },
                {
                    "options": [
                        dict(
                            OPTS[0],
                            changes=[
                                {
                                    "op": "tree",
                                    "action": "attribute",
                                    "attribute": "Intelligence",
                                    "node": 80,
                                }
                            ],
                        )
                    ]
                },
                {"max_picks": 4},
                {"tiers": [-1]},
            ]:
                with self.subTest(kw=kw), self.assertRaises(ToolError):
                    await self.api.call_tool("pob_optimize_budget", dict(self.params, **kw))
            worker.assert_not_called()

    async def test_no_result_on_timeout(self):
        with patch.object(self.rt, "worker", side_effect=TimeoutError):
            _, out = await self.api.call_tool("pob_optimize_budget", self.params)
        self.assertEqual(out["decision"], "incomplete")
        self.assertTrue(out["truncated"])
        self.assertFalse(out["rows"] or out["frontier"])

    def test_usable_gear_is_not_displaced_by_resist_failures(self):
        unknown = {"Weapon 1": ["unparsed rune"]}
        invalid = {
            "blocked": "constraint:MissingFireResist",
            "group": [{"slot": "Ring 1"}],
            "score": 30,
            "total": 3,
        }
        weapon = {"blocked": None, "group": [{"slot": "Weapon 1"}], "score": 6, "total": 10}
        ready = {**invalid, "blocked": None, "score": 1}
        self.assertLess(market_priority(weapon, unknown), market_priority(invalid, unknown))
        self.assertLess(market_priority(ready, unknown), market_priority(weapon, unknown))

    def test_strict_identity_slot_and_budget(self):
        active, support = manual_picks([BudgetOption(**o) for o in OPTS], [])
        manual = [active, support, Pick("another", Decimal("0.1"), support.changes)]
        entries, capped = schedule(manual, [], [Decimal("0.3")], Decimal("0.3"), 3, 10)
        self.assertFalse(capped)
        self.assertEqual(len(entries), 5)
        self.assertTrue(all(cost <= Decimal("0.3") for _, cost in entries))
        data = {
            "key": "a" * 40,
            "slot": "Jewel 112",
            "total": Decimal("1.2"),
            "raw": jewel(30),
            "name": "Ruby",
            "selector": {},
        }
        action = Equip(op="equip", slot="Jewel 222", text=data["raw"])
        with self.assertRaisesRegex(ValueError, "preparation"):
            manual_picks([BudgetOption(key="path", cost=1, changes=[action])], [data])
        linked = manual_picks([BudgetOption(key="path", cost=1.2, changes=[action])], [data])[0]
        self.assertFalse(
            compatible(
                [
                    linked,
                    Pick(
                        "source",
                        Decimal("1.2"),
                        [action.model_copy(update={"slot": "Jewel 112"})],
                        data,
                    ),
                ]
            )
        )
        with self.assertRaisesRegex(ValueError, "Unknown"):
            manual_picks(
                [BudgetOption(key="bad", cost=1.2, changes=[action], listing_key="c" * 40)], [data]
            )

    def test_savings_use_free_baseline_no_resale_credit(self):
        issue = lambda k, c, p: {
            "keys": [k],
            "costs": {k: c},
            "categories": ["support"],
            "cost": c,
            "scorePercent": p,
        }
        out = {
            "rows": [issue("free", 0, 10), issue("temporary", 20, 13), issue("future", 40, 24)],
            "manualReview": [],
        }
        summarize(out, [Decimal(0), Decimal(22), Decimal(50)], Decimal(22), 5)
        self.assertEqual(out["current"]["left"], 2)
        self.assertEqual(out["bestFree"]["keys"], ["free"])
        self.assertEqual(out["decision"], "save")
        self.assertEqual(out["nextStep"]["saveFromNow"], 18)
        self.assertEqual(out["nextStep"]["saveAfterCurrent"], 38)


@unittest.skipUnless(os.environ.get("POB2_TEST_HOME"), "Set POB2_TEST_HOME to test the native engine")
class NativeBudget(unittest.IsolatedAsyncioTestCase):
    async def test_joint_active_support_and_gear(self):
        with tempfile.TemporaryDirectory() as folder:
            rt = Runtime(os.environ["POB2_TEST_HOME"], Path(folder))
            path = Path(folder) / "Example.xml"
            path.write_bytes(XML)
            options = [
                *OPTS,
                {"key": "helmet", "changes": [HELM], "cost": 0.2},
                {"key": "invalid", "changes": [dict(RAPID, name="Close Combat II")], "cost": 0},
            ]
            params = {
                "goals": [{"build": BASE}],
                "options": options,
                "budget": 0.3,
                "tiers": [0, 0.1, 0.5],
                "final_limit": 16,
            }
            _, out = await api(rt).call_tool("pob_optimize_budget", params)
            self.assertTrue(all("invalid" in item["keys"] for item in out["rejected"]))
            self.assertTrue(out["rejected"])
            self.assertEqual(out["current"]["best"]["keys"], ["active", "support"])
            self.assertEqual(out["current"]["left"], 0)
            combined = next(r for r in out["rows"] if len(r["keys"]) == 3)
            self.assertEqual(combined["cost"], 0.5)
            self.assertGreater(combined["goals"][0]["delta"]["TotalEHP"], 0)
            ref = rt.evaluate(
                "Example",
                changes=[ACTIVE, RAPID, HELM],
                analysis={"modeName": "bundles", "config": 2},
            )
            self.assertAlmostEqual(
                ref["stats"]["TotalDPS"],
                out["goals"][0]["baseline"]["TotalDPS"] + combined["goals"][0]["delta"]["TotalDPS"],
            )
            singles = sum(r["scorePercent"] for r in out["rows"] if len(r["keys"]) == 1)
            self.assertNotAlmostEqual(singles, combined["scorePercent"])
            self.assertEqual(path.read_bytes(), XML)

    async def test_native_mixed_cached_gear_runes_and_skill(self):
        t = fixture.TradeOptimizer()
        t.setUp()
        self.addCleanup(t.doCleanups)
        t.rt.worker = Runtime(os.environ["POB2_TEST_HOME"]).worker
        t.source = fixture.WEAPON_XML.replace(
            '<ItemSet id="1">',
            f'<Item id="4">{ring(20)}</Item><Item id="5">{fixture.CAP}</Item><ItemSet id="1"><Slot name="Ring 2" itemId="4"/><Slot name="Helmet" itemId="5"/>',
        )
        run = t.save(
            {
                "Ring 1": [offer(1, 0.2, raw=ring(80))],
                "Helmet": [offer(2, 0.3, raw=fixture.CAP.replace("+50 to", "+80 to"))],
                "Weapon 1": [offer(3, 0.5, raw=WAND["raw"])],
            },
            token="b" * 32,
        )
        params = {
            "goals": [{"build": {**fixture.BASE, **SELECT}, "metric": m} for m in ["Life", "TotalDPS"]],
            "budget": 0.4,
            "tiers": [0.3, 1.3],
            "final_limit": 16,
            "slot_costs": {"Helmet": 0.1},
            "runes": {"Helmet": [{"socket": 1, "name": "Perfect Iron Rune", "cost": 0.1}]},
            "run_ids": [run],
            "options": [{"key": "active", "cost": 0.2, "changes": [dict(ACTIVE, group=2)]}],
        }
        srv = api(t.rt, True)
        with self.assertRaises(ToolError):
            await srv.call_tool("pob_optimize_budget", params)
        _, out = await srv.call_tool("pob_optimize_budget", dict(params, allow_stale=True))
        self.assertEqual(out["decision"], "replay_only")
        self.assertEqual(out["current"]["best"]["categories"], ["active", "equipment"])
        self.assertEqual(out["current"]["bestEquipment"]["cost"], 0.2)
        self.assertFalse(out["submitted"] or out["availabilityVerified"])
        self.assertNotIn(HERO["token"], str(out))
        self.assertEqual(out["coverage"]["marketSlots"], {"Ring 1": 1, "Helmet": 1, "Weapon 1": 1})
        self.assertTrue(all("Chaos Bolt" in str(r["lostGrantedSkills"]) for r in out["manualReview"]))
        self.assertTrue(out["manualReview"])
        both = next(r for r in out["rows"] if len(r["offers"]) == 2 and "active" in r["keys"])
        self.assertEqual(both["cost"], 0.9)
        self.assertEqual(both["recheck"]["extra_cost"], 0.4)
        self.assertEqual(len(both["recheck"]["offers"]), 2)
        self.assertEqual(t.reads, [1])

    async def test_socket_and_tree_replay_point_limit(self):
        with tempfile.TemporaryDirectory() as folder:
            rt = Runtime(os.environ["POB2_TEST_HOME"], Path(folder))
            if rt.version in ("0.26.0", "0.27.0"):
                self.skipTest("Socket example uses the 1.0 tree")
            path = Path(folder) / "Example.xml"
            xml = JEWELS.replace(",33989,", ",")
            path.write_text(xml, encoding="utf-8")
            ops = [
                {"op": "tree", "action": "allocate", "node": 33989},
                {"op": "equip", "slot": "Jewel 33989", "text": jewel(30)},
            ]
            params = {
                "goals": [{"build": {"source": "saved", "name": "Example", "config": 2, "group": 1}}],
                "options": [{"key": "path", "cost": 2, "changes": ops}, dict(OPTS[0], cost=0)],
                "budget": 2,
            }
            server = api(rt)
            _, blocked = await server.call_tool("pob_optimize_budget", params)
            self.assertTrue(any("point_budget" in row["reason"] for row in blocked["rejected"]))
            _, opened = await server.call_tool("pob_optimize_budget", dict(params, points=1))
            self.assertEqual(opened["rows"][0]["allocated"], [33989])
            self.assertEqual(opened["rows"][0]["categories"], ["active", "jewel", "tree"])
            self.assertEqual(opened["current"]["bestMixed"]["cost"], 2)
            self.assertEqual(path.read_text(encoding="utf-8"), xml)
