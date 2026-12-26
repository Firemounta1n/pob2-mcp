"""Verify an explicit secondary hit against a separate native PoB calculation."""

import os
import tempfile
import unittest
from pathlib import Path

from mcp.server.fastmcp.exceptions import ToolError
from test_combat_inputs import XML

from pob2_mcp.files import sha
from pob2_mcp.runtime import Runtime
from pob2_mcp.server import create

CURSE = XML.replace(b'nameSpec="Spark" level="9"', b'nameSpec="Despair" level="14"').replace(
    b'nameSpec="Momentum"', b'nameSpec="Imminent Doom"'
)


@unittest.skipUnless(os.environ.get("POB2_TEST_HOME"), "Set POB2_TEST_HOME for real PoB reports")
class NativeSecondary(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "Example.xml"
        self.path.write_bytes(CURSE)
        self.runtime = Runtime(os.environ["POB2_TEST_HOME"], self.path.parent)
        self.server = create(self.runtime)
        build = {"source": "saved", "name": "Example", "sha256": sha(CURSE), "config": 2, "group": 1}
        self.curse = {**build, "skill": "Despair"}
        self.blast = {**build, "skill": "Doom Blast"}

    async def test_native_trigger_counts_one_attempt_in_the_same_group(self):
        # Model a single hypothetical removal. A curse cast alone cannot prove removal.
        _, report = await self.server.call_tool(
            "pob_simulate_rotation",
            {
                "seconds": 2,
                "actions": {
                    "cast": {"mode": "utility", "build": self.curse},
                    "blast": {"mode": "hit", "secondary": True, "build": self.blast, "free": True},
                },
                "triggers": {
                    "doom": {"event": "finish", "source": "cast", "effect": "blast", "delay": 0.25}
                },
                "rotations": [{"name": "one removal", "opening": ["cast"]}],
            },
        )
        reference = self.runtime.evaluate(
            "Example",
            expected=sha(CURSE),
            analysis={"modeName": "encounter", "group": 1, "config": 2, "skill": "Doom Blast"},
        )
        stats = reference["stats"]
        self.assertEqual(reference["selection"]["skill"], "Doom Blast")
        self.assertGreater(stats["AverageDamage"], 0)
        self.assertNotEqual(stats["AverageDamage"], stats["TotalDPS"])
        row = report["rows"][0]
        self.assertEqual(row["completed"], {"cast": 1})
        self.assertEqual(row["triggered"]["blast"], 1)
        self.assertEqual(row["procs"]["doom"]["fired"], 1)
        self.assertAlmostEqual(row["byAction"]["blast"], stats["AverageDamage"])
        self.assertAlmostEqual(row["damage"], stats["AverageDamage"])
        self.assertEqual(self.path.read_bytes(), CURSE)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    async def test_native_trigger_cannot_be_cast_manually(self):
        with self.assertRaises(ToolError):
            await self.server.call_tool(
                "pob_simulate_rotation",
                {
                    "seconds": 2,
                    "actions": {"blast": {"mode": "hit", "build": self.blast, "use_time": 0.25}},
                    "rotations": [{"name": "invalid cast", "opening": ["blast"]}],
                },
            )
