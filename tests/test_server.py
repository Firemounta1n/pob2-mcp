"""Public tests use only synthetic XML. No installation or character is required."""

import tempfile
import unittest
from pathlib import Path

from pydantic import ValidationError

from pob2_mcp.files import build_path, builds, publish, sha, verify
from pob2_mcp.models import Config, Equip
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
