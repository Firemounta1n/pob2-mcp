"""Offline queries only. No PoB runtime or market connection."""

import unittest

from pydantic import ValidationError

from pob2_mcp.item_filters import ItemFilters

USES = "pseudo.pseudo_number_of_uses_remaining"
HIVEBLOOD = "explicit.stat_2778285247"


class ItemFilterTests(unittest.TestCase):
    def test_tablet_with_minimum_uses(self):
        item = ItemFilters(base="Breach Tablet", uses_remaining=10, stats={HIVEBLOOD: {"min": 50}})
        self.assertEqual(
            item.query("chaos", 12),
            {
                "status": {"option": "securable"},
                "type": "Breach Tablet",
                "filters": {"trade_filters": {"filters": {"price": {"option": "chaos", "max": 12}}}},
                "stats": [
                    {
                        "type": "and",
                        "filters": [
                            {"id": HIVEBLOOD, "value": {"min": 50}},
                            {"id": USES, "value": {"min": 10}},
                        ],
                    }
                ],
            },
        )
        self.assertEqual(list(item.stats), [HIVEBLOOD])

    def test_unique_with_item_level_and_corruption(self):
        item = ItemFilters(
            base="Heavy Belt",
            name="Headhunter",
            category="accessory.belt",
            rarity="unique",
            item_level={"min": 75, "max": 82},
            corrupted=False,
        )
        query = item.query("divine", 75.5)
        self.assertEqual(query["name"], "Headhunter")
        self.assertEqual(query["type"], "Heavy Belt")
        self.assertEqual(query["stats"], [{"type": "and", "filters": []}])
        filters = query["filters"]
        self.assertEqual(
            filters["type_filters"]["filters"],
            {
                "category": {"option": "accessory.belt"},
                "rarity": {"option": "unique"},
                "ilvl": {"min": 75, "max": 82},
            },
        )
        self.assertEqual(filters["misc_filters"]["filters"]["corrupted"], {"option": "false"})
        price = filters["trade_filters"]["filters"]["price"]
        self.assertEqual(price, {"option": "divine", "max": 75.5})

    def test_base_only_and_stat_only(self):
        query = ItemFilters(base="  Iron Ring ").query("exalted", 2)
        self.assertEqual(query["type"], "Iron Ring")
        self.assertEqual(set(query["filters"]), {"trade_filters"})
        self.assertEqual(query["stats"][0]["filters"], [])
        query = ItemFilters(stats={HIVEBLOOD: {"max": 55}}, corrupted=True).query("chaos", 10)
        self.assertNotIn("type", query)
        self.assertEqual(query["stats"][0]["filters"], [{"id": HIVEBLOOD, "value": {"max": 55}}])
        self.assertEqual(query["filters"]["misc_filters"]["filters"]["corrupted"], {"option": "true"})

    def test_invalid_selectors_and_raw_fields(self):
        for data in ({}, {"stats": {}}, {"rarity": "rare"}, {"corrupted": False}, {"base": "  "}):
            with self.subTest(data=data), self.assertRaises(ValidationError):
                ItemFilters(**data)
        for override in (
            {"base": "Iron\nRing"},
            {"name": "A" * 129},
            {"category": "weapon/anything"},
            {"rarity": "unknown"},
            {"corrupted": "false"},
            {"item_level": {"min": 0}},
            {"item_level": {"max": 101}},
            {"item_level": {"min": 1.5}},
            {"item_level": {"min": 3, "max": 2}},
            {"uses_remaining": True},
            {"uses_remaining": 0},
            {"uses_remaining": 11},
            {"stats": {"unknown": {"min": 1}}},
            {"stats": {HIVEBLOOD: {"min": float("inf")}}},
            {"stats": {HIVEBLOOD: {"min": "1"}}},
            {"stats": {HIVEBLOOD: {"option": "any"}}},
            {"stats": {USES: {"max": 5}}, "uses_remaining": 10},
            {"stats": {f"explicit.stat_{i}": {"min": 1} for i in range(30)}, "uses_remaining": 1},
            {"query": {"status": {"option": "any"}}},
            {"filters": {}},
            {"budget": 100},
        ):
            with self.subTest(override=override), self.assertRaises(ValidationError):
                ItemFilters(**{"base": "Breach Tablet", **override})

    def test_query_requires_a_supported_currency_and_finite_positive_maximum(self):
        item = ItemFilters(category="accessory.ring")
        with self.assertRaises(ValidationError):
            item.query("any", 1)
        for budget in (True, "1", None, 0, -1, 1e10, float("nan"), float("inf")):
            with self.subTest(budget=budget), self.assertRaises(ValidationError):
                item.query("divine", budget)
