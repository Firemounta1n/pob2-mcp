"""Verify the documented tool catalog against CLI registration without starting a transport."""

import json
import re
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import unquote, urlsplit

from jsonschema import Draft202012Validator
from mcp.server.fastmcp import FastMCP
from test_onboarding import stub_home

from pob2_mcp.__main__ import main
from pob2_mcp.guide_tools import CARDS

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"


def pages():
    yield from ROOT.glob("*.md")
    yield from DOCS.rglob("*.md")
    yield from (ROOT / "skills").rglob("*.md")


def headings(file):
    titles = re.findall(r"^#{1,6} (.+)$", file.read_text(encoding="utf-8"), flags=re.MULTILINE)
    return {re.sub(r"[^\w -]", "", title.lower()).replace(" ", "-") for title in titles}


def catalog_server(home, command):
    args = [str(home) if arg == "DIR" else arg for arg in command.split()]
    argv = ["pob2-mcp", *args, "--home", str(home)]
    with patch("sys.argv", argv), patch.object(FastMCP, "run", autospec=True) as run:
        main()
    return run.call_args.args[0]


class DocumentationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = stub_home(Path(tmp.name))
        (self.home / "Builds").mkdir()

    async def test_tool_reference_matches_server_commands(self):
        text = (DOCS / "tools.md").read_text(encoding="utf-8")
        rows = re.findall(r"^\| `(pob_\w+)` \| `(serve[^`]*)` \|", text, flags=re.MULTILINE)
        self.assertCountEqual([tool for tool, _ in rows], list(CARDS))
        for command in sorted({cmd for _, cmd in rows}):
            with self.subTest(command=command):
                server = catalog_server(self.home, command)
                available = {tool.name for tool in await server.list_tools()}
                documented = {tool for tool, cmd in rows if cmd == command}
                if command == "serve":
                    self.assertEqual(documented, available)
                else:
                    self.assertLessEqual(documented, available)

    async def test_documented_calls_match_schemas(self):
        # Validate examples, including trade plans, without invoking any tool.
        server = catalog_server(
            self.home,
            "serve --access all --live --trade --character --profiles --check-updates --planner DIR",
        )
        tools = {tool.name: tool for tool in await server.list_tools()}
        blocks = re.compile(
            r"^(?: *<!-- (example pob_\w+|fragment) -->\n)? *```json\n(.*?)^ *```",
            re.MULTILINE | re.DOTALL,
        )
        for file in DOCS.rglob("*.md"):
            for label, block in blocks.findall(file.read_text(encoding="utf-8")):
                with self.subTest(file=file.name, example=label):
                    args = json.loads(block)
                    if "mcpServers" in args or label == "fragment":
                        continue
                    name = label.removeprefix("example ")
                    self.assertIn(name, tools, "Label the JSON block with its MCP tool name")
                    Draft202012Validator(tools[name].inputSchema).validate(args)
                    server._tool_manager.get_tool(name).fn_metadata.arg_model.model_validate(args)

    def test_links_and_examples(self):
        for file in pages():
            text = file.read_text(encoding="utf-8")
            with self.subTest(file=file.relative_to(ROOT)):
                self.assertFalse(set(re.findall(r"\bpob_[a-z]\w*\b", text)) - CARDS.keys())
                for lang, block in re.findall(
                    r"^ *```(json|toml)\n(.*?)^ *```", text, re.MULTILINE | re.DOTALL
                ):
                    (json.loads if lang == "json" else tomllib.loads)(block)
                for target in re.findall(r"\]\(([^)]+)\)", text):
                    url = urlsplit(target)
                    if url.scheme:
                        continue
                    dest = (file.parent / unquote(url.path)).resolve() if url.path else file
                    self.assertTrue(dest.is_relative_to(ROOT) and dest.exists(), target)
                    if url.fragment:
                        self.assertIn(unquote(url.fragment), headings(dest), target)
