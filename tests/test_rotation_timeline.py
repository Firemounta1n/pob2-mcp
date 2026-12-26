"""Synthetic rotations check event timing independently of PoB or a live build."""

import unittest

from pob2_mcp.rotation_inputs import Ability, Pool, Script
from pob2_mcp.rotation_timeline import simulate


class RotationTimelineTests(unittest.TestCase):
    def setUp(self):
        self.actions = {}
        self.values = {}
        self.pools = {}

    def ability(
        self,
        name,
        mode="hit",
        *,
        weapon=1,
        seconds=0.25,
        damage=100,
        cooldown=0,
        life=0,
        mana=0,
        life_rate=0,
        mana_rate=0,
        **options,
    ):
        group = len(self.actions) + 1
        self.actions[name] = action = Ability(
            build={"source": "saved", "name": "Example", "group": group, "weapon_set": weapon},
            mode=mode,
            **options,
        )
        self.values[name] = [
            {
                "selection": {"group": group, "weaponSet": weapon},
                "time": seconds,
                "timeSource": "use_time",
                "cooldown": cooldown,
                "duration": action.duration or 0,
                "damage": 0 if mode == "utility" else damage,
                "metric": {
                    "burst": "AverageBurstDamage",
                    "dps": "TotalDPS",
                    "hit": "AverageDamage",
                    "utility": "utility",
                }[mode],
                "life": life,
                "mana": mana,
                "lifeCap": 500,
                "manaCap": 100,
                "lifeRate": life_rate,
                "manaRate": mana_rate,
                "requires": action.requires,
                "spend": action.spend,
                "gain": action.gain,
                "warnings": [],
            }
        ]

    def play(self, opening, *, seconds=5, swap=0, checkpoints=(), **options):
        script = Script(name="Test", opening=opening, **options)
        return simulate(
            script, self.actions, self.values, self.pools, seconds, swap, list(checkpoints), 100
        )

    @staticmethod
    def at(result):
        return {entry["at"]: entry["damage"] for entry in result["checkpoints"]}

    def test_upfront_spend_cannot_be_funded_by_own_post_use_gain(self):
        self.pools["charge"] = Pool(cap=1)
        self.ability("setup", "utility", gain={"charge": 1})
        self.ability("strike", spend={"charge": 1}, gain={"charge": 1})
        out = self.play(["strike", "setup", "strike", "strike"], on_block="skip")
        self.assertEqual(out["completed"]["strike"], 2)
        self.assertEqual(out["damage"], 200)
        self.assertEqual([x["action"] for x in out["blocked"]], ["strike"])
        self.assertEqual(out["blocked"][0]["at"], 0)

    def test_cooldown_starts_on_use_and_policy_is_per_step(self):
        self.ability("hit", cooldown=1)
        out = self.play(
            ["hit", {"action": "hit", "on_block": "skip"}, "hit"],
            checkpoints=[0.5, 1.125, 1.375],
        )
        self.assertEqual(out["completed"]["hit"], 2)
        self.assertEqual(self.at(out)[0.5], 100)
        self.assertEqual(self.at(out)[1.125], 100)
        self.assertEqual(self.at(out)[1.375], 200)
        self.assertEqual(out["blocked"][0]["action"], "hit")

    def test_unaffordable_use_waits_for_actual_recovery(self):
        self.ability("hit", seconds=1, mana=20, mana_rate=10)
        out = self.play(["hit", "hit"], mana=20, checkpoints=[1.5, 2.5, 3.5])
        self.assertEqual(self.at(out)[1.5], 100)
        self.assertEqual(self.at(out)[2.5], 100)
        self.assertEqual(self.at(out)[3.5], 200)
        self.assertAlmostEqual(out["averageDps"], 40)

    def test_persistent_contact_starts_at_completion_and_refreshes_once(self):
        self.ability("disk", "dps", seconds=0.5, duration=3, contact=0.5)
        out = self.play(["disk", "disk"], checkpoints=[0.25, 0.75, 1.25, 4.5])
        # A single effect from 0.5 to 4.0, with 50% target contact.
        self.assertEqual(self.at(out)[0.25], 0)
        self.assertAlmostEqual(self.at(out)[0.75], 12.5)
        self.assertAlmostEqual(self.at(out)[1.25], 37.5)
        self.assertAlmostEqual(self.at(out)[4.5], 175)
        self.assertAlmostEqual(out["damage"], 175)

    def test_persistent_effect_does_not_add_a_second_recovery_stream(self):
        self.ability("disk", "dps", seconds=0.5, duration=4, mana_rate=10)
        self.ability("hit", mana=20, mana_rate=10)
        out = self.play(["disk", {"wait": 1}, "hit"], mana=0, on_block="skip")
        # At 1.5 only 15 mana has accrued, even though the disk is active.
        self.assertEqual(out["completed"].get("hit", 0), 0)
        self.assertEqual(out["blocked"][0]["action"], "hit")

    def test_stack_can_expire_during_weapon_swap(self):
        self.pools["charge"] = Pool(cap=1, duration=0.5)
        self.ability("setup", "utility", weapon=2, gain={"charge": 1})
        self.ability("hit", weapon=1, requires={"charge": 1})
        quick = self.play(["setup", "hit"], swap=0.125)
        slow = self.play(["setup", "hit"], swap=0.75, on_block="stop")
        self.assertEqual(quick["damage"], 100)
        self.assertEqual(slow["damage"], 0)
        self.assertEqual(slow["blocked"][0]["action"], "hit")

    def test_conditional_variant_spends_its_bonus_only_once(self):
        self.pools["empower"] = Pool(cap=1)
        self.ability(
            "hit",
            conditions=[
                {
                    "when": {"empower": 1},
                    "combat": {"conditionEmpowered": True},
                    "spend": {"empower": 1},
                }
            ],
        )
        self.values["hit"].append({**self.values["hit"][0], "damage": 180, "spend": {"empower": 1}})
        out = self.play(["hit", "hit"], initial={"empower": 1}, checkpoints=[0.375])
        self.assertEqual(self.at(out)[0.375], 180)
        self.assertEqual(out["damage"], 280)

    def test_incomplete_burst_cannot_supply_damage_at_window_end(self):
        self.ability("burst", "burst", seconds=1.5, damage=600)
        short = self.play(["burst"], seconds=1)
        whole = self.play(["burst"], seconds=2, checkpoints=[1.25, 1.75])
        self.assertEqual(short["damage"], 0)
        self.assertAlmostEqual(short["linearBurstEstimate"], 400)
        self.assertEqual(short["completed"].get("burst", 0), 0)
        self.assertEqual(self.at(whole)[1.25], 0)
        self.assertEqual(self.at(whole)[1.75], 600)
        self.assertEqual(whole["averageDps"], 300)
        self.assertAlmostEqual(whole["checkpoints"][0]["linearBurstEstimate"], 500)
        self.assertAlmostEqual(whole["linearBurstEstimate"], 600)

    def test_wait_cannot_borrow_recovery_from_the_next_cast(self):
        self.ability("first", mana=100)
        self.ability("next", mana=20, mana_rate=10)
        row = self.play(["first", "next"])
        self.assertEqual(row["completed"], {"first": 1})
        self.assertEqual(row["mana"], 0)
        self.assertEqual(row["blocked"][0]["reason"], "mana")

    def test_cannot_repeat_a_one_charge_snapshot_with_three_stacks(self):
        self.pools["FrenzyCharges"] = Pool(cap=3)
        self.ability("hit", spend={"FrenzyCharges": 1})
        self.values["hit"][0]["exactCharges"] = ["FrenzyCharges"]
        row = self.play([], loop=["hit"], initial={"FrenzyCharges": 3})
        self.assertEqual(row["damage"], 0)
        self.assertIn("charge_snapshot_mismatch", row["blocked"][0]["reason"])

    def test_partial_burst_pays_immediately_but_receives_no_completion_gain(self):
        self.pools["charge"] = Pool(cap=1)
        self.ability("burst", "burst", seconds=2, life=25, mana=10, gain={"charge": 1})
        out = self.play(["burst"], seconds=1)
        self.assertEqual(out["started"], {"burst": 1})
        self.assertEqual(out["completed"], {})
        self.assertEqual(out["counters"]["charge"], 0)
        self.assertEqual((out["life"], out["mana"]), (475, 90))

    def test_cooldown_wait_rechecks_expired_condition(self):
        self.pools["empower"] = Pool(cap=1, duration=0.5)
        self.ability(
            "hit",
            cooldown=1,
            conditions=[{"when": {"empower": 1}, "combat": {"conditionEmpowered": True}}],
        )
        self.values["hit"].append({**self.values["hit"][0], "damage": 150})
        out = self.play(["hit", "hit"], initial={"empower": 1})
        self.assertEqual(out["damage"], 250)
        self.assertAlmostEqual(out["waitSeconds"], 0.75)
        self.assertEqual(out["counters"]["empower"], 0)

    def test_only_skipped_loop_stalls_and_cannot_pay_last_life(self):
        self.ability("hit", life=50)
        out = self.play([], loop=["hit"], life=50, on_block="skip")
        self.assertEqual(out["status"], "stalled")
        self.assertEqual(out["life"], 50)
        self.assertEqual(out["blocked"][0]["reason"], "life")
        self.assertEqual(out["damage"], 0)

    def test_life_depletion_clips_persistent_damage_and_future_actions(self):
        self.ability("disk", "dps", seconds=0.5, duration=4, life_rate=-20)
        self.ability("hit")
        out = self.play(["disk", {"wait": 2}, "hit"], life=40, checkpoints=[1, 3])
        self.assertEqual(out["status"], "life_depleted")
        self.assertEqual(out["life"], 0)
        self.assertEqual(out["completed"], {"disk": 1})
        self.assertAlmostEqual(self.at(out)[1], 50)
        self.assertAlmostEqual(self.at(out)[3], 150)
        self.assertAlmostEqual(out["damage"], 150)
