"""Policy, boundary and update tests. No network or local account."""

import json
import tempfile
import unittest
from hashlib import sha1
from pathlib import Path
from unittest.mock import patch

from pydantic import ValidationError

from pob2_mcp.character import check_equipment, compare_equipment, read_cache
from pob2_mcp.checks import ELEMENTS, Rules, violations
from pob2_mcp.filters import SlotFilter
from pob2_mcp.rewards import quest_rewards
from pob2_mcp.runtime import Runtime
from pob2_mcp.server import create
from pob2_mcp.updates import inspect_local, version_tuple


class ConstraintTests(unittest.TestCase):
    def setUp(self):
        self.stats = {
            "Str": 5,
            "Int": 6,
            "Dex": 7,
            "ReqStr": 4,
            "ReqInt": 6,
            "ReqDex": 7,
            "Life": 1,
            "Mana": 0,
            "Spirit": 0,
            **{f"Missing{r}Resist": 0 for r in ELEMENTS},
        }

    def test_one_life_alone_does_not_confer_immunity(self):
        stats = dict(self.stats, MissingChaosResist=75)
        self.assertEqual(violations(stats), [])
        self.assertEqual(violations(stats, Rules()), ["MissingChaosResist"])
        immune = dict(stats, ChaosInoculation=True)
        self.assertEqual(violations(immune, Rules()), [])
        self.assertIn("lost_ChaosInoculation", violations(self.stats, Rules(), immune))
        self.assertEqual(violations(stats, Rules(resists={"Chaos": "ignore"})), [])
        self.assertEqual(violations(stats, Rules()), ["MissingChaosResist"])

    def test_per_build_caps_and_overrides(self):
        stats = dict(self.stats, FireResistTotal=76, MissingFireResist=3, ManaUnreserved=0)
        self.assertEqual(violations(stats, Rules()), ["MissingFireResist"])
        self.assertEqual(violations(stats, Rules(resists={"Fire": 76})), [])
        self.assertIn("Dex", violations(dict(self.stats, Dex=6), Rules()))
        with self.assertRaises(ValidationError):
            Rules(resists={"Chaso": "ignore"})

    def test_existing_chaos_shortfall(self):
        base = dict(self.stats, ChaosResistTotal=30, MissingChaosResist=45)
        self.assertEqual(violations(base, Rules()), ["MissingChaosResist"])
        for value in (30, 45, 80):
            trial = dict(base, ChaosResistTotal=value, MissingChaosResist=max(0, 75 - value))
            self.assertFalse(violations(trial, Rules(), base))
        worse = dict(base, ChaosResistTotal=29, MissingChaosResist=46)
        self.assertEqual(violations(worse, Rules(), base), ["ChaosResistTotal"])
        self.assertIn("MissingChaosResist", violations(base, Rules(resists={"Chaos": "cap"}), base))
        self.assertIn("MissingChaosResist", violations(base, Rules(), self.stats))
        self.assertIn("MissingColdResist", violations(dict(base, MissingColdResist=1), Rules(), base))
        immune = dict(base, ChaosInoculation=True)
        self.assertIn("lost_ChaosInoculation", violations(base, Rules(), immune))

    def test_existing_attribute_and_resource_shortfall(self):
        base = dict(
            self.stats, Str=52, ReqStr=55, Dex=144, ReqDex=147, Spirit=100, SpiritUnreserved=-10
        )
        # Baseline report flags existing shortfalls when baseline is omitted.
        self.assertEqual(violations(base), ["Str", "Dex", "SpiritUnreserved"])
        self.assertEqual(violations(base, Rules()), ["Str", "Dex", "SpiritUnreserved"])
        # Comparisons preserve unchanged or improved shortfalls.
        self.assertEqual(violations(dict(base), None, base), [])
        self.assertEqual(violations(dict(base), Rules(), base), [])
        improved = dict(base, Str=54, Dex=160, SpiritUnreserved=-5)
        self.assertEqual(violations(improved, Rules(), base), [])
        # Worsening an existing shortfall or breaking a met requirement is flagged.
        worse = dict(base, Str=51, ReqDex=150, Int=5, SpiritUnreserved=-15)
        self.assertEqual(violations(worse, Rules(), base), ["Str", "Dex", "Int", "SpiritUnreserved"])
        # Explicit required pool mode still enforces non-negative unreserved pool.
        self.assertEqual(violations(base, Rules(spirit="required"), base), ["SpiritUnreserved"])

    def test_campaign_hashes_and_null_variants(self):
        p = {
            "quest_stats": ["5 [BrokenFace|Broken Boss Faces]"],
            "hashes": [46213, 14354, 55625, 48343, 22820, 7855],
            "skill_overrides": {"22820": None, "7855": {"id": "QuestFlagRewardPassiveTattoo3_2Used_"}},
        }
        result = quest_rewards(p)
        self.assertEqual(result["unresolved"], ["Medallion"])
        self.assertEqual(
            result["mapped"],
            {
                "King In The Mists": True,
                "Ignagduk": True,
                "Lythara": True,
                "Molten Shrine": True,
                "Ngamahu's Test": 2,
            },
        )
        self.assertFalse(quest_rewards(dict(p, quest_stats=["+100 to Spirit"]))["mapped"])
        self.assertFalse(quest_rewards(dict(p, hashes=[]))["mapped"])

    def test_resources(self):
        stats = dict(self.stats, SpiritUnreserved=-1)
        self.assertEqual(violations(self.stats, Rules()), [])
        self.assertEqual(violations(stats, Rules()), ["SpiritUnreserved"])
        self.assertEqual(violations(stats, Rules(spirit="ignore", life="one")), [])
        self.assertIn("Mana", violations(self.stats, Rules(mana="required")))
        self.assertIn("expected_one_life", violations(dict(self.stats, Life=20), Rules(life="one")))
        self.assertEqual(
            violations(self.stats, Rules(minimums={"EnergyShield": 500})), ["EnergyShield"]
        )

    def test_missing_offhand(self):
        with self.assertRaisesRegex(ValueError, "Weapon 2"):
            check_equipment({"equipment": [{"inventoryId": "Offhand", "name": "Second"}]}, {})

    def test_compare_equipment(self):
        saved = {
            "sha256": "a" * 64,
            "hero": {"level": 35},
            "equipment": {"Belt": {"text": "Test\r\nBelt"}, "Helmet": {"text": "Old"}},
        }
        current = {"equipment": {"Belt": {"text": "Test\nBelt"}, "Gloves": {"text": "New"}}}
        result = compare_equipment(current, saved)
        self.assertEqual(result["differentItemText"], ["Gloves", "Helmet"])

    def test_typed_filters(self):
        valid = {"category": "weapon.twosword", "stats": {"explicit.stat_1": {"min": 2, "max": 8}}}
        query = SlotFilter(**valid, pdps={"min": 200}).query("divine", 3)
        self.assertEqual(
            query["filters"]["trade_filters"]["filters"]["price"], {"max": 3, "option": "divine"}
        )
        self.assertEqual(query["status"]["option"], "securable")
        for override in (
            {"stats": {}},
            {"pdps": {"min": 9, "max": 2}},
            {"pdps": {}},
            {"url": "bad"},
            {"stats": {"invalid": {"min": 1}}},
            {"budget": 4},
        ):
            with self.assertRaises(ValidationError):
                SlotFilter(**dict(valid, **override))


class IntegrationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        (self.home / "manifest.xml").write_text('<PoBVersion><Version number="0.26.0"/></PoBVersion>')

    def test_installed_and_portable_paths(self):
        home = self.home
        self.assertEqual(Runtime(home).builds, home / "Builds")
        (home / "installed.cfg").touch()
        with patch.object(Path, "home", return_value=home):
            self.assertEqual(
                Runtime(home).builds, home / "Documents" / "Path of Building (PoE2)" / "Builds"
            )
            self.assertEqual(Runtime(home, home / "Custom").builds, home / "Custom")

    def test_cache_rejects_partial_or_stale_documents(self):
        cache = self.home / "poe_api_response.json"
        cache.write_bytes(json.dumps({"characters": []}).encode())
        with self.assertRaisesRegex(ValueError, "complete"):
            read_cache(Runtime(self.home))
        with self.assertRaisesRegex(ValueError, "changed"):
            read_cache(Runtime(self.home), "0" * 64)

    def test_same_version_repair(self):
        home = self.home
        (home / "Update").mkdir()
        (home / "Classes").mkdir()
        file = "Classes/TradeQuery.lua"
        original = b"original"
        xml = (
            f'<PoBVersion><Version number="0.26.0"/>'
            f'<File name="{file}" sha1="{sha1(original).hexdigest()}"/></PoBVersion>'
        )
        (home / "manifest.xml").write_text(xml)
        (home / "Update/manifest.xml").write_text(xml)
        (home / file).write_bytes(b"custom")
        staged = home / "Update/Classes{slash}TradeQuery.lua"
        staged.write_bytes(original)
        (home / "Update/opFile.txt").write_text(f'move "{staged}" "{home / file}"', encoding="utf-8")
        self.assertTrue(inspect_local(home)["sameVersionRepair"])
        (home / "Update/manifest.xml").write_text(xml.replace("0.26.0", "0.27.0"))
        self.assertFalse(inspect_local(home)["sameVersionRepair"])
        self.assertEqual((home / file).read_bytes(), b"custom")
        self.assertGreater(version_tuple("0.10.0"), version_tuple("0.9.9"))

    def test_legacy_quest_warning_uses_active_tree(self):
        runtime = Runtime(self.home)
        runtime.builds.mkdir()
        path = runtime.builds / "Example.xml"
        xml = (
            '<PathOfBuilding2><Build/><Tree activeSpec="2"><Spec nodes="46213"/><Spec nodes="1"/>'
            '</Tree><Config><ConfigSet><Input name="questAct 4"/></ConfigSet></Config></PathOfBuilding2>'
        )
        path.write_text(xml)
        with patch.object(runtime, "worker", side_effect=lambda _: {"hero": {}}):
            self.assertNotIn("questWarning", runtime.evaluate("Example"))
            for runtime.version in ("0.27.0", "0.28.1"):
                self.assertIn("questWarning", runtime.evaluate("Example"))
            self.assertEqual(path.read_text(), xml)
            path.write_text(xml.replace('activeSpec="2"', 'activeSpec="1"'))
            self.assertNotIn("questWarning", runtime.evaluate("Example"))

    async def test_gear_guide_is_available_without_live_or_trade(self):
        server = create(Runtime(self.home))
        guide = next(r for r in await server.list_resources() if str(r.uri) == "pob2://guides/gear")
        self.assertEqual(guide.mimeType, "text/markdown")
        parts = list(await server.read_resource(guide.uri))
        self.assertEqual(len(parts), 1)
        expected = Path(__file__).parents[1] / "skills" / "pob2-gear" / "SKILL.md"
        self.assertEqual(parts[0].content, expected.read_text(encoding="utf-8"))

    async def test_capabilities(self):
        runtime = Runtime(self.home)
        for live, trade in ((False, False), (True, False), (True, True)):
            server = create(runtime, character=True, live=live, trade=trade, updates=True)
            catalog = {t.name: t for t in await server.list_tools()}
            for name in ("pob_trade_weights", "pob_trade_filters"):
                self.assertEqual(name in catalog, live and trade)
                if live and trade:
                    pages = catalog[name].inputSchema["properties"]["pages"]
                    self.assertEqual(
                        (pages["minimum"], pages["maximum"], pages["default"]), (1, 10, 10)
                    )
            tools = {t.name: t.annotations for t in await server.list_tools()}
            self.assertTrue(tools["pob_character"].readOnlyHint)
            self.assertTrue(tools["pob_update_status"].openWorldHint)
            self.assertNotIn("pob_save", tools)
            self.assertEqual("pob_character_refresh" in tools, live and trade)
            if live and trade:
                self.assertFalse(tools["pob_character_refresh"].readOnlyHint)
                self.assertTrue(tools["pob_character_refresh"].openWorldHint)
