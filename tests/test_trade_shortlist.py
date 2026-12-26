"""Package constraints are exact even when the candidate search is bounded."""

import unittest
from decimal import Decimal
from itertools import combinations
from random import Random

from pob2_mcp.trade_shortlist import shortlist


def offer(slot, key, total=1, score=1, deficits=(), gains=None):
    return {
        "slot": slot,
        "key": key,
        "total": Decimal(str(total)),
        "score": score,
        "deficits": list(deficits),
        "gains": [score] if gains is None else list(gains),
    }


def affordable(items, package, budget):
    rows = [items[i] for i in package]
    return (
        len({r["key"] for r in rows}) == len(package)
        and len({r["slot"] for r in rows}) == len(package)
        and sum(r["total"] for r in rows) <= Decimal(str(budget))
    )


class TradeShortlist(unittest.TestCase):
    def test_exact_cost_and_listing_identity(self):
        items = [
            offer("Ring 1", "same", 0.1),
            offer("Ring 2", "same", 0.1),
            offer("Ring 1", "alt", 0.2),
            offer("Ring 2", "too dear", 0.21),
            offer("Gloves", "outside", 1.1),
        ]
        picks, info = shortlist(items, 0.3, 4, 1)
        self.assertEqual(picks, [(1, 2)])
        self.assertTrue(info["exhaustive"])
        self.assertEqual(info["affordableAtLeast"], 1)
        self.assertEqual(info["bySize"], {"2": 1})

    def test_matches_brute_force_until_cutoff(self):
        rng = Random(999)
        for _ in range(60):
            items = [
                offer(str(rng.randrange(5)), str(rng.randrange(8)), rng.randrange(7)) for _ in range(10)
            ]
            budget, size = rng.randrange(13), rng.randrange(1, 5)
            expected = {
                package
                for n in range(2, size + 1)
                for package in combinations(range(len(items)), n)
                if affordable(items, package, budget)
            }
            for limit in [0, 3, 11, len(expected)]:
                picks, info = shortlist(items, budget, size, limit)
                self.assertEqual(len(picks), min(limit, len(expected)))
                self.assertEqual(len(picks), len(set(picks)))
                self.assertTrue(set(picks) <= expected)
                self.assertEqual(info["selected"], len(picks))
                self.assertEqual(info["exhaustive"], limit >= len(expected))
                self.assertEqual(info["affordableAtLeast"], min(limit + 1, len(expected)))

    def test_keep_damage_loss_that_completes_an_upgraded_weapon(self):
        items = [offer("Weapon", "high", 5, 65, [5, -12])]
        items += [offer("Ring", str(i), 1, i / 10, [-10, -5]) for i in range(200)]
        items.append(offer("Ring", "repair", 4, -5, [-16, 5]))
        # A baseline surplus of 10 should be counted once. Only the last ring
        # actually replaces the missing resistance while keeping enough strength.
        picks, info = shortlist(items, 9, 2, 1, baseline_deficits=[-10, -5])
        self.assertFalse(info["exhaustive"])
        self.assertEqual(picks, [(0, 201)])

    def test_balance_goals_and_save_currency(self):
        items = [
            offer("Helmet", "head", 1, 1, gains=[1, 1]),
            offer("Ring", "cheap", 0.1, 5, gains=[5, 5]),
            offer("Ring", "maximum", 99, 50, gains=[110, -10]),
            offer("Ring", "balanced", 90, 40, gains=[40, 40]),
        ]
        items += [offer("Ring", str(i), 98, 45, gains=[100, -10]) for i in range(100)]
        picks, _ = shortlist(items, 100, 2, 6)
        for i in [1, 2, 3]:
            self.assertIn((0, i), picks)

    def test_large_pool_is_bounded_and_reproducible(self):
        items = [
            offer(str(i // 100), str(i % 100), 1 + i % 11, i % 29, [i % 5 - 2, i % 9 - 5])
            for i in range(1100)
        ]
        picks, info = shortlist(items, 20, 4, 200)
        self.assertFalse(info["exhaustive"])
        self.assertEqual(set(info["bySize"]), {"2", "3", "4"})
        self.assertEqual(len(set(picks)), 200)
        self.assertTrue(all(affordable(items, p, 20) for p in picks))
        self.assertEqual(shortlist(items, 20, 4, 200), (picks, info))

    def test_dominant_slot_does_not_crowd_out_cheap_complements(self):
        items = [offer("Weapon", str(i), 1, i + 100) for i in range(250)]
        for slot in ("Helmet", "Ring", "Gloves"):
            items += [offer(slot, slot + " premium", 9, 30), offer(slot, slot + " budget", 3, 10)]
        picks, _ = shortlist(items, 10, 4, 30)
        self.assertIn((249, 251, 253, 255), picks)

    def test_invalid_budget_or_bound(self):
        for args in [(float("nan"), 2, 3), (2, 0, 1), (10, 5, 1), (1, 2, -1)]:
            with self.assertRaises(ValueError):
                shortlist([], *args)
        for total in ["NaN", "Infinity", -1]:
            with self.assertRaises(ValueError):
                shortlist([offer("Ring", "1", total)], 1, 1, 1)
