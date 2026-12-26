"""One pinned scenario across native detached reports."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from pydantic import ValidationError
from test_upgrades import XML

from pob2_mcp.analysis import ReportBuild
from pob2_mcp.checks import Rules
from pob2_mcp.context import context_id, describe
from pob2_mcp.files import sha
from pob2_mcp.runtime import Runtime
from pob2_mcp.server import create


class Context(unittest.IsolatedAsyncioTestCase):
    def test_revision_and_inputs_matter(self):
        for extra in [
            {"overrides": {}},
            {"profile": "boss", "overrides": {"a": True}, "combat": {"a": False}},
        ]:
            with self.assertRaises(ValidationError):
                ReportBuild(source="saved", name="Hero", **extra)
        b = ReportBuild(source="live", token="a" * 32, group=1)
        strict = Rules(minimums={"Life": 3000})
        self.assertNotEqual(context_id(b, sha(XML)), context_id(b, sha(XML), strict))
        for k, v in [("token", "b" * 32), ("weapon_set", 2), ("group", 4), ("profile", "boss")]:
            self.assertNotEqual(
                context_id(b, sha(XML)), context_id(b.model_copy(update={k: v}), sha(XML))
            )

    def test_live_redacted(self):
        rt = Mock(version="0.28.1")
        rt.live.return_value = {"xml": XML.decode()}
        rt.worker.return_value = {"stats": {}, "selection": {"group": 1}}
        b = ReportBuild(source="live", token="9" * 32, group=1)
        result = describe(rt, b, False, True)
        self.assertNotIn(b.token, str(result))
        self.assertTrue(result["needsLiveToken"])
        self.assertTrue(result["missing"])
        self.assertEqual(context_id(b, sha(XML)), result["contextId"])

    @unittest.skipUnless(os.environ.get("POB2_TEST_HOME"), "Native PoB")
    async def test_native_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "Hero.xml").write_bytes(XML)
            rt = Runtime(os.environ["POB2_TEST_HOME"], Path(d))
            server = create(rt, profiles=True)
            saved = {"source": "saved", "name": "Hero", "group": 1}
            _, scenarios = await server.call_tool("pob_config_compare", {"build": saved})
            results = []
            for name in ("boss", "mapping"):
                _, r = await server.call_tool("pob_context", {"build": dict(saved, profile=name)})
                self.assertEqual(r["build"]["sha256"], sha(XML))
                self.assertFalse(r["marketSource"])
                plan = scenarios["profiles"][name]
                self.assertEqual(r["target"]["enemyIsBoss"], plan["enemyIsBoss"])
                self.assertAlmostEqual(r["metrics"]["TotalDPS"], plan["stats"]["TotalDPS"])
                _, copy = await server.call_tool("pob_context", {"build": r["build"]})
                self.assertEqual(copy["contextId"], r["contextId"])
                results.append(r["contextId"])
            self.assertNotEqual(*results)
            self.assertEqual(Path(d, "Hero.xml").read_bytes(), XML)
