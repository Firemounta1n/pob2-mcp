"""Public tests use only synthetic XML. No installation or character is required."""

import base64
import gzip
import json
import tempfile
import unittest
from pathlib import Path

from pydantic import ValidationError

from pob2_mcp.files import build_path, builds, publish, sha, verify
from pob2_mcp.market import trade_link
from pob2_mcp.models import Config, Equip
from pob2_mcp.profiles import ProfileSource, evaluate
from pob2_mcp.runtime import Runtime, patch
from pob2_mcp.server import create

XML = b'<PathOfBuilding2><Build level="40" targetVersion="0_1" viewMode="TREE"/></PathOfBuilding2>'


class ServerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = Path(temp.name)
        (home / "manifest.xml").write_text('<PoBVersion><Version number="0.26.0"/></PoBVersion>')
        self.runtime = Runtime(home)
        self.runtime.main.parent.mkdir()
        self.runtime.main.write_bytes(b"-- unrelated changes")
        self.folder = self.runtime.builds
        self.folder.mkdir()
        self.path = self.folder / "Example.xml"
        self.path.write_bytes(XML)

    def test_repriced_item_link(self):
        item = {"currency": "divine", "price": 6}
        stats = [{"id": f"explicit.stat_{i}", "value": {"min": i, "max": i}} for i in range(1, 4)]
        selector = {"base": "Iron Ring", "itemLevel": 70, "filters": stats}
        url = trade_link("Test League", item, selector)
        self.assertEqual(url, trade_link("Test League", dict(item, price=9), selector))
        query = json.loads(gzip.decompress(base64.urlsafe_b64decode(url.rsplit("/", 1)[1])))
        self.assertNotIn("trade_filters", query["filters"])
        self.assertEqual(query["stats"][0]["filters"], stats)
        self.assertEqual(query["filters"]["type_filters"]["filters"]["ilvl"], {"min": 70, "max": 70})
        self.assertEqual(item["price"], 6)
        for league in ("../path", "..", "Bad\nLeague"):
            with self.assertRaises(ValueError):
                trade_link(league, item, selector)

    def test_file_boundaries(self):
        for name in ("..", "../outside", "a\\b", "x.xml", "CON", "D:evil", "test.", "a\n"):
            with self.assertRaises(ValueError):
                build_path(name, self.folder)
        for data in (b"<Settings/>", b"<!DOCTYPE x><PathOfBuilding2><Build/></PathOfBuilding2>"):
            with self.assertRaises(ValueError):
                verify(data)
        self.assertEqual(builds(self.folder)["builds"][0]["level"], "40")

    def test_wrong_digest_and_backup(self):
        changed = XML.replace(b"40", b"50")
        with self.assertRaises(ValueError):
            publish(self.path, changed, "0" * 64)
        self.assertEqual(self.path.read_bytes(), XML)
        result = publish(self.path, changed, sha(XML))
        backup = self.folder / ".pob-mcp-backups" / result["backup"]
        self.assertEqual(backup.read_bytes(), XML)
        self.assertEqual(self.path.read_bytes(), changed)

    def test_no_overwrite(self):
        with self.assertRaises(ValueError):
            publish(self.path, XML.replace(b"40", b"50"))
        self.assertEqual(self.path.read_bytes(), XML)

    def test_unrecognized_module(self):
        with self.assertRaises(ValueError):
            patch(self.runtime.main.read_bytes())
        for remove in (True, False):
            with self.assertRaises(ValueError):
                self.runtime.install(remove)
        self.assertEqual(self.runtime.main.read_bytes(), b"-- unrelated changes")

    def test_operation_validation(self):
        with self.assertRaises(ValidationError):
            Config(op="config", values={"unknown": True})
        with self.assertRaises(ValidationError):
            Equip(op="equip", slot="Helmet", id=0, text="invalid")

    async def test_profile_tools_are_opt_in(self):
        names = {t.name: t for t in await create(self.runtime, profiles=True).list_tools()}
        for action in ("analyze", "suggest", "compare"):
            self.assertTrue(names["pob_config_" + action].annotations.readOnlyHint)
        self.assertNotIn("pob_config_apply", names)
        copies = create(self.runtime, profiles=True, profile_copies=True, live=True)
        names = {t.name: t for t in await copies.list_tools()}
        self.assertFalse(names["pob_config_apply"].annotations.readOnlyHint)
        self.assertNotIn("pob_edit", names)
        self.assertNotIn("pob_save_copy", names)

    def test_profile_source_guards(self):
        for args in (
            {"source": "live", "name": "Example", "token": "a" * 32},
            {"source": "character", "sha256": sha(XML)},
            {"source": "saved", "name": "Example", "group": 0},
            {"source": "live", "token": "a" * 32, "sha256": sha(XML)},
        ):
            with self.assertRaises(ValidationError):
                ProfileSource(**args)
        saved = ProfileSource(source="saved", name="Example")
        with self.assertRaisesRegex(ValueError, "digest"):
            evaluate(self.runtime, saved, "apply", new_name="Copy")
        stale = ProfileSource(source="saved", name="Example", sha256="0" * 64)
        with self.assertRaisesRegex(ValueError, "Source changed"):
            evaluate(self.runtime, stale, "apply", new_name="Copy")
        with self.assertRaisesRegex(ValueError, "unused name"):
            evaluate(self.runtime, stale, "apply", new_name="Example")
        live = ProfileSource(source="live", token="a" * 32)
        with self.assertRaisesRegex(ValueError, "requires"):
            evaluate(self.runtime, live, "compare")
        with self.assertRaisesRegex(ValueError, "digest"):
            evaluate(self.runtime, live, "apply", new_name="Copy", live_export=True)
        self.assertFalse((self.folder / "Copy.xml").exists())

    async def test_capabilities(self):
        for writable, live, count in [
            (False, False, 6),
            (False, True, 6),
            (True, False, 7),
            (True, True, 13),
        ]:
            tools = await create(self.runtime, writable=writable, live=live).list_tools()
            self.assertEqual(len(tools), count)
            self.assertEqual(all(t.annotations.readOnlyHint for t in tools), not writable)
            self.assertEqual("pob_save" in {t.name for t in tools}, writable and live)
            self.assertFalse(any(t.name.startswith("pob_trade_") for t in tools))

    async def test_trade_requires_live_and_opt_in(self):
        offline = await create(self.runtime, trade=True).list_tools()
        self.assertEqual(len(offline), 6)
        tools = await create(self.runtime, live=True, trade=True).list_tools()
        names = {t.name: t.annotations for t in tools}
        self.assertEqual(len(names), 10)
        self.assertTrue(names["pob_trade_filters"].readOnlyHint)
        self.assertNotIn("pob_character_refresh", names)
        self.assertNotIn("pob_edit", names)
        self.assertTrue(names["pob_trade_weights"].readOnlyHint)
        self.assertTrue(names["pob_trade_review"].readOnlyHint)
        self.assertTrue(names["pob_trade_search"].openWorldHint)
        self.assertFalse(names["pob_trade_search"].readOnlyHint)
