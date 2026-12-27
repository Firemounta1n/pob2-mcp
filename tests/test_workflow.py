"""End-to-end documentation contract and fail-closed second-pass controls."""

import os
import re
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from jsonschema import Draft202012Validator
from mcp.server.fastmcp.exceptions import ToolError
from test_jewels import XML as JEWELS
from test_purchases import BASE, HELM, XML

from pob2_mcp.budget import summarize
from pob2_mcp.files import sha
from pob2_mcp.guide_tools import CARDS
from pob2_mcp.market import review_coverage
from pob2_mcp.onboarding import ROOT, guide, topics
from pob2_mcp.runtime import Runtime
from pob2_mcp.server import create
from pob2_mcp.workflow import STEPS


class GuideCoverage(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = Path(temp.name)
        (home / "manifest.xml").write_text('<PoBVersion><Version number="0.28.1"/></PoBVersion>')
        self.runtime = Runtime(home, home)
        self.default = create(self.runtime)
        self.full = create(
            self.runtime,
            live=True,
            trade=True,
            character=True,
            updates=True,
            profiles=True,
            planner=home,
            writable=True,
        )

    async def test_every_registered_command_has_reviewable_help(self):
        # Validate examples, including write and network tools, without dispatching them.
        tools = {t.name: t for t in await self.full.list_tools()}
        offline = {t.name for t in await self.default.list_tools()}
        self.assertEqual(set(CARDS), set(tools))
        chapters = "\n".join(guide(t)["text"] for t in topics())
        for name, tool in tools.items():
            with self.subTest(tool=name):
                _, card = await self.full.call_tool("pob_guide", {"tool": name})
                self.assertTrue(card["registered"])
                self.assertEqual(card["readOnly"], tool.annotations.readOnlyHint)
                self.assertEqual(card["openWorld"], tool.annotations.openWorldHint)
                self.assertTrue(card["purpose"].strip() and card["inspect"].strip())
                self.assertIn(card["topic"], topics())
                self.assertRegex(chapters, rf"\b{name}\b")
                self.assertEqual(card["example"]["tool"], name)
                args = card["example"]["arguments"]
                Draft202012Validator(tool.inputSchema).validate(args)
                self.full._tool_manager.get_tool(name).fn_metadata.arg_model.model_validate(args)
                _, local = await self.default.call_tool("pob_guide", {"tool": name})
                self.assertEqual(local["registered"], name in offline)
                if name not in offline:
                    self.assertIn("Do not execute", local["notice"])
        with self.assertRaises(ToolError):
            await self.default.call_tool("pob_guide", {"tool": "pob_nonexistent"})

    async def test_links_resolve_and_first_page_points_to_upgrade_route(self):
        for path in ROOT.rglob("*.md"):
            for target in re.findall(r"\]\(([^):]+\.md)\)", path.read_text(encoding="utf-8")):
                self.assertTrue((path.parent / target).is_file(), (path, target))
        self.assertIn('topic="optimize"', self.default.instructions)
        self.assertIn("references/optimize.md", guide()["text"])
        _, route = await self.default.call_tool("pob_guide", {"topic": "optimize"})
        self.assertEqual(route["steps"], list(STEPS))
        self.assertIn("20 div", route["text"])

    async def test_no_live_calls_or_false_readiness_from_declared_progress(self):
        pending = {
            "steps": {"market": "checked", "supports": "checked", "tree": "checked"},
            "links_checked": 0,
            "decision": "keep",
            "free_points": -1,
            "gear_changed": True,
            "paid_recommendation": True,
        }
        with patch.object(self.runtime, "live") as live, patch.object(self.runtime, "worker") as worker:
            _, result = await self.default.call_tool("pob_guide", {"progress": pending})
            review = result["review"]
            self.assertCountEqual(review["blocked"], ["market", "availability"])
            self.assertCountEqual(review["limited"], ["supports", "tree"])
            self.assertIn("second_pass", review["missing"])
            self.assertIn("replay", review["missing"])
            self.assertTrue(any("Withhold" in a for a in review["alerts"]))
            _, fresh = await self.full.call_tool("pob_guide", {"progress": {"steps": {}}})
            self.assertIn("market", fresh["review"]["missing"])
            self.assertNotIn("second_pass", fresh["review"]["missing"])
            live.assert_not_called()
            worker.assert_not_called()
        for args in (
            {"progress": {"steps": {"not_a_step": "checked"}}},
            {"tool": "pob_context", "topic": "trade"},
            {"progress": pending, "topic": "trade"},
        ):
            with self.assertRaises(ToolError):
                await self.default.call_tool("pob_guide", args)

    async def test_reject_bad_equipment_before_evaluation(self):
        with patch.object(self.runtime, "evaluate") as evaluate:
            pinned = dict(BASE, group=1)
            for args in [
                {"build": BASE, "after_equipping": [HELM]},
                {
                    "build": {"source": "saved", "name": "Example", "group": 1},
                    "after_equipping": [HELM],
                },
                *[
                    {"build": pinned, "after_equipping": bad}
                    for bad in [
                        [],
                        [HELM, HELM],
                        [dict(HELM, slot="Jewel 10")],
                        [dict(HELM, text="Item text without header")],
                        [dict(HELM, text=HELM["text"] + "\nUnique ID: test")],
                        [{"op": "equip", "slot": s, "id": 4} for s in ("Ring 1", "Ring 2")],
                        [{"op": "tree", "node": 1, "action": "allocate"}],
                    ]
                ],
            ]:
                with self.subTest(args=args), self.assertRaises(ToolError):
                    await self.default.call_tool("pob_weapon_sets", args)
            evaluate.assert_not_called()

    def test_compare_spend_against_free_and_do_not_leak_all_replays(self):
        def row(key, cost, score):
            return {
                "keys": [key],
                "costs": {key: cost},
                "categories": ["equipment"],
                "cost": cost,
                "scorePercent": score,
                "_replay": [HELM],
            }

        for gain, decision in [(4.999, "free"), (5, "review_upgrade")]:
            out = {
                "rows": [row("free", 0, 10), row("paid", 20, 10 + gain)],
                "manualReview": [row("other", 1, 100)],
            }
            summarize(out, [Decimal(0), Decimal(20)], Decimal(20), 5)
            self.assertEqual(out["decision"], decision)
            self.assertEqual(out["current"]["replay"]["after_equipping"], [HELM])
            self.assertAlmostEqual(out["decisionBasis"]["extraScorePoints"], gain)
            self.assertEqual(out["decisionBasis"]["pendingCost"], 20 if gain == 5 else 0)
            self.assertNotIn("_replay", str(out))

    def test_coverage_counts_combinations_separately(self):
        jobs = [{"slot": k} for k in ("Belt", "Ring 1", "Helmet")]
        groups = [dict(j, rows=[{}, {}]) for j in jobs[:2]]
        rows = [{"offers": [j], "flags": []} for j in jobs[:2]]
        rows.extend([{"offers": [jobs[0]], "flags": ["resist"]}, {"offers": jobs[:2], "flags": []}])
        coverage = review_coverage(jobs, groups, rows, 10)
        self.assertEqual(coverage["slots"]["Belt"], {"received": 2, "checked": 2, "eligible": 1})
        self.assertEqual(coverage["slots"]["Helmet"]["received"], 0)
        self.assertEqual(coverage["pairs"], {"checked": 1, "eligible": 1})
        self.assertEqual(coverage["maxItemsPerSlot"], 100)


@unittest.skipUnless(os.environ.get("POB2_TEST_HOME"), "Set POB2_TEST_HOME to test the native engine")
class NativeWorkflow(unittest.IsolatedAsyncioTestCase):
    async def test_unavailable_metric_and_empty_screening_are_actionable(self):
        with tempfile.TemporaryDirectory() as folder:
            server = create(Runtime(os.environ["POB2_TEST_HOME"], Path(folder)))
            (Path(folder) / "Example.xml").write_bytes(XML)
            build = dict(BASE, group=1)
            with self.assertRaisesRegex(ToolError, "unknown_metric:LifeNotInPoB.*Life.*pob_context"):
                await server.call_tool(
                    "pob_support_gems", {"build": build, "metrics": ["LifeNotInPoB"], "socket": 2}
                )
            _, report = await server.call_tool(
                "pob_optimize_links", {"build": build, "metrics": ["TotalDPS"], "max_trials": 1}
            )
            self.assertEqual(report["checked"], 0)
            self.assertEqual(report["searchStatus"], "no_comparison")
            self.assertIn("max_trials", " ".join(report["warnings"]))
            for gear, error in [
                (dict(HELM, text=HELM["text"] + "\nUnsupported test modifier"), "unparsed_mods"),
                ({"op": "equip", "slot": "Helmet", "id": 33}, "bad_item"),
            ]:
                with self.assertRaisesRegex(ToolError, error):
                    await server.call_tool(
                        "pob_weapon_sets", {"build": build, "after_equipping": [gear]}
                    )
            self.assertEqual((Path(folder) / "Example.xml").read_bytes(), XML)

    async def test_tree_jewels_and_rotation_share_one_loadout(self):
        with tempfile.TemporaryDirectory() as folder:
            rt = Runtime(os.environ["POB2_TEST_HOME"], Path(folder))
            if rt.version in ("0.26.0", "0.27.0"):
                self.skipTest("Jewel paths use the 1.0 tree")
            server = create(rt)
            source = Path(folder) / "Example.xml"
            source.write_bytes(JEWELS.encode())
            build = dict(BASE, sha256=sha(JEWELS.encode()), group=1)
            goals = [{"build": build, "metric": "AverageDamage"}]
            fingerprints = set()

            async def staged(name, **args):
                _, report = await server.call_tool(name, dict(args, after_equipping=[HELM]))
                fingerprints.add(report["afterEquipping"]["equipmentSha256"])
                return report

            tree = await staged(
                "pob_optimize_tree",
                build=build,
                metric="AverageDamage",
                points=1,
                max_refund=0,
                candidates=2,
                metrics=["Life"],
            )
            jewels = await staged(
                "pob_optimize_jewels", goals=goals, candidates=[{"key": "own", "id": 2}]
            )
            sockets = await staged("pob_optimize_socket_paths", goals=goals, points=1, max_refund=0)
            _, card = await server.call_tool("pob_guide", {"tool": "pob_simulate_rotation"})
            rotation = card["example"]["arguments"]
            rotation["actions"]["cast"]["build"] = build
            timing = await staged("pob_simulate_rotation", **rotation)
            self.assertEqual(len(fingerprints), 1)
            best = jewels["rows"][0]
            self.assertIn("own", best["keys"])
            _, replay = await server.call_tool(
                "pob_test_changes",
                {
                    "build": build,
                    "metrics": ["Life", "AverageDamage"],
                    "variants": [[HELM], [HELM, *best["changes"]]],
                },
            )
            original, helmet, both = [r["stats"] for r in replay["rows"]]
            self.assertEqual(helmet["Life"], original["Life"] + 50)
            self.assertEqual(tree["goals"][0]["baseline"]["Life"], helmet["Life"])
            self.assertEqual(timing["rows"][0]["timeline"][0]["life"], helmet["Life"])
            for report in (jewels, sockets):
                self.assertAlmostEqual(report["goals"][0]["base"], helmet["AverageDamage"])
            self.assertAlmostEqual(
                both["AverageDamage"] - helmet["AverageDamage"],
                best["goals"][0]["delta"]["AverageDamage"],
            )
            self.assertEqual(source.read_bytes(), JEWELS.encode())

    async def test_saved_upgrade_from_cards_through_second_pass(self):
        # A synthetic spell and an inventory-free helmet. No personal data or network.
        with tempfile.TemporaryDirectory() as folder:
            rt = Runtime(os.environ["POB2_TEST_HOME"], Path(folder))
            source = Path(folder) / "Example.xml"
            capped = XML.replace(
                b"</CustomModifierBlock>",
                b"\n+200% to all Elemental Resistances\n+200% to Chaos Resistance</CustomModifierBlock>",
            )
            source.write_bytes(capped)
            server = create(rt)

            async def call(command, **kw):
                _, result = await server.call_tool("pob_" + command, kw)
                return result

            async def template(name):
                return (await call("guide", tool="pob_" + name))["example"]["arguments"]

            status = await call("status")
            self.assertFalse(status["onboarding"]["capabilities"]["trade"])
            route = await call("guide", **status["onboarding"]["guide"]["optimization"])
            self.assertEqual(route["topic"], "optimize")
            hero = (await call("builds"))["builds"][0]
            args = await template("context")
            args["build"].update(name=hero["name"], sha256=hero["sha256"])
            contexts = [
                await call("context", **dict(args, build=dict(args["build"], profile=profile)))
                for profile in ("boss", "mapping")
            ]
            self.assertNotEqual(contexts[0]["contextId"], contexts[1]["contextId"])
            params = await template("optimize_budget")
            for g, ctx in zip(params["goals"], contexts, strict=True):
                g.update(build=ctx["build"], metric="Life")
            result = await call("optimize_budget", **params)
            self.assertEqual(result["decision"], "keep")
            self.assertGreater(result["decisionBasis"]["extraScorePoints"], 0)
            self.assertEqual(result["decisionBasis"]["pendingCost"], 0)
            equipment = result["current"]["replay"]["after_equipping"]
            self.assertEqual(equipment, [HELM])
            fingerprints = set()
            for ctx in contexts:
                build = ctx["build"]
                links = dict(
                    await template("optimize_links"),
                    build=build,
                    after_equipping=equipment,
                    candidates=["Rapid Casting I"],
                )
                follow = await call("optimize_links", **links)
                self.assertEqual(follow["searchStatus"], "explicit_pool_complete")
                fingerprints.add(follow["afterEquipping"]["equipmentSha256"])
                self.assertEqual(follow["baseline"]["Life"], ctx["metrics"]["Life"] + 50)
                joint = await call(
                    "test_changes",
                    build=build,
                    metrics=["Life", "TotalDPS"],
                    variants=[equipment, [*follow["rows"][0]["changes"], *equipment]],
                    rules={},
                )
                self.assertEqual(joint["rows"][0]["stats"]["Life"], ctx["metrics"]["Life"])
                self.assertEqual(joint["rows"][1]["stats"]["Life"], follow["baseline"]["Life"])
                self.assertAlmostEqual(
                    joint["rows"][2]["stats"]["TotalDPS"],
                    follow["baseline"]["TotalDPS"] + follow["rows"][0]["delta"]["TotalDPS"],
                )
            self.assertEqual(len(fingerprints), 1)
            self.assertEqual(source.read_bytes(), capped)
            self.assertEqual(list(Path(folder).iterdir()), [source])
