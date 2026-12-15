"""Optional Windows integration tests against a local, trusted stock runtime."""

import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from test_server import XML

from pob2_mcp.files import sha
from pob2_mcp.runtime import PACKAGE, Runtime
from pob2_mcp.worker import run


def frames(real, temp):
    """Boot native Lua with GUI calls stubbed and file exchange confined to a disposable directory."""
    boot = (PACKAGE / "boot.lua").read_text()
    boot = boot.replace('GetScriptPath() return ""', "GetScriptPath() return opts.dir")
    boot = boot.replace(
        "function LoadModule(name, ...)",
        """function LoadModule(name, ...)
        if name=="Modules/Main" then return assert(loadstring(opts.main,"@Main.lua"))(...) end
    """,
    )
    script = (
        """
package.path="lua/?.lua;" .. package.path
local opts=require("dkjson").decode(INPUT_JSON)
local remove,rename=os.remove,os.rename
"""
        + boot
        + """
local root=opts.dir.."/PobMcp/bridge/"
local ready=false
local original=io.open
io.open=function(name,mode)
    if not ready and name==root.."read" then return nil end
    if name:sub(1,#root)==root then return openFile(name,mode) end
    return original(name,mode)
end
os.remove=function(name) if name==root.."read" then return remove(name) end end
os.rename=function(a,b)
    if a:sub(1,#root)==root and b:sub(1,#root)==root then return rename(a,b) end
end
local tick=GetTime()
GetTime=function() tick=tick+250 return tick end
app.main:SetMode("BUILD",opts.dir.."/Builds/Example.xml","Example",opts.xml)
frame()
app.main.modes.BUILD:ResetModFlags()
ready=true
local deadline=os.time()+45
while os.time()<deadline do
    local stop=openFile(root.."stop","rb")
    if stop then stop:close() return "true" end
    frame()
end
error("test timeout")
"""
    )
    data = {
        "xml": XML.decode(),
        "main": temp.main.read_text(encoding="utf-8"),
        "dir": temp.home.as_posix(),
    }
    old = Path.cwd()
    try:
        os.chdir(real.home)
        with os.add_dll_directory(str(real.home)):
            return run(script.encode(), json.dumps(data).encode())
    finally:
        os.chdir(old)


@unittest.skipUnless(os.environ.get("POB2_TEST_HOME"), "Set POB2_TEST_HOME to test the native engine")
class NativeTests(unittest.TestCase):
    def setUp(self):
        self.real = Runtime(os.environ["POB2_TEST_HOME"])
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        home = Path(folder.name).resolve()
        (home / "manifest.xml").write_bytes((self.real.home / "manifest.xml").read_bytes())
        self.temp = Runtime(home)
        self.temp.builds.mkdir()
        (self.temp.builds / "Example.xml").write_bytes(XML)
        self.temp.worker = self.real.worker

    def test_headless(self):
        change = {"op": "config", "values": {"conditionEnemyShocked": True}}
        data = self.temp.evaluate("Example", changes=[change], export=True)
        self.assertTrue(data["hero"]["enemyShocked"])
        self.assertGreater(data["stats"]["Life"], 0)
        self.assertEqual(data["sha256"], sha(XML))
        (self.temp.builds / "Variant.xml").write_text(data["xml"], encoding="utf-8")
        self.assertTrue(self.temp.evaluate("Variant")["hero"]["enemyShocked"])
        batch = self.temp.evaluate(
            "Example",
            metric="Life",
            variants=[[change], [], [{"op": "tree", "node": 999999, "action": "allocate"}]],
        )
        self.assertEqual(batch["rows"][3]["error"], "bad_node")
        self.assertEqual(batch["rows"][0]["value"], batch["rows"][2]["value"])
        self.assertEqual((self.temp.builds / "Example.xml").read_bytes(), XML)

    def test_live_and_rollback(self):
        temp = self.temp
        temp.main.parent.mkdir()
        source = self.real.main.read_bytes()
        temp.main.write_bytes(source)
        self.assertEqual(temp.install(), "installed")
        with ThreadPoolExecutor(1) as pool:
            task = pool.submit(frames, self.real, temp)
            try:
                base = temp.live(timeout=12)["hero"]
                token = base["token"]
                preview = temp.live(
                    {"mode": "preview", "token": token, "title": "Trial", "changes": []}
                )["hero"]
                self.assertNotEqual(base["tree"], preview["tree"])
                with self.assertRaisesRegex(ValueError, "stale"):
                    temp.live({"mode": "undo", "token": token})
                edit = temp.live(
                    {
                        "mode": "edit",
                        "token": preview["token"],
                        "changes": [{"op": "config", "values": {"conditionEnemyShocked": True}}],
                    }
                )["hero"]
                self.assertTrue(edit["enemyShocked"])
                saved = temp.save_live(edit["token"], "Copy")
                self.assertFalse(saved["overwritten"])
                undo = temp.live({"mode": "undo", "token": edit["token"]})["hero"]
                self.assertFalse(undo["enemyShocked"])
                redo = temp.live({"mode": "redo", "token": undo["token"]})["hero"]
                self.assertTrue(redo["enemyShocked"])
                with self.assertRaisesRegex(ValueError, "bad_node"):
                    temp.live(
                        {
                            "mode": "edit",
                            "token": redo["token"],
                            "changes": [
                                {"op": "config", "values": {"conditionEnemyShocked": False}},
                                {"op": "tree", "action": "allocate", "node": 999999},
                            ],
                        }
                    )
                final = temp.live()["hero"]
                self.assertTrue(final["enemyShocked"])
                result = temp.save_live(final["token"], "Example", sha(XML))
                self.assertTrue(result["liveMarkedSaved"])
                self.assertEqual((temp.root / "backups" / result["backup"]).read_bytes(), XML)
            finally:
                (temp.bridge / "stop").touch()
                self.assertEqual(task.result(), b"true")
        self.assertEqual(temp.install(remove=True), "original")
        self.assertEqual(temp.main.read_bytes(), source)
