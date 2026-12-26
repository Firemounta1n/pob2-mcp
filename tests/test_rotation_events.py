"""Secondary effects and delayed events, independent of PoB or a specific class."""

import unittest

import test_rotation_timeline as baseline
from test_rotation_values import row

from pob2_mcp.rotation_events import validate_events
from pob2_mcp.rotation_inputs import Pool, Script, Trigger
from pob2_mcp.rotation_timeline import simulate
from pob2_mcp.rotation_values import read_values


class RotationEvents(unittest.TestCase):
    setUp = baseline.RotationTimelineTests.setUp
    ability = baseline.RotationTimelineTests.ability

    def play(self, rules, opening=None, *, seconds=5, checks=(), trials=1, seed=3, budget=None, **kw):
        rules = {k: Trigger(**v) for k, v in rules.items()}
        validate_events(self.actions, rules, seconds, trials, 1)
        script = Script(name="sample", opening=opening or ["main"], **kw)
        return simulate(
            script,
            self.actions,
            self.values,
            self.pools,
            seconds,
            0,
            list(checks),
            120,
            triggers=rules,
            trials=trials,
            seed=seed,
            budget=budget,
        )

    def test_expiry_extension_keeps_original_rate_and_moves_next_event_once(self):
        self.ability("main", "dps", duration=1, seconds=0.5)
        self.ability("child", secondary=True)
        rules = {
            "extend": {
                "event": "at",
                "times": [0, 0.75, 1, 1.3, 1.4, 2.5],
                "extend": {"target": "main", "fraction": 0.4, "max_extra": 1},
            },
            "end": {"event": "expire", "source": "main", "effect": "child"},
        }
        result = self.play(rules, checks=[0.5, 1.5, 2.49, 2.5])
        self.assertAlmostEqual(result["extendedSeconds"]["main"], 1)
        self.assertEqual(result["triggered"], {"child": 1})
        self.assertEqual(result["procs"]["extend"]["noExtensionTarget"], 2)
        self.assertEqual(result["procs"]["extend"]["atCap"], 1)
        self.assertAlmostEqual(result["damage"], 300)
        self.assertAlmostEqual(result["firstCompletion"]["child"], 2.5)
        self.assertAlmostEqual(result["checkpoints"][1]["damage"], 100)
        self.assertAlmostEqual(result["checkpoints"][2]["damage"], 199)
        self.assertAlmostEqual(result["checkpoints"][3]["damage"], 300)

    def test_renewal_removes_stale_ticks_and_expiry(self):
        self.ability("main", "dps", duration=1)
        self.ability("shot", secondary=True)
        rules = {
            "pulse": {"event": "tick", "source": "main", "interval": 0.25, "effect": "shot"},
            "end": {"event": "expire", "source": "main", "effect": "shot"},
        }
        r = self.play(rules, ["main", {"wait": 0.125}, "main"])
        self.assertEqual(r["procs"]["pulse"]["fired"], 4)
        self.assertEqual(r["procs"]["end"]["fired"], 1)
        self.assertAlmostEqual(r["instanceSeconds"]["main"], 1.375)

    def test_delayed_paid_proc_does_not_consume_action_time_or_change_regen(self):
        self.ability("main", "utility", seconds=1, mana_rate=10)
        self.ability("shot", secondary=True, mana=30, mana_rate=900, weapon=2)
        r = self.play(
            {"p": {"event": "finish", "source": "main", "delay": 0.25, "effect": "shot"}},
            ["main", "main"],
            seconds=2,
            mana=20,
            checks=[1.2, 1.25],
        )
        self.assertEqual(r["triggered"], {"shot": 1})
        self.assertEqual(r["procs"]["p"]["outsideWindow"], 1)
        self.assertEqual(r["completed"], {"main": 2})
        self.assertAlmostEqual(r["mana"], 10)
        self.assertEqual([x["damage"] for x in r["checkpoints"]], [0, 100])

    def test_stacks_expire_independently_and_refresh_at_cap(self):
        self.ability("main", "utility")
        self.ability("orb", "dps", secondary=True, max_active=2, contact=0.5, duration=2)
        self.ability("zone", "dps", secondary=True, damage=20, duration=1)
        rules = {
            "spawn": {"event": "at", "times": [0.5, 1, 1.5], "effect": "orb"},
            "end": {"event": "expire", "source": "orb", "effect": "zone"},
        }
        r = self.play(rules)
        self.assertEqual(r["triggered"], {"orb": 3, "zone": 2})
        self.assertEqual(r["peakActive"], {"orb": 2, "zone": 1})
        self.assertEqual(r["instanceSeconds"], {"orb": 5, "zone": 1.5})
        self.assertAlmostEqual(r["byAction"]["orb"], 250)
        self.assertAlmostEqual(r["byAction"]["zone"], 30)

    def test_no_self_funding_or_overdraft_shared_cooldown(self):
        self.ability("main", "utility")
        self.ability("shot", secondary=True, cooldown=0.2, mana=40, life=10)
        r = self.play(
            {
                "a": {"event": "at", "times": [0.1, 0.4, 0.7], "effect": "shot"},
                "b": {"event": "at", "times": [0.25], "effect": "shot"},
            },
            mana=60,
        )
        self.assertEqual(r["procs"]["b"]["blocked_cooldown"], 1)
        self.assertEqual(r["procs"]["a"]["blocked_mana"], 2)
        self.assertEqual(r["resources"]["mana"]["spent"], 40)
        self.assertEqual(r["resources"]["life"]["spent"], 10)
        r = self.play(
            {"a": {"event": "at", "times": [0.1], "effect": "shot", "life_gain": 50}}, life=10
        )
        self.assertEqual(r["procs"]["a"]["blocked_life"], 1)
        self.assertEqual(r["life"], 10)

    def test_wait_for_pending_gain_and_check_expiring_condition(self):
        self.pools["buff"] = Pool(cap=1, duration=0.5)
        self.ability("main", "utility", mana=60)
        self.ability("shot", secondary=True)
        r = self.play(
            {
                "a": {"event": "at", "times": [0.2], "mana_gain": 65, "gain": {"buff": 1}},
                "b": {"event": "at", "times": [0.4, 0.7], "requires": {"buff": 1}, "effect": "shot"},
            },
            mana=0,
        )
        self.assertAlmostEqual(r["waitSeconds"], 0.2)
        self.assertAlmostEqual(r["firstCompletion"]["main"], 0.45)
        self.assertEqual(r["triggered"], {"shot": 1})

    def test_partial_burst_and_seeded_trials(self):
        self.ability("main", "burst", seconds=2)
        self.ability("shot", secondary=True)
        rules = {
            "a": {
                "event": "during",
                "source": "main",
                "attempts": 10,
                "every": 2,
                "effect": "shot",
                "chance": 0.5,
            }
        }
        a = self.play(rules, seconds=1, trials=64)
        self.assertEqual(a, self.play(rules, seconds=1, trials=64))
        self.assertEqual(a["procs"]["a"]["attempts"], 5)
        self.assertAlmostEqual(a["linearBurstEstimate"] - a["damage"], 50)
        self.assertGreater(a["distribution"]["meanDamage"], 0)
        self.assertLess(a["distribution"]["meanDamage"], 200)
        self.assertAlmostEqual(
            a["distribution"]["meanDamage"], a["distribution"]["meanProcs"]["a"] * 100
        )

    def test_delayed_extension_cannot_revive_finished_effect(self):
        self.ability("main", "dps", duration=0.5)
        rules = {
            "a": {
                "event": "at",
                "times": [0.1, 0.4],
                "while_active": "main",
                "delay": 0.5,
                "extend": {"target": "main", "fraction": 1, "max_extra": 1},
            }
        }
        r = self.play(rules)
        self.assertEqual(r["extendedSeconds"], {})
        self.assertEqual(r["procs"]["a"]["inactive"], 1)
        self.assertEqual(r["procs"]["a"]["noExtensionTarget"], 1)
        r = self.play(rules, ["main", {"wait": 0.36}, "main"])
        self.assertEqual(r["extendedSeconds"], {})
        self.assertAlmostEqual(r["instanceSeconds"]["main"], 1)

    def test_validation_and_limits(self):
        self.ability("main", "utility")
        self.ability("orb", "dps", secondary=True, duration=1)
        for rule in [
            {"event": "expire", "source": "orb", "effect": "orb"},
            {"event": "at", "source": "main", "times": [1], "effect": "orb"},
            {"event": "at", "times": [6], "effect": "orb"},
            {"event": "tick", "source": "main", "interval": 0.25, "effect": "orb"},
            {"event": "finish", "source": "main", "effect": "main"},
            {"event": "finish", "source": "main", "effect": "orb", "chance": float("inf")},
            {"event": "during", "source": "main", "effect": "orb"},
        ]:
            with self.assertRaises(ValueError):
                self.play({"t": rule})
        with self.assertRaisesRegex(ValueError, "Event limit"):
            self.play({"t": {"event": "at", "times": [1, 2], "effect": "orb"}}, budget=[1])

    def test_periodic_basis_and_unknown_costs(self):
        data = row(
            AverageDamage=3, HitSpeed=4, TotalDPS=12, TotalDotInstance=7, Duration=1, SkillTriggerRate=2
        )
        self.assertEqual(read_values(data, "dot", secondary=True)["damage"], 7)
        self.assertEqual(read_values(data, "dps", secondary=True)["damage"], 12)
        data["stats"]["TotalDPS"] = 24
        with self.assertRaisesRegex(ValueError, "single instance"):
            read_values(data, "dps", secondary=True)
        data["stats"]["ManaCost"] = 7
        with self.assertRaisesRegex(ValueError, "waive"):
            read_values(data, "hit", secondary=True, free=True)
        data["stats"].pop("ManaCost")
        data["stats"].pop("ManaHasCost", None)
        with self.assertRaisesRegex(ValueError, "upfront"):
            read_values(data, "hit", secondary=True)
        self.assertEqual(read_values(data, "hit", secondary=True, free=True)["mana"], 0)
