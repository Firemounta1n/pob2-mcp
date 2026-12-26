"""Keep a single target and verify the actual sources of detached trial effects."""

import os
import unittest
from contextlib import chdir
from unittest.mock import Mock, patch

from test_trade_screen import GRANT, RING, WAND, XML

from pob2_mcp.encounter import Phase, encounter
from pob2_mcp.rotation import _compile, _setups
from pob2_mcp.rotation_inputs import Ability
from pob2_mcp.runtime import PACKAGE, Runtime
from pob2_mcp.trade_rotation import TradeRotation, _run
from pob2_mcp.worker import run

BASE = {"source": "saved", "name": "Synthetic", "group": 2}


class ScenarioIntegrity(unittest.TestCase):
    def test_conditional_combat_must_not_shadow_profile_overrides(self):
        opts = {"conditionEnemyShocked": True}
        action = Ability(
            build=dict(BASE, profile="boss", overrides=opts),
            mode="hit",
            conditions=[{"when": {"PowerCharges": 1}, "combat": {"conditionEnemyShocked": False}}],
        )
        with self.assertRaisesRegex(ValueError, "overrides"):
            _setups({"cast": action})
        # A condition is still allowed to replace a regular combat checkbox.
        setup = action.model_copy(
            update={"build": action.build.model_copy(update={"overrides": None, "combat": opts})}
        )
        cases, _ = _setups({"cast": setup})
        self.assertEqual([q["combat"]["conditionEnemyShocked"] for q in cases], [True, False])

    def test_all_encounter_phases_share_target_type_and_level(self):
        phases = [
            Phase(
                name=name,
                seconds=1,
                actions=[{"build": dict(BASE, profile=name), "mode": "utility", "paid_uses": 0}],
            )
            for name in ("boss", "mapping")
        ]
        runtime = Mock()
        with patch("pob2_mcp.encounter.pin_snapshot", return_value=({}, {})):
            for target, level in (("None", 82), ("Pinnacle", 83), ("Pinnacle", 82)):
                rows = [
                    {
                        "selection": {"group": 2, "config": 1, "enemyIsBoss": boss, "enemyLevel": n},
                        "stats": {},
                    }
                    for boss, n in (("Pinnacle", 82), (target, level))
                ]
                runtime.worker.return_value = {"rows": rows}
                if (target, level) == ("Pinnacle", 82):
                    self.assertEqual(encounter(runtime, phases, "assumed", False, False)["damage"], 0)
                else:
                    with self.assertRaisesRegex(ValueError, "one enemy"):
                        encounter(runtime, phases, "assumed", False, False)


@unittest.skipUnless(os.environ.get("POB2_TEST_HOME"), "Set POB2_TEST_HOME for real PoB reports")
class NativeIntegrity(unittest.TestCase):
    def setUp(self):
        self.runtime = Runtime(os.environ["POB2_TEST_HOME"])
        self.snapshot = {"name": "Synthetic", "xml": XML}

    def test_ordinary_and_trade_rotation_cannot_mix_enemy_profiles(self):
        spec = TradeRotation(
            actions={k: {"build": dict(BASE, profile=k), "mode": "hit"} for k in ("mapping", "boss")},
            rotations=[{"name": "test", "opening": ["mapping", "boss"]}],
            seconds=3,
        )
        setups, indices = _setups(spec.actions)
        rows = self.runtime.worker(dict(self.snapshot, encounter=setups))["rows"]
        self.assertEqual([r["selection"]["enemyIsBoss"] for r in rows], ["None", "Pinnacle"])
        with self.assertRaisesRegex(ValueError, "one enemy"):
            _compile(spec.actions, indices, rows, spec.rotations, {}, {})
        with self.assertRaisesRegex(ValueError, "one enemy"):
            _run(spec, indices, rows, [500])

    def test_bound_screen_rejects_replaced_main_grant_without_explicit_full_dps(self):
        report, context = self.runtime.worker(
            dict(
                self.snapshot,
                encounter=[
                    {
                        "modeName": "trade_screen",
                        "group": 1,
                        "config": 2,
                        "profile": "boss",
                        "swaps": [[GRANT], [WAND], [RING]],
                        "metrics": ["TotalDPS"],
                    },
                    {"modeName": "context", "group": 1, "config": 2},
                ],
            )
        )["rows"]
        for row in report["trials"][:2]:
            self.assertEqual(row["error"], "lost_trade_group")
        self.assertGreater(report["trials"][2]["stats"]["TotalDPS"], 0)
        self.assertEqual(context["stats"]["ReqStr"], 0)

    def test_check_sources_uses_trial_skills_and_replaced_item_ids(self):
        program = (
            (PACKAGE / "mechanics.lua").read_bytes()
            + b"""
SkillType={AppliesParried=1}
local group={enabled=true,set1=true,sourceItem={id=5}}
local effect={grantedEffect={name="X"},statSet={skillFlags={}}}
local skill={socketGroup=group,skillTypes={true},activeEffect=effect}
local env={weaponSet=1,player={activeSkillList={skill}}}
local b={skillsTab={socketGroupList={group}},calcsTab={mainEnv=env}}
local plan={setup={Parried={{group=1,skill="X",effect="Parried"}}}}
local missing={weaponSet=1,player={activeSkillList={}}}
assert(not mechanics.checkSources(plan,b))
assert(not mechanics.checkSources(plan,b,env,{[3]=true}))
assert(mechanics.checkSources(plan,b,missing,{})=="lost_source_Parried")
assert(mechanics.checkSources(plan,b,env,{[5]=true})=="lost_source_Parried")
return "ok"
"""
        )
        with chdir(self.runtime.home), os.add_dll_directory(str(self.runtime.home)):
            self.assertEqual(run(program, b"{}"), b"ok")
