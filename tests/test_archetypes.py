"""An empty Full DPS checkbox must not break explicit per-goal group selection."""

import os
import tempfile
import unittest
from pathlib import Path

from test_combat_inputs import XML

from pob2_mcp.analysis import ReportBuild, evaluate_report
from pob2_mcp.budget import BudgetOption, optimize_budget
from pob2_mcp.context import describe
from pob2_mcp.purchases import Scenario
from pob2_mcp.runtime import Runtime


@unittest.skipUnless(os.environ.get("POB2_TEST_HOME"), "Requires native PoB")
class NativeArchetypes(unittest.TestCase):
    def test_explicit_groups_reach_the_budget_baseline_without_editing_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = Runtime(os.environ["POB2_TEST_HOME"], Path(tmp))
            path = Path(tmp) / "Example.xml"
            for gem in (b"Spark", b"Weaver's Trap", b"Poison Trap"):
                with self.subTest(gem=gem):
                    source = XML.replace(b"Spark", gem)
                    if gem == b"Weaver's Trap":
                        # The thrower by itself has no damaging payload.
                        source = source.replace(b'Momentum" level="1', b'Poison Trap" level="9')
                        source = source.replace(
                            b"<Config ",
                            b'<Items activeItemSet="1"><Item id="1">\nRarity: NORMAL\n'
                            b'Basket Trap\nItem Level: 70\nImplicits: 0\n</Item><ItemSet id="1">'
                            b'<Slot name="Weapon 1" itemId="1"/></ItemSet></Items><Config ',
                        )
                    path.write_bytes(source)
                    build = ReportBuild(
                        source="saved", name="Example", config=2, group=1, full_dps_groups=[1]
                    )
                    context = describe(runtime, build, False, False)
                    selected = ReportBuild.model_validate(context["build"])
                    self.assertEqual(context["mechanics"]["traits"]["trap"], gem != b"Spark")
                    report = evaluate_report(runtime, selected, "full_dps")
                    self.assertGreater(report["fullDPS"], 0, report["groups"])
                    trial = BudgetOption(
                        key="quality",
                        cost=0,
                        changes=[{"op": "skill", "group": 1, "gem": 1, "quality": 10}],
                    )
                    result = optimize_budget(
                        runtime,
                        [Scenario(build=selected, metric="FullDPS")],
                        0,
                        "div",
                        options=[trial],
                    )
                    value = result["goals"][0]["baseline"]["FullDPS"]
                    self.assertGreater(value, 0)
                    self.assertAlmostEqual(value, context["metrics"]["FullDPS"])
                    self.assertAlmostEqual(value, report["fullDPS"])
                    if gem == b"Weaver's Trap":
                        self.check_nested_active(runtime, selected)
                    self.assertEqual(path.read_bytes(), source)

    def check_nested_active(self, runtime, selected):
        trial = {"op": "skill", "group": 1, "gem": 2, "level": 10}
        result = optimize_budget(
            runtime,
            [Scenario(build=selected, metric="FullDPS")],
            0,
            "div",
            options=[
                BudgetOption(key="nested", cost=0, changes=[trial]),
                BudgetOption(key="wrong", cost=0, changes=[dict(trial, name="Pierce I")]),
            ],
        )
        self.assertEqual([x["keys"] for x in result["rows"]], [["nested"]], result["rejected"])
        self.assertEqual(result["rows"][0]["categories"], ["active"])
        self.assertGreater(result["rows"][0]["goals"][0]["delta"]["FullDPS"], 0)
        self.assertEqual(result["rejected"][0]["reason"], "active_gem_name_forbidden")

    def test_support_cannot_be_leveled_as_a_nested_active(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = Runtime(os.environ["POB2_TEST_HOME"], Path(tmp))
            path = Path(tmp) / "Example.xml"
            path.write_bytes(XML)
            selected = ReportBuild(source="saved", name="Example", config=2, group=1)
            trial = BudgetOption(
                key="wrong",
                cost=0,
                changes=[{"op": "skill", "group": 1, "gem": 2, "level": 10}],
            )
            result = optimize_budget(
                runtime,
                [Scenario(build=selected, metric="TotalDPS")],
                0,
                "div",
                options=[trial],
            )
            self.assertEqual(result["rejected"][0]["reason"], "support_name_required")
            self.assertEqual(path.read_bytes(), XML)
