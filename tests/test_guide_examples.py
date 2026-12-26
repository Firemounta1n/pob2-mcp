"""Keep shipped example calls in sync with the real MCP schema. Never execute them."""

import json
import re
import tempfile
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator

from pob2_mcp.runtime import Runtime
from pob2_mcp.server import create


class GuideExamples(unittest.IsolatedAsyncioTestCase):
    async def test_examples_are_valid_mcp_arguments(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "manifest.xml").write_text(
                '<PoBVersion><Version number="0.28.1"/></PoBVersion>'
            )
            server = create(
                Runtime(Path(tmp), Path(tmp)),
                live=True,
                trade=True,
                profiles=True,
                character=True,
            )
            schemas = {tool.name: tool.inputSchema for tool in await server.list_tools()}
        directory = Path(__file__).resolve().parents[1] / "skills/pob2-gear/references"
        chapters, calls = set(), set()
        for chapter in directory.glob("*.md"):
            content = chapter.read_text(encoding="utf-8")
            for block in re.findall(r"```json\n(.*?)\n```", content, flags=re.DOTALL):
                chapters.add(chapter.stem)
                for entry in json.loads(block):
                    tool = entry["tool"]
                    calls.add(tool)
                    with self.subTest(chapter=chapter.name, tool=tool):
                        self.assertIn(tool, schemas)
                        errors = list(
                            Draft202012Validator(schemas[tool]).iter_errors(entry["arguments"])
                        )
                        self.assertEqual([e.message for e in errors], [])
        self.assertTrue(
            {"onboarding", "combat-profiles", "damage-mechanics", "trade", "budget", "rotation"}
            <= chapters
        )
        self.assertTrue(
            {"pob_context", "pob_optimize_budget", "pob_trade_search", "pob_full_dps"} <= calls
        )
