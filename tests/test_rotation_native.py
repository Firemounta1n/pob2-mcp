"""Replay the same detached Spark action with full and empty starting mana."""

import os
import tempfile
import unittest
from pathlib import Path

from test_combat_inputs import XML

from pob2_mcp.files import sha
from pob2_mcp.runtime import Runtime
from pob2_mcp.server import create


@unittest.skipUnless(os.environ.get("POB2_TEST_HOME"), "Set POB2_TEST_HOME for real PoB reports")
class NativeRotation(unittest.IsolatedAsyncioTestCase):
    async def test_native_hits_and_upfront_payment(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "Example.xml"
            path.write_bytes(XML)
            server = create(Runtime(os.environ["POB2_TEST_HOME"], path.parent))
            build = {"source": "saved", "name": "Example", "sha256": sha(XML), "group": 1, "config": 2}
            support = {"group": 1, "gem": 2, "name": "Controlled Destruction"}
            build["combat"] = {"momentumDamage": True}
            _, report = await server.call_tool(
                "pob_simulate_rotation",
                {
                    "seconds": 3,
                    "actions": {"cast": {"build": build, "mode": "hit"}},
                    "rotations": [
                        {"name": "full", "opening": ["cast", "cast"]},
                        {"name": "empty", "opening": ["cast"], "mana": 0, "on_block": "stop"},
                        {"name": "recover", "opening": ["cast"], "mana": 0, "on_block": "wait"},
                    ],
                    "alternatives": [{"name": "replacement", "supports": [support]}],
                },
            )
            self.assertEqual(report["snapshotSha256"], sha(XML))
            selection = report["actions"]["cast"]["selection"]
            self.assertEqual(selection["skill"], "Spark")
            self.assertEqual(selection["group"], 1)
            self.assertEqual(selection["config"], 2)
            full, empty, recovered = report["rows"]
            self.assertGreater(full["damage"], 0)
            self.assertEqual(empty["damage"], 0)
            self.assertEqual(empty["blocked"][0]["reason"], "mana")

            # Compare the same two casts to native per-hit values before and after the swap.
            _, reference = await server.call_tool(
                "pob_test_changes",
                {
                    "build": build,
                    "metrics": ["AverageDamage", "ManaCost", "ManaRegenRecovery"],
                    "variants": [[{"op": "skill", **support}]],
                },
            )
            before, after = reference["rows"]
            self.assertGreater(before["stats"]["ManaCost"], 0)
            self.assertAlmostEqual(full["damage"], 2 * before["stats"]["AverageDamage"])
            self.assertAlmostEqual(recovered["damage"], before["stats"]["AverageDamage"])
            self.assertAlmostEqual(
                recovered["waitSeconds"],
                before["stats"]["ManaCost"] / before["stats"]["ManaRegenRecovery"],
            )
            swapped, blocked, regen = report["alternatives"][0]["rows"]
            self.assertAlmostEqual(swapped["damage"], 2 * after["stats"]["AverageDamage"])
            # With Momentum active the swap can reduce damage. Use PoB for the sign too.
            expected = 2 * (after["stats"]["AverageDamage"] - before["stats"]["AverageDamage"])
            self.assertNotEqual(expected, 0)
            self.assertAlmostEqual(swapped["deltaDamage"], expected)
            self.assertEqual(blocked["damage"], 0)
            self.assertAlmostEqual(
                regen["waitSeconds"], after["stats"]["ManaCost"] / after["stats"]["ManaRegenRecovery"]
            )
            self.assertEqual(path.read_bytes(), XML)
            self.assertEqual(list(path.parent.iterdir()), [path])
