"""Report input boundaries, worker isolation and selected native examples."""

import base64
import os
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

from mcp.server.fastmcp.exceptions import ToolError
from pydantic import ValidationError

from pob2_mcp.analysis import ReportBuild, Target, decode_code, evaluate_report
from pob2_mcp.files import sha
from pob2_mcp.models import Tree
from pob2_mcp.runtime import Runtime
from pob2_mcp.server import create

XML = b'<PathOfBuilding2><Build level="40" targetVersion="0_1" viewMode="TREE"/></PathOfBuilding2>'


def encode(body):
    return base64.urlsafe_b64encode(zlib.compress(body)).decode().rstrip("=")


class Reports(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        (home / "manifest.xml").write_text('<PoBVersion><Version number="0.28.1"/></PoBVersion>')
        self.runtime = Runtime(home)
        self.runtime.main.parent.mkdir()
        self.runtime.main.write_bytes(b"-- test")
        self.runtime.builds.mkdir()
        self.path = self.runtime.builds / "Base.xml"
        self.path.write_bytes(XML)
        self.saved = {"source": "saved", "name": "Base"}
        self.server = create(self.runtime)

    async def test_report_access_and_defaults(self):
        _, status = await self.server.call_tool("pob_status", {})
        catalog = {tool.name: tool for tool in await self.server.list_tools()}
        self.assertEqual(status["reports"]["sources"], ["saved"])
        for name in status["reports"]["tools"]:
            hints = catalog[name].annotations
            self.assertTrue(hints.readOnlyHint)
            self.assertFalse(hints.openWorldHint)
        with patch.object(self.runtime, "worker", return_value={"rows": []}) as worker:
            await self.server.call_tool("pob_power_report", {"build": self.saved, "metrics": ["Life"]})
            payload = worker.call_args.args[0]
            options = payload["analysis"]
            self.assertEqual(options["modeName"], "power")
            self.assertEqual(options["mode"], "unallocated")
            self.assertEqual(options["scope"], "common")
            self.assertEqual(payload["xml"], XML.decode())
            for build in [
                {"source": "character", "sha256": "a" * 64, "group": 1},
                {"source": "live", "token": "a" * 32},
                {**self.saved, "sha256": "a" * 64},
            ]:
                with self.assertRaises(ToolError):
                    await self.server.call_tool("pob_weapon_sets", {"build": build})
            self.assertEqual(worker.call_count, 1)

    async def test_live_export_only_and_never_implicit(self):
        server = create(self.runtime, live=True, trade=True)
        args = {
            "build": {
                "source": "live",
                "token": "e" * 32,
                "group": 8,
                "stat_set": 2,
                "weapon_set": 2,
                "assume_weapons_from": 1,
                "group_sets": {"8": [2]},
            }
        }
        with (
            patch.object(self.runtime, "live", return_value={"xml": XML.decode()}) as live,
            patch.object(self.runtime, "worker", return_value={"rows": []}) as worker,
        ):
            _, result = await server.call_tool("pob_breakdown", args)
            live.assert_called_once_with({"mode": "trade_export", "token": "e" * 32})
            self.assertNotIn("token", worker.call_args.args[0]["analysis"])
            self.assertEqual(result["assumptions"]["assignedGroups"], {"8": [2]})
            self.assertEqual(result["source"], "live")

    async def test_target_guards_and_no_code_echo(self):
        code = encode(XML)
        self.assertEqual(decode_code(code), XML)
        self.assertNotIn(code, repr(Target(code=code)))
        with self.assertRaises(ValidationError):
            Target(name="Base", code=code)
        with self.assertRaises(ValidationError):
            ReportBuild(**self.saved, assume_weapons_from=1, weapon_set=1)
        with patch.object(self.runtime, "worker", return_value={"total": 0}) as worker:
            for target in [
                {"name": "../Base"},
                {"name": "Base", "sha256": "1" * 64},
                {"code": code[:-2]},
                {"code": encode(b"<!DOCTYPE x><PathOfBuilding2><Build/></PathOfBuilding2>")},
                {"code": encode(b"<PathOfBuilding/>")},
                {"code": "https://example.org"},
            ]:
                with self.assertRaises(ToolError):
                    await self.server.call_tool(
                        "pob_compare_builds", {"build": self.saved, "target": target}
                    )
            worker.assert_not_called()
            _, result = await self.server.call_tool(
                "pob_compare_builds",
                {"build": self.saved, "target": {"code": code, "sha256": sha(XML)}},
            )
            self.assertEqual(worker.call_args.args[0]["analysis"]["xml"], XML.decode())
            self.assertEqual(result["targetSource"], {"source": "code", "sha256": sha(XML)})
            self.assertNotIn("xml", result)
        with patch("pob2_mcp.analysis.MAX_XML", 8), self.assertRaises(ValueError):
            decode_code(code)
        self.assertEqual(self.path.read_bytes(), XML)

    async def test_bundle_deltas_and_errors(self):
        rows = [
            {"stats": {"Life": 1800}, "nodes": {"15": 0}},
            {"stats": {"Life": 1750}, "nodes": {"16": 1}},
            {"error": "bad_node"},
        ]
        variant = [{"op": "tree", "node": 16, "action": "allocate"}]
        with patch.object(self.runtime, "worker", return_value={"rows": rows}):
            _, result = await self.server.call_tool(
                "pob_test_changes",
                {
                    "build": self.saved,
                    "variants": [variant, variant],
                    "metrics": ["Life", "Unknown"],
                },
            )
            row = result["rows"][1]
            self.assertEqual(row["refunded"], [{"id": 15, "set": 0}])
            self.assertEqual(row["allocated"], [{"id": 16, "set": 1}])
            self.assertEqual(row["delta"], {"Life": -50})
            self.assertEqual(row["missing"], ["Unknown"])
            self.assertEqual(result["rows"][2], {"index": 2, "error": "bad_node"})


@unittest.skipUnless(os.environ.get("POB2_TEST_HOME"), "Set POB2_TEST_HOME for real PoB reports")
class NativeReports(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.runtime = Runtime(os.environ["POB2_TEST_HOME"], Path(tmp.name))
        self.base = ReportBuild(source="saved", name="Base", sha256=sha(XML))
        self.path = self.runtime.builds / "Base.xml"
        self.path.write_bytes(XML)

    def report(self, kind, **opts):
        return evaluate_report(self.runtime, self.base, kind, **opts)

    def test_native_warcry_mode_is_a_bounded_selection(self):
        for invalid in ({"warcryMode": False}, {"warcryMode": "auto"}, {"conditionEmpowered": "MAX"}):
            with self.assertRaises(ValueError):
                ReportBuild(name="Base", source="saved", combat=invalid)
        for mode in ("AVERAGE", "MAX"):
            inputs = {"warcryMode": mode, "deliriousPercentage": 20}
            selection = ReportBuild(name="Base", source="saved", combat=inputs)
            z = evaluate_report(self.runtime, selection, "context", metrics=["Life"])
            self.assertEqual(z["selection"]["combat"], inputs)
            self.assertIn("warcryModel", z["assumptions"])

    def test_native_delirium_presets_never_guess_200(self):
        for invalid in (False, 50, 200, "100Percent"):
            with self.assertRaises(ValueError):
                ReportBuild(name="Base", source="saved", combat={"deliriousPercentage": invalid})
        if self.runtime.version != "0.28.1":
            self.skipTest("Verifying the 0.28.1 native preset, not a game constant")
        for level in (0, 100):
            selection = ReportBuild(name="Base", source="saved", combat={"deliriousPercentage": level})
            z = evaluate_report(self.runtime, selection, "context", metrics=["Life"])
            self.assertEqual(z["selection"]["combat"]["deliriousPercentage"], level)
            self.assertIn("deliriumModel", z["assumptions"])

    def test_compare_overview_and_selection(self):
        target = Target(code=encode(XML.replace(b'level="40"', b'level="41"')))
        result = self.report(
            "compare",
            target=target,
            section="overview",
            metric="Life",
            sort="absolute",
            offset=0,
            limit=50,
        )
        self.assertEqual(result["target"]["value"], result["base"]["value"] + 12)
        self.assertEqual(next(row["delta"] for row in result["rows"] if row["name"] == "Life"), 12)
        same = self.report(
            "compare",
            target=Target(name="Base"),
            section="items",
            metric="Life",
            sort="gain",
            offset=0,
            limit=2,
        )
        self.assertEqual(same["total"], 0)
        self.assertEqual(self.path.read_bytes(), XML)

    def test_power_paths_and_changes(self):
        data = self.report(
            "power",
            mode="unallocated",
            metrics=["Life", "TotalEHP"],
            scope="common",
            distance=2,
            limit=5,
            offset=0,
            sort="gain",
        )
        self.assertTrue(data["rows"])
        row = data["rows"][0]
        self.assertEqual(row["points"], len(row["path"]))
        self.assertEqual(row["id"], row["path"][-1])
        result = self.report(
            "bundles",
            metrics=["Life"],
            bundles=[
                [Tree(op="tree", node=row["id"], action="allocate")],
                [Tree(op="tree", node=999999, action="allocate")],
            ],
        )
        self.assertEqual(result["rows"][1]["delta"]["Life"], row["delta"]["Life"])
        self.assertEqual(result["rows"][2]["error"], "bad_node")
        self.assertEqual(self.path.read_bytes(), XML)

    def test_calcs_and_anoints(self):
        # A bare build may have no Life line because it has no life modifiers.
        data = self.report(
            "breakdown", actor="player", key="PhysicalMaximumHitTaken", limit=10, offset=0
        )
        self.assertGreater(data["value"], 0)
        self.assertTrue(data["rows"])
        with self.assertRaisesRegex(ValueError, "no_amulet"):
            self.report("anoints", offset=0, limit=1, sort="gain", metric="Life")
        if self.runtime.version == "0.28.1":
            self.assertEqual(self.report("weapons")["count"], 2)
