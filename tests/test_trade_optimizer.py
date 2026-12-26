"""Use real receipt shapes without a market request, game account, or live editor."""

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from mcp.server.fastmcp.exceptions import ToolError
from test_trade_cache import HERO, offer
from test_trade_screen import SELECT, WAND, ring
from test_trade_screen import XML as WEAPON_XML
from test_upgrades import XML

from pob2_mcp.files import sha
from pob2_mcp.market import encode
from pob2_mcp.runtime import Runtime
from pob2_mcp.server import create

BASE = {"source": "live", "token": HERO["token"], "group": 1}
GOAL = {"build": BASE, "metric": "Life"}
LIVE = {**HERO, "trade": "ready"}
SLOT = "Helmet"
CAP = XML.decode().split('<Item id="1">')[1].split("</Item>")[0].strip()


class TradeOptimizer(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        (home / "manifest.xml").write_text('<PoBVersion><Version number="0.28.1"/></PoBVersion>')
        self.rt = Runtime(home)
        self.rt.live = Mock(side_effect=self.bridge)
        self.server = create(self.rt, live=True, trade=True)
        self.source = XML.decode()
        self.reads = []

    def bridge(self, cmd=None):
        if cmd is None:
            return {"hero": LIVE}
        self.assertEqual(cmd, {"mode": "trade_export", "token": HERO["token"]})
        self.reads.append(1)
        return {"xml": self.source}

    def save(self, slots, **kw):
        now = int(time.time())
        jobs = [{"slot": s} for s in slots]
        meta = {
            "league": HERO["lastLeague"],
            "token": HERO["token"],
            "currency": "div",
            "created": (now - 5) * 10**9,
            "budget": 20,
            "jobs": jobs,
            "inputs": jobs,
            "pages": 10,
            **kw,
        }
        body = encode(meta)
        run = sha(body)[:24]
        d = self.rt.root / "market/runs" / run
        d.mkdir(parents=True, exist_ok=True)
        (d / "plan.json").write_bytes(body)
        groups = [{"slot": s, "receivedAt": now, "rows": rows} for s, rows in slots.items()]
        (d / "results.json").write_bytes(
            encode({"state": "complete", "run_id": run, "results": groups})
        )
        return run

    async def report(self, runs, **kw):
        args = {"run_ids": runs, "goals": [GOAL], "budget": 3, "currency": "div", **kw}
        _, out = await self.server.call_tool("pob_optimize_trade", args)
        return out

    def fake(self, request, timeout):
        self.assertGreater(timeout, 0)
        self.assertEqual(request["xml"], self.source)
        selection = {"skill": "Spark", "group": 1, "config": 1}
        base = {
            "Life": 100,
            "TotalDPS": 200,
            "Mana": 0,
            "Spirit": 0,
            "FireResistTotal": 75,
            "MissingFireResist": 0,
            "MissingColdResist": 0,
            "MissingLightningResist": 0,
            "MissingChaosResist": 0,
            **{k: 0 for k in ("Str", "Int", "Dex", "ReqStr", "ReqInt", "ReqDex")},
        }

        def score(group):
            n = len(group)
            # Each standalone ring has a deficit. Both together break even.
            return {
                **base,
                "Life": 100 + 10 * n,
                "TotalDPS": 200 + 5 * n,
                "MissingFireResist": 10 if n == 1 and group[0]["slot"] == "Ring 1" else 0,
                "MissingColdResist": 10 if n == 1 and group[0]["slot"] == "Ring 2" else 0,
            }

        opts = request["analysis"]
        if opts["modeName"] == "trade_screen":
            trials = [
                {
                    "stats": score(g),
                    "names": ["Sample"] * len(g),
                    "selectors": [{"base": "Iron Ring", "filters": []}] * len(g),
                }
                for g in opts["swaps"]
            ]
            return {"base": base, "selection": selection, "trials": trials}
        self.assertTrue(request["tradeFinal"])
        return {
            "rows": [
                {"stats": score(g), "selection": selection, "applied": [], "issues": []}
                for g in [[], *request["bundles"]]
            ]
        }

    async def test_merge_runs_compensating_pair_exact_fees_and_locale(self):
        first = self.save({"Ring 1": [offer(1, 0.1)]})
        second = self.save({"Ring 2": [offer(1, 0.1), offer(2, 0.2)]})
        with patch.object(self.rt, "worker", side_effect=self.fake):
            report = await self.report(
                [first, second],
                budget=0.6,
                goals=[GOAL, {"build": BASE, "metric": "TotalDPS", "weight": 2}],
                slot_costs={"Ring 1": 0.1},
                listing_costs={offer(2)["key"]: 0.2},
                link_locale={"language": "ru", "bases": {"Iron Ring": "Железное кольцо"}},
            )
        self.assertEqual(self.reads, [1])
        self.assertEqual(report["coverage"]["packages"], 1)
        self.assertEqual(report["checked"], 4)
        self.assertEqual(len(report["rows"]), 1)
        self.assertEqual(report["decision"], "upgrade")
        self.assertFalse(report["submitted"] or report["availabilityVerified"])
        row = report["rows"][0]
        self.assertEqual(row["left"], 0)
        self.assertEqual(row["cost"], 0.6)
        self.assertAlmostEqual(row["scorePercent"], 10)
        self.assertEqual(len({x["key"] for x in row["offers"]}), 2)
        self.assertIn("localizedTradeUrl", row["offers"][0])
        self.assertNotIn(HERO["token"], str(report))

    async def test_stale_replay_only_and_token_change(self):
        run = self.save({SLOT: [offer(2)]}, token="b" * 32)
        with patch.object(self.rt, "worker", side_effect=self.fake):
            with self.assertRaises(ToolError):
                await self.report([run])
            report = await self.report([run], allow_stale=True)
            self.assertEqual(report["decision"], "replay_only")
            self.assertTrue(report["cache"]["stale"])
            self.rt.live.side_effect = [
                {"hero": LIVE},
                {"xml": self.source},
                {"hero": {**LIVE, "token": "4" * 32}},
            ]
            with self.assertRaisesRegex(ToolError, "changed"):
                await self.report([run], allow_stale=True)

    async def test_limits_and_no_partial_ranking(self):
        run = self.save({SLOT: [offer(1), offer(2)]})
        with patch.object(self.rt, "worker", side_effect=self.fake):
            report = await self.report([run], final_limit=1)
            self.assertTrue(report["truncated"])
            self.assertEqual(report["checked"], 1)
            report = await self.report([run], slot_costs={SLOT: 3})
            self.assertEqual(report["decision"], "no_candidates")
        with patch.object(self.rt, "worker", side_effect=TimeoutError):
            report = await self.report([run])
            self.assertEqual(report["decision"], "incomplete")
            self.assertFalse(report["rows"])
        with (
            patch.object(self.rt, "worker", return_value={"trials": []}),
            self.assertRaisesRegex(ToolError, "Incomplete"),
        ):
            await self.report([run])

    async def test_unmodeled_effect_or_lost_skill_cannot_win(self):
        run = self.save({SLOT: [offer(1)]})
        for missing in ("skill", "effect"):

            def simulated(request, timeout, missing=missing):
                result = self.fake(request, timeout)
                if missing == "skill" and "rows" in result:
                    result["rows"][0]["grantedSkills"] = ["Helmet / Skill"]
                if missing == "effect" and "trials" in result:
                    result["replacedWarnings"] = {SLOT: ["Unknown modifier"]}
                return result

            with patch.object(self.rt, "worker", side_effect=simulated):
                report = await self.report([run])
                self.assertEqual(report["decision"], "manual_review")
                self.assertEqual(len(report["manualReview"]), 1)
                self.assertFalse(report["rows"] or report["frontier"])

    async def test_reject_invalid_contract(self):
        run = self.save({SLOT: [offer(2)]})
        with patch.object(self.rt, "worker") as worker:
            for change in [
                {"goals": [dict(GOAL, build={"source": "saved", "name": "Example"})]},
                {"goals": [GOAL, dict(GOAL, build=dict(BASE, token="0" * 32))]},
                {"listing_costs": {"a" * 40: 1}},
                {"max_picks": 5},
                {"budget": 0},
                {"currency": "c"},
                {"slot_costs": {"Other": 1}},
                {"package_limit": 1001},
                {"runes": {SLOT: [{"name": "Test", "socket": 1, "cost": 2}] * 2}},
            ]:
                with self.subTest(change=change), self.assertRaises(ToolError):
                    await self.report([run], **change)
            worker.assert_not_called()

    @unittest.skipUnless(os.environ.get("POB2_TEST_HOME"), "Set POB2_TEST_HOME for real PoB reports")
    async def test_native_four_slots_and_lost_grant(self):
        self.rt.worker = Runtime(os.environ["POB2_TEST_HOME"]).worker
        self.source = WEAPON_XML.replace(
            '<ItemSet id="1">',
            f"""
        <Item id="4">{ring(20)}</Item><Item id="5">{CAP}</Item>
        <ItemSet id="1"><Slot name="Ring 2" itemId="4"/><Slot name="Helmet" itemId="5"/>""",
        )
        one = self.save({"Ring 1": [offer(1, raw=ring(80))], "Ring 2": [offer(2, raw=ring(85))]})
        two = self.save(
            {
                "Weapon 1": [offer(3, raw=WAND["raw"])],
                "Helmet": [offer(4, raw=CAP.replace("+50 to", "+80 to"))],
            }
        )
        args = {"build": {**BASE, **SELECT}, "metric": "Life"}
        out = await self.report([one, two], goals=[args], budget=4, max_picks=4, final_limit=16)
        self.assertEqual(out["checked"], 15)
        self.assertFalse(out["truncated"])
        self.assertEqual(out["decision"], "upgrade")
        self.assertEqual(len(out["rows"][0]["offers"]), 3)
        self.assertTrue(any(len(row["keys"]) == 4 for row in out["manualReview"]))
        self.assertTrue(
            all(
                any("Chaos Bolt" in skill for skill in row["lostGrantedSkills"])
                for row in out["manualReview"]
            )
        )
        self.assertEqual(self.reads, [1])

    @unittest.skipUnless(os.environ.get("POB2_TEST_HOME"), "Set POB2_TEST_HOME for real PoB reports")
    async def test_native_socket_replacement_and_no_double_charge(self):
        real = Runtime(os.environ["POB2_TEST_HOME"])
        self.rt.worker = real.worker
        run = self.save(
            {SLOT: [offer(1, 1, raw=CAP), offer(2, 2, raw=CAP.replace("Greater Iron", "Perfect Iron"))]}
        )
        goal = {"build": BASE, "metric": "Armour"}
        out = await self.report(
            [run], goals=[goal], runes={SLOT: [{"name": "Perfect Iron Rune", "socket": 1, "cost": 1}]}
        )
        self.assertEqual(len(out["rows"]), 2, out)
        self.assertEqual(sorted(row["offers"][0]["runeCost"] for row in out["rows"]), [0, 1])
        self.assertTrue(all(row["cost"] == 2 for row in out["rows"]))
        self.assertAlmostEqual(out["rows"][0]["scorePercent"], out["rows"][1]["scorePercent"])
        self.assertEqual(self.reads, [1])
