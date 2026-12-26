"""Synthetic MAIN rows exercise per-activation timing and resource semantics."""

import unittest

from pob2_mcp.rotation_values import read_values


def row(**values):
    return {
        "selection": {"group": 1},
        "stats": {
            "Time": 0.25,
            "LifeHasCost": False,
            "ManaCost": 25,
            "LifeUnreserved": 1200,
            "ManaUnreserved": 100,
            "LifeRegenRecovery": -15,
            "ManaRegenRecovery": 8,
            **values,
        },
    }


class RotationValuesTests(unittest.TestCase):
    def test_dual_wield_burst_paid_once(self):
        x = row(
            Speed=4,
            AverageDamage=20,
            AverageBurstDamage=240,
            AverageBurstHits=12,
            DpsMultiplier=2,
            ShowBurst=True,
            TotalDPS=160,
            LifeCost=100,
            LifeHasCost=True,
            LifePerSecondCost=400,
            LifeLeechRateTotal=200,
            NetManaRegen=0,
        )
        result = read_values(x, "burst")
        self.assertEqual(result["time"], 1.5)
        self.assertEqual(result["timeSource"], "AverageBurstDamage/TotalDPS")
        self.assertEqual(result["damage"], 240)
        self.assertEqual(result["life"], 100)
        self.assertEqual(result["lifeCap"], 1200)
        self.assertEqual(result["lifeRate"], -15)
        self.assertEqual(result["manaRate"], 0)
        self.assertEqual(read_values(x, "hit")["damage"], 20)
        self.assertEqual(read_values(x, "burst", use_time=1.2)["time"], 1.2)

    def test_warcry_animation_and_cooldown_are_distinct(self):
        x = row(Time=8, Cooldown=8, EffectiveCooldown=4, WarcryCastTime=0.8, Duration=7)
        result = read_values(x, "utility")
        self.assertEqual(result["cooldown"], 8)
        self.assertEqual(result["time"], 0.8)
        self.assertEqual(result["duration"], 0)
        self.assertEqual(result["damage"], 0)
        self.assertEqual(result["life"], 0)
        self.assertEqual(read_values(x, "utility", cooldown=0)["cooldown"], 0)
        self.assertIn("bypass", str(result["warnings"]))

    def test_ambiguous_time_requires_override(self):
        x = row(Time=2, Cooldown=2)
        with self.assertRaisesRegex(ValueError, "use_time"):
            read_values(x, "utility", cooldown=0)
        self.assertEqual(read_values(x, "utility", use_time=0.5)["time"], 0.5)
        self.assertEqual(read_values(row(Time=2, Cooldown=2, CastRate=2), "utility")["time"], 0.5)
        self.assertEqual(read_values(row(Time=None, Speed=5), "utility")["time"], 0.2)
        with self.assertRaisesRegex(ValueError, "use_time"):
            read_values(row(SkillTriggerRate=2), "utility")

    def test_persistent_rate_is_not_a_burst_or_cast_frequency(self):
        x = row(TotalDPS=100, Duration=6, HitSpeed=10, AverageBurstDamage=10, ShowBurst=True)
        result = read_values(x, "dps")
        self.assertEqual(result["time"], 0.25)
        self.assertEqual(result["duration"], 6)
        self.assertEqual(result["damage"], 100)
        self.assertEqual(read_values(x, "dps", duration=3)["duration"], 3)
        with self.assertRaisesRegex(ValueError, "use_time"):
            read_values(x, "burst")

    def test_invalid_or_unavailable_values_do_not_become_free(self):
        for data, mode, options in [
            ({"error": "failed"}, "hit", {}),
            (row(), "bad", {}),
            (row(), "utility", {"use_time": 0}),
            (row(), "utility", {"duration": 1}),
            (row(), "utility", {"cooldown": float("inf")}),
            (row(LifeHasCost=True), "utility", {}),
            (row(ManaCost=-1), "utility", {}),
            (row(LifeUnreserved=-1), "utility", {}),
            (row(ManaRegenRecovery=None), "utility", {}),
            (row(AverageDamage=float("nan")), "hit", {}),
            (row(AverageHit=30), "hit", {}),
            (row(TotalDPS=5), "dps", {}),
            (row(AverageBurstDamage=10), "burst", {}),
            (row(AverageBurstDamage=10, ShowBurst=True, TotalDPS=0), "burst", {}),
        ]:
            with self.subTest(data=data, mode=mode, options=options), self.assertRaises(ValueError):
                read_values(data, mode, **options)

    def test_untracked_costs_and_zero_cap(self):
        x = row(RageCost=10, ESCost=20, LifePerSecondCost=10, ManaCost=0, ManaUnreserved=0)
        result = read_values(x, "utility")
        self.assertEqual(result["manaCap"], 0)
        warnings = str(result["warnings"])
        self.assertIn("RageCost", warnings)
        self.assertIn("ESCost", warnings)
        self.assertIn("Continuous Life", warnings)
