"""First connection, including an optional stdio check of a separately installed wheel."""

import io
import json
import os
import tempfile
import tomllib
import unittest
from contextlib import redirect_stdout
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters, stdio_client
from pydantic import AnyUrl

from pob2_mcp.__main__ import main
from pob2_mcp.runtime import VERSION, Runtime
from pob2_mcp.server import create


def stub_home(root):
    """Enough for stdio discovery and read-only metadata, with no executable PoB code."""
    home = root / "Test PoB"
    (home / "Modules").mkdir(parents=True)
    for name in ("Modules/Main.lua", "lua51.dll", "Launch.lua"):
        (home / name).touch()
    (home / "manifest.xml").write_text(f'<PoBVersion><Version number="{VERSION}"/></PoBVersion>')
    return home


class FirstConnectionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        home = stub_home(self.root)
        self.runtime = Runtime(home, self.root / "Custom Builds")
        self.runtime.builds.mkdir()

    def test_setup_and_doctor_with_redirected_builds(self):
        options = ["--home", str(self.runtime.home), "--builds", str(self.runtime.builds)]

        def cli(command):
            output = io.StringIO()
            with patch("sys.argv", ["pob2-mcp", command] + options), redirect_stdout(output):
                main()
            return json.loads(output.getvalue())

        with patch.dict(os.environ, {"LOCALAPPDATA": str(self.root)}):
            entry = cli("setup")["mcpServers"]["pob2"]
            report = cli("doctor")
        self.assertEqual(entry["args"], ["serve"] + options)
        self.assertEqual(report["builds"], str(self.runtime.builds))
        self.assertTrue(report["buildsAvailable"])
        self.assertFalse((self.runtime.home / "PobMcp").exists())

    async def test_live_snapshot_without_trade_does_not_enable_reports(self):
        server = create(self.runtime, live=True)
        with patch.object(self.runtime, "live", return_value={"hero": {"token": "test"}}):
            _, status = await server.call_tool("pob_status", {})
        onboarding = status["onboarding"]
        self.assertTrue(onboarding["capabilities"]["liveSnapshot"])
        self.assertFalse(onboarding["capabilities"]["liveReports"])
        self.assertFalse(onboarding["capabilities"]["trade"])
        self.assertNotIn("live", status["reports"]["sources"])
        self.assertNotIn("pob_trade_search", onboarding["availableTools"])
        self.assertTrue(any("--trade" in step for step in onboarding["nextSteps"]))

    async def test_item_trade_without_open_character(self):
        server = create(self.runtime, live=True, trade=True)
        with patch.object(
            self.runtime, "live", side_effect=[ValueError("no_build"), {"trade": "ready"}]
        ):
            _, status = await server.call_tool("pob_status", {})
        caps = status["onboarding"]["capabilities"]
        self.assertTrue(caps["tradeItems"])
        self.assertFalse(caps["trade"])
        self.assertFalse(caps["liveSnapshot"])

    async def test_trade_receipt_guidance_does_not_submit_or_collect(self):
        server = create(self.runtime, live=True, trade=True)
        for state in ("busy", "review_previous_run", "login_required"):
            hero = {"token": "test", "trade": state, "tradeRun": "a" * 24, "lastLeague": "test"}
            with patch.object(self.runtime, "live", return_value={"hero": hero}) as live:
                _, status = await server.call_tool("pob_status", {})
                live.assert_called_once_with()
            onboarding = status["onboarding"]
            self.assertFalse(onboarding["capabilities"]["trade"])
            self.assertIn("trade_not_ready", onboarding["issues"])
            advice = " ".join(onboarding["nextSteps"])
            self.assertEqual("pob_trade_review" in advice, state != "login_required")
            self.assertEqual("check_id" in advice, state != "login_required")

    async def test_unavailable_bridge_even_with_both_flags(self):
        server = create(self.runtime, live=True, trade=True)
        with patch.object(self.runtime, "live", side_effect=RuntimeError("offline")) as live:
            _, status = await server.call_tool("pob_status", {})
        live.assert_called_once_with()
        onboarding = status["onboarding"]
        self.assertIn("live_unavailable", onboarding["issues"])
        self.assertIn("pob_trade_search", onboarding["availableTools"])
        for capability in ("liveSnapshot", "liveReports", "trade"):
            self.assertIs(onboarding["capabilities"][capability], False)


@unittest.skipUnless(
    os.environ.get("POB2_WHEEL_PYTHON"),
    "Set POB2_WHEEL_PYTHON to test the installed wheel",
)
class InstalledWheelTests(unittest.IsolatedAsyncioTestCase):
    async def test_read_only_stdio(self):
        python = Path(os.environ["POB2_WHEEL_PYTHON"])
        self.assertTrue(python.is_absolute() and python.is_file(), str(python))
        # Reject an editable install that could read the repository's fallback guide.
        package = python.parent.parent / "Lib" / "site-packages" / "pob2_mcp"
        self.assertTrue((package / "gear_guide" / "SKILL.md").is_file(), str(package))
        with tempfile.TemporaryDirectory(prefix="Wheel test ") as folder:
            stock = os.environ.get("POB2_TEST_HOME")
            home = Path(stock).resolve(strict=True) if stock else stub_home(Path(folder))
            builds = Path(folder) / "Redirected Builds"
            builds.mkdir()
            fixture = builds / "Example.xml"
            xml = b'<PathOfBuilding2><Build level="40"/></PathOfBuilding2>'
            fixture.write_bytes(xml)
            options = ["serve", "--home", str(home), "--builds", str(builds)]
            server = StdioServerParameters(
                command=str(python),
                args=["-I", "-B", "-m", "pob2_mcp"] + options,
                cwd=folder,
            )
            async with (
                stdio_client(server) as (read, write),
                ClientSession(read, write, read_timeout_seconds=timedelta(seconds=30)) as session,
            ):
                await session.initialize()
                await self.check_connection(session)
                result = await self.call(session, "pob_builds")
                self.assertEqual([row["name"] for row in result["builds"]], ["Example"])
            self.assertEqual(fixture.read_bytes(), xml)
            self.assertEqual(list(builds.iterdir()), [fixture])

    async def call(self, session, name, arguments=None):
        result = await session.call_tool(name, arguments)
        self.assertFalse(result.isError, result.content)
        self.assertIsInstance(result.structuredContent, dict)
        return result.structuredContent

    async def check_connection(self, session):
        repo = Path(__file__).resolve().parents[1]
        project = tomllib.loads((repo / "pyproject.toml").read_text(encoding="utf-8"))["project"]
        status = await self.call(session, "pob_status")
        self.assertEqual(status["serverVersion"], project["version"])
        self.assertEqual(status["access"], "read-only")
        for flag in ("writable", "tradeEnabled", "liveEnabled"):
            self.assertIs(status[flag], False)
        onboarding = status["onboarding"]
        self.assertEqual(onboarding["issues"], [])
        self.assertTrue(onboarding["nextSteps"])
        self.assertIs(onboarding["capabilities"]["saved"], True)
        for key in ("character", "liveSnapshot", "liveReports", "trade", "profiles", "planner"):
            self.assertIs(onboarding["capabilities"][key], False)
        catalog = (await session.list_tools()).tools
        self.assertCountEqual(onboarding["availableTools"], [tool.name for tool in catalog])
        self.assertIn("pob_guide", onboarding["availableTools"])
        self.assertTrue(all(tool.annotations.readOnlyHint for tool in catalog))

        guide = onboarding["guide"]
        self.assertEqual(guide["uri"], "pob2://guides/gear")
        route = await self.call(session, "pob_guide", guide["optimization"])
        self.assertIn("jewels", route["steps"])
        self.assertIn("second_pass", route["steps"])
        for tool in catalog:
            card = await self.call(session, "pob_guide", {"tool": tool.name})
            self.assertTrue(card["registered"])
            self.assertEqual(card["example"]["tool"], tool.name)
            self.assertEqual(card["purpose"], tool.description)
        disabled = await self.call(session, "pob_guide", {"tool": "pob_trade_search"})
        self.assertFalse(disabled["registered"])
        resources = (await session.list_resources()).resources
        self.assertIn(guide["uri"], [str(item.uri) for item in resources])
        skill = repo / "skills" / "pob2-gear"
        files = {"start": skill / "SKILL.md"}
        files.update({path.stem: path for path in (skill / "references").glob("*.md")})
        self.assertCountEqual(guide["topics"], files)
        for topic, path in files.items():
            arguments = {} if topic == "start" else {"topic": topic}
            page = await self.call(session, "pob_guide", arguments)
            self.assertEqual(page["topic"], topic)
            self.assertCountEqual(page["topics"], files)
            text = path.read_text(encoding="utf-8")
            self.assertEqual(page["text"], text)
            self.assertEqual(page["sha256"], sha256(text.encode("utf-8")).hexdigest())
            uri = guide["uri"] if topic == "start" else f"{guide['uri']}/{topic}"
            resource = await session.read_resource(AnyUrl(uri))
            self.assertEqual(len(resource.contents), 1)
            self.assertEqual(resource.contents[0].text, text)
            if topic == "start":
                self.assertEqual(guide["sha256"], page["sha256"])
