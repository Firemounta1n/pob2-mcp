"""Only executed, same-revision tool results are evidence."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mcp.server.fastmcp.exceptions import ToolError
from pydantic import TypeAdapter

from pob2_mcp.analysis import Bundle, ReportBuild
from pob2_mcp.audit_checks import check_report
from pob2_mcp.audit_log import Journal, digest, revision, selection
from pob2_mcp.audit_report import coverage
from pob2_mcp.character import check_equipment, passive_coverage
from pob2_mcp.checks import EXTRA_STATS, METRICS, Rules
from pob2_mcp.files import sha
from pob2_mcp.models import Edit, Equip
from pob2_mcp.purchases import Scenario
from pob2_mcp.reoptimize import SecondPass, gem_probes, job_plan, settings
from pob2_mcp.runtime import Runtime
from pob2_mcp.server import create

XML = b'<PathOfBuilding2><Build level="40" targetVersion="0_1" viewMode="TREE"/></PathOfBuilding2>'
BUILD = {
    "source": "saved",
    "name": "PrivateExample",
    "sha256": sha(XML),
    "group": 1,
    "config": 1,
    "weapon_set": 1,
}
BASE = ReportBuild.model_validate(BUILD)
HELM = {"op": "equip", "slot": "Helmet", "id": 1}


class LogTests(unittest.TestCase):
    def test_isolation_redaction_and_window(self):
        journal = Journal(capacity=2)
        token = "b" * 32
        live = {"source": "live", "group": 1, "token": token}
        journal.observe("pob_guide", {"tool": "pob_context"}, {"example": True})
        journal.observe("pob_power_report", {"build": dict(BUILD, sha256=None)}, {"total": 1})
        self.assertEqual((journal.seq, journal.unbound), (0, 1))
        journal.observe("pob_weapon_sets", {"build": BUILD}, {"count": 3, "private": "secret xml"})
        cursor = journal.cursor
        journal.observe("pob_weapon_sets", {"build": live}, {"count": 2, "private": "secret xml"})
        journal.observe("pob_weapon_sets", {"build": dict(BUILD, config=2)}, {"count": 3})
        self.assertEqual(journal.status()["dropped"], 1)
        events, lost = journal.read(revision(BASE), cursor)
        self.assertFalse(lost)
        self.assertEqual(len(events), 1)
        self.assertNotEqual(events[0].contexts[0], selection(BASE))
        self.assertTrue(journal.read(revision(BASE))[1])
        for private in [token, "secret xml", BUILD["name"]]:
            self.assertNotIn(private, repr(journal.events))
        with self.assertRaises(ValueError):
            journal.read(revision(BASE), Journal().cursor)
        self.assertFalse(journal.read(revision(BASE.model_copy(update={"sha256": "c" * 64})))[0])

    def test_failed_calls_and_tampered_equipment(self):
        journal = Journal()
        args = {"build": BUILD, "after_equipping": [{"op": "equip", "slot": "Helmet", "id": 1}]}
        journal.observe("pob_weapon_sets", args, {"count": 3})
        self.assertIn("wrong_equipment", journal.events[-1].issues)
        journal.observe("pob_weapon_sets", args)
        self.assertEqual(journal.events[-1].outcome, "failed")
        journal.observe("pob_weapon_sets", {"build": BUILD}, {"sha256": "d" * 64})
        self.assertIn("revision_mismatch", journal.events[-1].issues)


class CoverageTests(unittest.TestCase):
    def test_detached_plan_must_be_first_and_equal_cost_and_never_accepted_for_edit(self):
        trial = TypeAdapter(Bundle)
        plan = {"op": "weapon_plan", "refund": [3], "add": [{"id": 4, "set": 2}]}
        trial.validate_python([plan, HELM])
        for invalid in (
            [HELM, plan],
            [plan, plan],
            [dict(plan, refund=[])],
            [plan, {"op": "tree", "action": "allocate", "node": 7}],
        ):
            with self.assertRaises(ValueError):
                trial.validate_python(invalid)
        with self.assertRaises(ValueError):
            TypeAdapter(Edit).validate_python(plan)

    def test_active_level_quality_and_combined_must_be_distinct_valid_trials(self):
        gem = {"name": "Test", "enabled": True, "level": 20, "quality": 20, "corrupted": True}
        variants = gem_probes([{"group": 1, "enabled": True, "gems": [gem]}], 1)
        self.assertEqual(len(variants), 3)
        self.assertEqual(variants[-1][0]["level"], 19)
        self.assertEqual(variants[-1][0]["quality"], 0)
        self.assertEqual(gem_probes([], 1), [])
        goals = [Scenario(build=BASE)]
        j = Journal()
        for ix, variant in enumerate(variants, 1):
            j.observe(
                "pob_test_changes",
                {"build": BUILD, "variants": [variant], "metrics": ["TotalDPS"], "rules": {}},
                {"rows": [{}, {"index": 1, "stats": {"TotalDPS": 124}}]},
            )
            state = coverage(j.events, goals, None, "free")["base.active_gems.1"]
            self.assertEqual(state["status"], "limited" if ix < 3 else "checked")
        self.assertEqual(j.errors, 0)

    def test_granted_skills_keep_link_checks_without_invalid_active_edits(self):
        goals = [Scenario(build=BASE)]
        for kind in ("tree", "item", "other"):
            row = {
                "group": 1,
                "activeGrant": kind,
                "enabled": True,
                "gems": [{"name": "Granted", "enabled": True, "level": 20, "quality": 0}],
            }
            self.assertEqual(gem_probes([row], 1), [])
            jobs, omitted = job_plan(goals, Rules(), [], SecondPass(areas=["gems"]), {}, [row])
            self.assertEqual([x[1] for x in jobs], ["pob_optimize_links"])
            self.assertNotIn("inspect_active_gem_1", omitted)
            journal = Journal()
            journal.observe(
                "pob_optimize_links",
                {"build": BUILD, "metrics": ["TotalDPS"]},
                {"activeGrant": kind, "checked": 0, "total": 0},
            )
            status = coverage(journal.events, goals, None, "free")
            check = status["base.active_gems.1"]
            self.assertEqual(check["status"], "checked")
            self.assertFalse(check["facts"]["levelQualityApplicable"])
            self.assertEqual(status["base.links.1"]["status"], "limited")
            changed = [Scenario(build=ReportBuild.model_validate(dict(BUILD, config=2)))]
            self.assertEqual(
                coverage(journal.events, changed, None, "free")["base.active_gems.1"]["status"],
                "missing",
            )

    def test_passive_omissions_are_separate_from_free_points(self):
        xml = XML.decode().replace(
            "</PathOfBuilding2>",
            '<Tree activeSpec="2"><Spec nodes="3"/><Spec nodes="1,2,4"><WeaponSet1 nodes="2"/><WeaponSet2 nodes="4"/></Spec></Tree></PathOfBuilding2>',
        )
        ch = {"passives": {"hashes": [1], "specialisations": {"set1": [2, 3, 4], "set2": []}}}
        result = passive_coverage(ch, xml)
        self.assertEqual(result["missing"], {"set1": [3, 4]})
        self.assertEqual(result["status"], "limited")
        self.assertEqual(passive_coverage(ch, XML.decode())["status"], "unavailable")
        # A node can be present in XML but dropped by the native path resolver.
        native = [{"id": 1, "set": 0}, {"id": 4, "set": 2}]
        result = passive_coverage(ch, xml, native)
        self.assertEqual(result["missing"], {"set1": [2, 3, 4]})
        self.assertTrue(result["nativeChecked"])
        self.assertEqual(passive_coverage(ch, xml, [])["status"], "unavailable")

    def test_only_a_native_bound_socket_can_skip_replacements(self):
        args = {"slot": "Weapon 1", "socket": 1}
        issues, facts = check_report("pob_runes", args, {"total": 0, "blocked": "socket_bound"})
        self.assertEqual(issues, ())
        self.assertEqual(facts["notApplicable"], "socket_bound")
        for result in ({"total": 0}, {"total": 0, "blocked": "empty_slot"}):
            self.assertIn("no_results", check_report("pob_runes", args, result)[0])

    def test_only_known_pob_title_conversions(self):
        ch = {"equipment": [{"inventoryId": "Boots", "name": "Maelström Track", "baseType": "Example"}]}
        check_equipment(ch, {"Boots": {"name": "Maelstrom Track, Example"}})
        for name in ("Maelstrom Track, Other", "Maelstrom Track II, Example"):
            with self.assertRaises(ValueError):
                check_equipment(ch, {"Boots": {"name": name}})

    def test_same_set_skills_receive_independent_all_set_passes(self):
        def target(group, mode):
            return Scenario(build=BASE.model_copy(update={"weapon_set": mode, "group": group}))

        goals = [target(3, 2), target(4, 2), target(1, 1)]
        opts = SecondPass(
            areas=["tree"],
            weapon_goals=[{"build": g.build} for g in [goals[-1], goals[0], target(5, 3)]],
        )
        jobs, omitted = job_plan(goals, Rules(), [], opts, {})
        plans = [params for _, name, params in jobs if name == "pob_optimize_weapon_tree"]
        self.assertNotIn("supply_ordered_weapon_goals", omitted)
        self.assertEqual(
            [[g["build"]["group"] for g in p["goals"]] for p in plans], [[1, 3, 5], [1, 4, 5]]
        )
        journal = Journal()
        journal.observe(
            "pob_weapon_sets",
            {"build": BUILD},
            {"count": 3, "pointBudget": {"unlockedSets": 3, "free": 0}},
        )

        def check_tree():
            return coverage(journal.events, goals, Rules(), "free")["base.weapon_tree"]

        for i, p in enumerate(plans):
            journal.observe("pob_optimize_weapon_tree", p, {"verified": 3})
            self.assertEqual(check_tree()["status"], "missing" if i == 0 else "limited")
        self.assertIn("separate_weapon_searches_replay_each_goal", check_tree()["issues"])
        self.assertEqual(len(check_tree()["facts"]["passes"]), 2)
        changed = [goals[0], target(6, 2), goals[2]]
        self.assertEqual(
            coverage(journal.events, changed, Rules(), "free")["base.weapon_tree"]["status"], "missing"
        )

    def test_followup_plan_is_bounded_and_never_trades(self):
        opts = SecondPass(links={"1": {"candidates": ["Rapid Casting I"]}})
        goals = [Scenario(build=BASE), Scenario(build=BASE.model_copy(update={"weapon_set": 2}))]
        inv = {
            "slots": [
                {"slot": "Helmet", "state": "equipped", "sockets": ["S"], "staged": True},
                {"slot": "Amulet", "state": "equipped"},
            ]
        }
        jobs, omitted = job_plan(goals, Rules(), [Equip(**HELM)], opts, inv)
        names = [j[1] for j in jobs]
        self.assertIn("rotation_inputs_required", omitted)
        for suffix in (
            "optimize_jewels",
            "optimize_weapon_tree",
            "optimize_socket_paths",
            "runes",
            "anoints",
            "optimize_links",
            "full_dps",
            "power_report",
            "test_changes",
        ):
            self.assertIn("pob_" + suffix, names)
        self.assertFalse(any("trade" in n for n in names))
        with self.assertRaises(ValueError):
            settings(goals, SecondPass(links={"5": {"candidates": ["Unrelated"]}}))
        goals[1].build = BASE.model_copy(update={"sha256": "9" * 64})
        with self.assertRaises(ValueError):
            settings(goals, opts)

    def test_free_scope_ignores_only_no_budget(self):
        issues, facts = check_report(
            "pob_analyze_gear",
            {},
            {
                "stage": "searches",
                "owned": {"checked": 1},
                "bestFree": {"move": {}},
                "coverage": {
                    "eligible": 2,
                    "measured": 2,
                    "incompleteSlots": ["Ring 1"],
                    "slots": [{"slot": "Ring 1", "gaps": ["no_budget"]}],
                },
            },
        )
        self.assertFalse(issues)
        self.assertNotIn("incompleteSlots", facts)

    def test_partial_gear_and_missing_controls(self):
        issues, facts = check_report(
            "pob_analyze_gear",
            {},
            {
                "stage": "searches",
                "owned": {},
                "bestFree": None,
                "coverage": {
                    "eligible": 171,
                    "measured": 110,
                    "slots": [
                        {"slot": "Weapon 1", "gaps": ["unparsed_mods", "partial_measurement"]},
                        {"slot": "Weapon 2", "gaps": []},
                        {"slot": "Ring 2", "state": "empty", "gaps": ["empty"]},
                    ],
                },
            },
        )
        self.assertEqual(facts["unparsedSlots"], ["Weapon 1"])
        self.assertEqual(facts["incompleteSlots"], ["Weapon 1"])
        self.assertEqual(
            set(issues),
            {"unparsed_mods", "partial_measurement", "incomplete_slots", "missing_free_layout"},
        )
        issues, _ = check_report("pob_analyze_gear", {"slots": ["Ring 1"]}, {"stage": "owned"})
        self.assertIn("restricted_slots", issues)
        self.assertIn("no_affix_analysis", issues)

    def test_keep_or_single_control_is_not_a_search(self):
        a, _ = check_report(
            "pob_optimize_jewels",
            {},
            {
                "decision": "keep",
                "checked": 1,
                "coverage": {"probes": 0},
                "sockets": [{"unparsed": ["private line"]}],
            },
        )
        self.assertIn("no_jewel_probes", a)
        self.assertIn("unparsed_mods", a)
        for name, out, problem in (
            ("optimize_links", {"checked": 0, "truncated": False}, "zero_comparisons"),
            ("optimize_weapon_tree", {"verified": 8}, "preset_plans_only"),
            ("optimize_tree", {"verified": 0}, "zero_comparisons"),
            (
                "optimize_socket_paths",
                {"checked": 1, "coverage": {"branchFinalists": 1}},
                "missing_socket_or_branch",
            ),
            ("optimize_budget", {"decision": "incomplete", "truncated": True}, "incomplete_decision"),
            (
                "weapon_sets",
                {"rows": [{"sets": [{"assigned": True, "validity": "unknown"}], "enabled": True}]},
                "invalid_assignment",
            ),
            ("context", {"pointBudget": {"free": -1}}, "point_budget"),
            ("test_changes", {"rows": [{"stats": {}}, {"error": "not verified"}]}, "no_valid_replay"),
        ):
            with self.subTest(name=name):
                self.assertIn(problem, check_report("pob_" + name, {"plans": [{}]}, out)[0])

    def test_bounded_and_partial_are_distinct(self):
        issues, facts = check_report(
            "pob_optimize_links",
            {},
            {"total": 7, "checked": 20, "searchStatus": "shortlist_only", "exhaustive": False},
        )
        self.assertFalse(issues)
        self.assertTrue(facts["bounded"])
        self.assertIn(
            "truncated",
            check_report("pob_optimize_links", {}, {"checked": 1, "total": 1, "truncated": True})[0],
        )


class DispatchTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        (home / "manifest.xml").write_text('<PoBVersion><Version number="0.28.1"/></PoBVersion>')
        self.runtime = Runtime(home)
        self.runtime.main.parent.mkdir()
        self.runtime.main.write_bytes(b"-- test")
        self.runtime.builds.mkdir()
        (self.runtime.builds / "PrivateExample.xml").write_bytes(XML)
        self.server = create(self.runtime)

    async def test_real_dispatch_only(self):
        call = self.server.call_tool
        await call("pob_guide", {"tool": "pob_compare_builds"})
        await call("pob_guide", {"progress": {"steps": {"tree": "checked"}}})
        self.assertEqual(self.server.journal.seq, 0)
        with patch.object(self.runtime, "worker", return_value={"count": 2, "rows": []}):
            _, result = await call("pob_weapon_sets", {"build": BUILD})
            self.assertEqual(result["count"], 2)
        with self.assertRaises(ToolError):
            await call("pob_weapon_sets", {"build": dict(BUILD, sha256="c" * 64)})
        _, status = await call("pob_status", {})
        self.assertEqual(status["audit"]["retained"], 2)
        self.assertEqual(self.server.journal.events[-1].outcome, "failed")
        self.assertEqual(self.server.journal.events[0].source, revision(BASE))
        self.assertEqual(create(self.runtime).journal.seq, 0)
        self.assertEqual(
            list(self.runtime.builds.iterdir()), [self.runtime.builds / "PrivateExample.xml"]
        )

    async def test_second_pass_automatically_reuses_equipment_and_never_acts_on_keep(self):
        replay = {"changes": [HELM], "after_equipping": [HELM]}
        args = {"goals": [{"build": BUILD}], "budget": 10, "second_pass": {"areas": ["sets"]}}

        def fake(request):
            if request.get("bundles"):
                stats = dict.fromkeys(METRICS + EXTRA_STATS, 0)
                return {
                    "rows": [
                        {
                            "stats": dict(
                                stats,
                                Life=life,
                                TotalDPS=100,
                                TotalEHP=600,
                                PhysicalMaximumHitTaken=320,
                            ),
                            "nodes": {},
                        }
                        for life in (300, 350)
                    ]
                }
            self.assertEqual(request["afterEquipment"], [HELM])
            return {"rows": [{"stats": {"Life": 350}}], "total": 1}

        with (
            patch("pob2_mcp.budget.optimize_budget") as budget,
            patch.object(self.runtime, "worker", side_effect=fake) as run,
        ):
            budget.return_value = {"current": {"replay": replay}, "decision": "keep"}
            _, result = await self.server.call_tool("pob_optimize_budget", args)
            self.assertEqual(result["secondPass"]["status"], "not_applicable")
            run.assert_not_called()
            budget.return_value = {"current": {"replay": replay}, "decision": "review_upgrade"}
            _, result = await self.server.call_tool("pob_optimize_budget", args)
            detail = result["secondPass"]
            self.assertEqual(detail["total"], 3)
            self.assertEqual(detail["reports"][0]["preview"][1]["delta"]["Life"], 50)
            self.assertTrue(detail["complete"], [(p["tool"], p["issues"]) for p in detail["reports"]])
            self.assertEqual(run.call_count, 3)
            self.assertFalse(detail["submitted"])
            events = self.server.journal.events
            stamp = detail["afterEquipping"]["equipmentSha256"]
            self.assertEqual([e.equipment for e in events][-4:], [None, stamp, stamp, None])
            self.assertEqual(events[-1].facts["staged"], stamp)
            self.assertEqual(self.server.journal.errors, 0)
            self.assertEqual((self.runtime.builds / "PrivateExample.xml").read_bytes(), XML)

    async def test_continuation_does_not_mix_sources_or_claim_completion(self):
        opts = {"areas": ["sets"], "max_steps": 1}
        args = {"goals": [{"build": BUILD}], "options": opts}
        with patch.object(self.runtime, "worker", return_value={"count": 1, "total": 1, "rows": [{}]}):
            _, first = await self.server.call_tool("pob_reoptimize", args)
            self.assertFalse(first["complete"])
            self.assertEqual(first["nextOffset"], 1)
            opts["offset"] = 1
            opts["expected_plan_id"] = "0" * 64
            with self.assertRaisesRegex(ToolError, "plan changed"):
                await self.server.call_tool("pob_reoptimize", args)
            opts["expected_plan_id"] = first["planId"]
            _, last = await self.server.call_tool("pob_reoptimize", args)
            self.assertEqual(first["planId"], last["planId"])
            self.assertIsNone(last["nextOffset"])
            self.assertFalse(last["complete"])
            with self.assertRaises(ToolError):
                await self.server.call_tool(
                    "pob_reoptimize", args | {"goals": [{"build": dict(BUILD, sha256="c" * 64)}]}
                )

    async def test_native_compare_is_mandatory_and_incomplete_is_visible(self):
        target = XML.replace(b"40", b"41")
        (self.runtime.builds / "Other.xml").write_bytes(target)
        args = {"build": BUILD, "target": {"name": "Other"}, "section": "all", "limit": 1}

        def fake(request):
            section = request["analysis"]["section"]
            if section == "items":
                return {"error": "private test detail"}
            return {
                "section": section,
                "total": 3,
                "unscored": 2,
                "base": {"group": 1},
                "target": {"group": 3},
                "rows": [{"delta": 1}],
                "metric": "TotalDPS",
                "customModifiersDiffer": True,
            }

        with patch.object(self.runtime, "worker", side_effect=fake) as run:
            _, result = await self.server.call_tool("pob_compare_builds", args)
            self.assertEqual(run.call_count, 7)
            self.assertFalse(result["complete"])
            self.assertEqual(result["errors"], {"items": "compare_failed"})
            self.assertNotIn("private test detail", str(result))
            self.assertEqual(result["sections"]["nodes"]["unscored"], 2)
            self.assertEqual(result["sections"]["config"]["nextOffset"], 1)
            self.assertEqual(self.server.journal.events[-1].outcome, "limited")
            for change in (
                {"offset": 2},
                {"target": {"name": BUILD["name"]}},
                {"target": {"name": "Other", "sha256": "a" * 64}},
            ):
                with self.assertRaises(ToolError):
                    await self.server.call_tool("pob_compare_builds", args | change)
            self.assertEqual(run.call_count, 7)

    async def test_audit_never_accepts_declarations_or_the_wrong_target(self):
        args = {"goals": [{"build": BUILD}], "scope": "compare", "include_log": True}
        call = self.server.call_tool
        await call("pob_guide", {"progress": {"steps": {"tree": "checked", "identity": "checked"}}})
        _, empty = await call("pob_audit", args)
        self.assertEqual(empty["gaps"], ["context.1", "compare"])
        self.assertFalse(empty["complete"])
        _, bad = await call("pob_audit", args | {"reference": {"name": "NotARealFile"}})
        self.assertEqual(bad["checks"]["compare"]["status"], "failed")
        for bad in (
            {"scope": "upgrade"},
            {"scope": "free", "budget": 5},
            {"goals": [{"build": dict(BUILD, sha256=None)}]},
            {"goals": [{"build": BUILD}, {"build": dict(BUILD, name="Other")}]},
        ):
            with self.assertRaises(ToolError):
                await call("pob_audit", args | bad)
        self.server.journal.observe(
            "pob_context", {"build": BUILD}, {"contextId": "a", "metrics": {"Life": 50}, "build": BUILD}
        )
        _, wrong = await call("pob_audit", args)
        self.assertIn("context.1", wrong["gaps"])
        self.server.journal.observe(
            "pob_context",
            {"build": BUILD},
            {"contextId": "b", "metrics": {"TotalDPS": 50}, "build": BUILD},
        )
        _, ok = await call("pob_audit", args)
        self.assertNotIn("context.1", ok["gaps"])
        _, new = await call("pob_audit", args | {"since": ok["audit"]["cursor"]})
        self.assertIn("context.1", new["gaps"])

    def test_exact_gear_scope_and_variant_required(self):
        j = self.server.journal
        goals = [Scenario(build=BASE)]
        args = {"goals": [{"build": BUILD}], "rules": {}}
        gear = {
            "coverage": {"slots": [{"slot": "Helmet", "gaps": []}], "eligible": 1, "measured": 1},
            "stage": "affixes",
            "bestFree": {"move": {}},
            "owned": {"checked": 1},
        }
        j.observe("pob_analyze_gear", args, gear)
        stamp = digest([HELM])
        result = coverage(j.events, goals, None, "equipment", stamp, stamp)
        self.assertEqual(result["equipment"]["status"], "checked")
        self.assertEqual(result["after.equipment"]["status"], "missing")
        j.observe(
            "pob_analyze_gear",
            dict(args, after_equipping=[HELM]),
            dict(gear, afterEquipping={"equipmentSha256": stamp}),
        )
        trial = {"rows": [{}, {"index": 1, "stats": {"TotalDPS": 1}}]}
        args = {"build": BUILD, "rules": {}, "metrics": ["TotalDPS"], "variants": [[HELM]]}
        j.observe("pob_test_changes", dict(args, build=dict(BUILD, config=2)), trial)
        j.observe("pob_test_changes", dict(args, variants=[[dict(HELM, id=2)]]), trial)
        j.observe("pob_test_changes", dict(args, rules={"mana": "ignore"}), trial)
        result = coverage(j.events, goals, None, "equipment", stamp, stamp)
        self.assertEqual(result["after.equipment"]["status"], "checked")
        self.assertEqual(result["replay.final.1"]["status"], "missing")
        j.observe("pob_test_changes", args, trial)
        result = coverage(j.events, goals, None, "equipment", stamp, stamp)
        self.assertEqual(result["replay.final.1"]["status"], "checked")
        self.assertEqual(j.errors, 0)

    def test_receipt_must_be_current_match_price_and_package(self):
        j = self.server.journal
        live = {"source": "live", "group": 1, "token": "b" * 32}
        goals = [Scenario(build=ReportBuild.model_validate(live))]
        args = {"goals": [{"build": live}], "budget": 10, "currency": "div", "rules": {}}
        offer = {"run_id": "example", "slot": "Helmet", "key": "abc"}
        budget = {
            "currency": "div",
            "decision": "review_upgrade",
            "budget": 10,
            "current": {"best": {"recheck": {"offers": [offer]}}, "replay": {"changes": [HELM]}},
        }
        j.observe("pob_optimize_budget", args, budget)

        def verify():
            return coverage(j.events, goals, None, "upgrade", budget=10)["availability"]["status"]

        row = {
            "withinBudget": True,
            "availabilityVerified": True,
            "offers": [
                {
                    "original_run_id": "example",
                    "slot": "Helmet",
                    "key": "abc",
                    "status": "repriced",
                    "ageSeconds": 1,
                }
            ],
        }
        data = {
            "state": "complete",
            "availabilityVerified": True,
            "currency": "div",
            "maxAgeSeconds": 20,
            "rows": [row],
        }
        j.observe("pob_trade_recheck", {"token": live["token"]}, data)
        self.assertEqual(verify(), "missing")
        row["offers"][0]["status"] = "same"
        j.observe("pob_trade_recheck", {"token": live["token"]}, data)
        self.assertEqual(verify(), "checked")
        with patch("pob2_mcp.audit_report.monotonic", return_value=float("inf")):
            self.assertEqual(verify(), "missing")
        self.assertEqual(j.errors, 0)
