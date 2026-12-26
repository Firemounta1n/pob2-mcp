"""Static lookup fixtures and optional checks against a stock local PoB installation."""

import os
import unittest
from hashlib import sha1
from unittest.mock import Mock, patch

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError

from pob2_mcp import trade_catalog as tc
from pob2_mcp.runtime import Runtime
from pob2_mcp.server import READ


def fixture(rows):
    lines = ["return {", "\t{", '\t\t["entries"] = {']
    for key, text in rows:
        lines += [
            "\t\t\t{",
            f'\t\t\t\t["id"] = "{key}",',
            f'\t\t\t\t["text"] = "{text}",',
            '\t\t\t\t["type"] = "explicit",',
            "\t\t\t},",
        ]
    lines += ["\t\t},", '\t\t["id"] = "explicit",', '\t\t["label"] = "Explicit",', "\t},", "}", ""]
    return "\n".join(lines).encode()


def manifest(files, version="0.28.1"):
    entries = "".join(f'<File name="{k}" sha1="{sha1(v).hexdigest()}"/>' for k, v in files.items())
    return f'<PoBVersion><Version number="{version}"/>{entries}</PoBVersion>'.encode()


class CatalogTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.api = FastMCP("catalog")
        self.runtime = Mock(version="0.28.1")
        tc.register_trade_catalog(self.api, self.runtime, READ)
        self.stats = fixture(
            [
                ("explicit.stat_1", "# to Spirit"),
                ("explicit.stat_2", "# to Spirit"),
                ("explicit.stat_2", "# to Spirit while moving"),
                ("explicit.stat_3|9", "# to Spirit per jewel"),
                ("explicit.stat_4", "Grants Spirit"),
                ("explicit.stat_5", "# to # extra damage"),
            ]
        )
        self.files = {tc.STATS: self.stats, tc.HELPERS: b"unreviewed"}
        self.files["manifest.xml"] = manifest(self.files)
        reader = patch.object(tc, "_read", side_effect=lambda home, name: self.files[name])
        reader.start()
        self.addCleanup(reader.stop)

    async def call(self, **args):
        _, response = await self.api.call_tool("pob_trade_catalog", args)
        return response

    async def test_offline_metadata_and_line_endings(self):
        tools = await self.api.list_tools()
        self.assertTrue(tools[0].annotations.readOnlyHint)
        self.assertFalse(tools[0].annotations.openWorldHint)
        self.files[tc.STATS] = self.stats.replace(b"\n", b"\r\n")
        data = await self.call()
        self.assertEqual(data["entries"], 6)
        self.assertEqual(data["prefixes"], ["explicit"])
        self.assertEqual(data["categories"], {})
        self.assertTrue(data["warnings"])
        self.runtime.worker.assert_not_called()
        self.runtime.live.assert_not_called()

    async def test_duplicates_are_reported_before_pagination(self):
        data = await self.call(query="SPIRIT   To", prefix="explicit", limit=1)
        self.assertEqual(data["total"], 4)
        self.assertTrue(data["truncated"])
        row = data["rows"][0]
        self.assertEqual(row["id"], "explicit.stat_1")
        self.assertTrue(row["numericFilter"])
        self.assertIn("Multiple IDs", row["warnings"][0])
        page = await self.call(query="explicit.stat_2", offset=1)
        self.assertEqual(page["total"], 2)
        self.assertFalse(page["truncated"])
        self.assertIn("multiple labels", page["rows"][0]["warnings"][0])

    async def test_options_and_unsupported_ranges(self):
        self.assertEqual((await self.call(query="explicit.stat_3"))["total"], 0)
        for key in ["explicit.stat_3|9", "explicit.stat_4", "explicit.stat_5"]:
            row = (await self.call(query=key))["rows"][0]
            self.assertEqual(row["id"], key)
            self.assertFalse(row["numericFilter"])
            self.assertTrue(row["warnings"])

    async def test_qualified_hints_rank_but_do_not_remove_unknowns(self):
        helpers = (
            b"function M.getTradeCategory(slotName, item)\n"
            b'\tif itemType == "Spear" then return "weapon.spear", "Spear"\n'
            b'\telseif itemType == "Bow" then return "weapon.bow", "Bow"\n'
            b"\tend\nend\n"
        )
        mods = (
            b'return {\n\t["Explicit"] = {\n\t\t["2"] = {\n'
            b'\t\t\t["Spear"] = {\n\t\t\t},\n'
            b'\t\t\t["tradeMod"] = {\n\t\t\t\t["id"] = "explicit.stat_2",\n'
            b"\t\t\t},\n\t\t},\n\t},\n}\n"
        )
        self.files.update({tc.HELPERS: helpers, tc.MODS: mods})
        self.files["manifest.xml"] = manifest(self.files)
        with patch.object(tc, "HELPERS_SHA256", tc.sha(helpers)):
            args = {"query": "# to spirit", "category": "weapon.spear"}
            data = await self.call(**args)
            self.assertEqual(data["rows"][0]["id"], "explicit.stat_2")
            self.assertTrue(data["rows"][0]["categoryMatch"])
            self.assertIsNone(data["rows"][1]["categoryMatch"])
            self.files[tc.MODS] = mods.replace(b"Spear", b"Bow")
            degraded = await self.call(**args)
            self.assertTrue(degraded["warnings"])
            self.assertTrue(all(not row["categories"] for row in degraded["rows"]))

    async def test_input_and_integrity_checks(self):
        for invalid in [
            {"query": "   "},
            {"prefix": "missing"},
            {"category": "weapon.bow"},
            {"limit": 51},
            {"offset": -1},
        ]:
            with self.assertRaises(ToolError):
                await self.call(**invalid)
        self.files[tc.STATS] = self.stats + b"return {}\n"
        with self.assertRaisesRegex(ToolError, "manifest mismatch"):
            await self.call()
        self.files["manifest.xml"] = manifest({tc.STATS: self.files[tc.STATS]})
        with self.assertRaisesRegex(ToolError, "Unrecognised"):
            await self.call()
        self.files["manifest.xml"] = manifest({}, "0.27.0")
        with self.assertRaisesRegex(ToolError, "changed PoB version"):
            await self.call()

    def test_bad_metadata_never_supplies_hints(self):
        with self.assertRaises(ValueError):
            tc._hints(b"return {\n}\n", {"weapon.spear": ["Spear"]})
        with self.assertRaises(ValueError):
            tc._entries(self.stats.replace(b"explicit.stat_3|9", b"explicit.stat_3|x"))


@unittest.skipUnless(os.environ.get("POB2_TEST_HOME"), "Set POB2_TEST_HOME for stock trade data")
class NativeTradeCatalog(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.runtime = Runtime(os.environ["POB2_TEST_HOME"])
        self.api = FastMCP("stock catalog")
        tc.register_trade_catalog(self.api, self.runtime, READ)

    async def call(self, **args):
        _, response = await self.api.call_tool("pob_trade_catalog", args)
        return response

    async def test_native_data_without_live(self):
        data = await self.call(query="maximum life", prefix="explicit")
        self.assertGreater(data["entries"], 1000)
        self.assertIn("explicit.stat_3299347043", [row["id"] for row in data["rows"]])
        if self.runtime.version == "0.28.1":
            self.assertEqual(data["warnings"], [])
            self.assertIn("Spear", data["categories"]["weapon.spear"])
            for category in ["accessory.ring", "armour.helmet"]:
                life = await self.call(query="maximum life", prefix="explicit", category=category)
                self.assertEqual(life["rows"][0]["id"], "explicit.stat_3299347043")
                self.assertTrue(life["rows"][0]["categoryMatch"])
            rune = (await self.call(query="rune.stat_3299347043"))["rows"][0]
            self.assertEqual((rune["prefix"], rune["type"]), ("rune", "augment"))
            option = (await self.call(query="explicit.stat_448592698|8"))["rows"][0]
            self.assertFalse(option["numericFilter"])

    async def test_never_mix_category_hints_for_ambiguous_names(self):
        if self.runtime.version != "0.28.1":
            self.skipTest("Category mapping checked against PoB 0.28.1")
        query = {"query": "increased critical hit chance", "prefix": "explicit"}
        for category, expected in [
            ("weapon.spear", "explicit.stat_2375316951"),
            ("accessory.amulet", "explicit.stat_587431675"),
        ]:
            data = await self.call(category=category, **query)
            row = data["rows"][0]
            self.assertEqual(row["id"], expected)
            self.assertTrue(row["categoryMatch"])
            self.assertIn(category, row["categories"])
            self.assertTrue(row["warnings"])
            other = next(r for r in data["rows"] if r["id"] != expected and r["text"] == row["text"])
            self.assertIsNone(other["categoryMatch"])
