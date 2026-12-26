"""Timing regressions for PoB repeats, weighted strikes, checkpoints and trigger trials."""

import unittest

import test_rotation_timeline as base

from pob2_mcp.rotation_events import validate_events
from pob2_mcp.rotation_inputs import Ability, Script, Trigger
from pob2_mcp.rotation_strikes import compare_windows, prepare_strikes, windows
from pob2_mcp.rotation_timeline import simulate


class Strikes(unittest.TestCase):
    setUp = base.RotationTimelineTests.setUp
    ability = base.RotationTimelineTests.ability
    play = base.RotationTimelineTests.play

    def setup_burst(self, *, time=1, damage=400, average=50, **opts):
        self.ability("s", "burst", seconds=time, damage=damage, life=20, life_gain=8, **opts)
        val = self.values["s"][0]
        prepare_strikes(
            self.actions["s"],
            val,
            {"stats": {"AverageBurstHits": 8, "AverageDamage": average}, "simultaneousBurstHits": 2},
        )
        return val

    def test_dual_unfinished_has_no_finish_grant(self):
        v = self.setup_burst()
        self.assertEqual(v["strikeOffsets"], [0.25, 0.5, 0.75, 1])
        part = self.play(["s"], seconds=0.5, checkpoints=[0.20, 0.25, 0.49, 0.5])
        self.assertEqual(part["strikes"], {"s": 2})
        self.assertEqual(part["damage"], 0)
        self.assertEqual(part["life"], 480)
        self.assertEqual(part["strikeDamage"], 200)
        self.assertEqual([p["strikeDamage"] for p in part["checkpoints"]], [0, 100, 100, 200])
        whole = self.play(["s"], seconds=1, checkpoints=[0.5, 1])
        self.assertEqual(whole["strikeDamage"], 400)
        self.assertEqual(whole["life"], 488)
        self.assertEqual(whole["checkpoints"][-1]["strikeDamage"], 400)

    def test_explicit_times_weights_and_recovery(self):
        self.setup_burst(strike_times=[0.1, 0.2, 0.3, 0.7], strike_weights=[1, 2, 4, 1])
        r = self.play(["s"], seconds=0.75, checkpoints=[0.2])
        self.assertEqual(r["strikeDamage"], 400)
        self.assertEqual(r["life"], 480)
        self.assertEqual(r["checkpoints"][0]["strikeDamage"], 150)
        self.assertFalse(r["completed"])

    def test_repeat_penalty_and_validation(self):
        v = self.setup_burst(average=120)
        self.assertAlmostEqual(v["strikeFractions"][0], 0.4)
        b = self.actions["s"].build
        for fields in [
            {"strike_times": [0.5, 0.5]},
            {"strike_times": [0.1, 1.1]},
            {"strike_weights": [1]},
        ]:
            with self.assertRaises(ValueError):
                Ability(mode="burst", build=b, **fields)
        with self.assertRaises(ValueError):
            self.setup_burst(strike_times=[0.5])

    def test_native_windup_dual_ramp(self):
        v = self.setup_burst()
        prepare_strikes(
            self.actions["s"],
            v,
            {
                "stats": {"AverageBurstHits": 8, "AverageDamage": 50},
                "simultaneousBurstHits": 2,
                "burstProfile": {"strikes": 4, "speed": 100, "ramp": 10},
            },
        )
        self.assertEqual(v["strikeOffsets"][0], 0.5)
        out = self.play(["s"], seconds=1, checkpoints=[0.49, 0.5])
        self.assertEqual(out["checkpoints"][0]["strikeDamage"], 0)
        self.assertAlmostEqual(out["checkpoints"][1]["strikeDamage"], 400 / 4.6)
        self.assertEqual(out["strikeDamage"], 400)

    def test_sign_warning_and_fixed_windows(self):
        self.setup_burst()
        marks = windows(self.actions, 2.4, [1.34])
        a = self.play(["s", "s"], seconds=2.4, checkpoints=marks)
        self.setUp()
        self.setup_burst(time=1.2, damage=456, average=57)
        b = self.play(["s", "s"], seconds=2.4, checkpoints=marks)
        stats = compare_windows(a, b, 2.4, self.actions)
        self.assertIn("window_sign_change", stats["flags"])
        self.assertNotIn(1.34, stats["scoredAt"])
        self.assertGreater(stats["windows"][-1]["strikeDamage"], 0)
        self.assertLess(stats["windows"][0]["strikeDamage"], 0)

    def test_strike_trigger_trials_without_double_count(self):
        self.setup_burst()
        t = {"hitproc": Trigger(event="strike", source="s", chance=0.5, life_gain=1)}
        validate_events(self.actions, t, 1, 16, 1)
        r = simulate(
            Script(name="test", opening=["s"]),
            self.actions,
            self.values,
            {},
            0.6,
            0,
            [0.1, 0.4],
            30,
            triggers=t,
            trials=16,
        )
        self.assertEqual(r["procs"]["hitproc"]["attempts"], 2)
        self.assertEqual(r["distribution"]["meanStrikeDamage"], 200)
        self.assertEqual(r["distribution"]["meanWindows"][1]["strikeDamage"], 100)
        self.assertIsNone(compare_windows(r, r, 0.6, self.actions)["windows"][0]["strikeDamage"])
        self.ability("wrong")
        with self.assertRaises(ValueError):
            validate_events(
                self.actions, {"bad": Trigger(event="strike", source="wrong", life_gain=1)}, 1, 1, 1
            )
