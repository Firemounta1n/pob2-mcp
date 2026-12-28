"""Optional Windows integration tests against a local, trusted stock runtime."""

import base64
import gzip
import json
import os
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from test_server import XML

from pob2_mcp.character import inspect_character
from pob2_mcp.checks import Rules
from pob2_mcp.files import sha
from pob2_mcp.filters import SlotFilter
from pob2_mcp.market import Market
from pob2_mcp.profiles import ProfileSource, evaluate
from pob2_mcp.restore import Recovery, pinned_files
from pob2_mcp.runtime import SUPPORTED_VERSIONS, Runtime
from pob2_mcp.trade_links import TradeLocale
from pob2_mcp.worker import LUA_DIR, run


def character():
    return {
        "name": "Fixture",
        "level": 40,
        "class": "Witch",
        "league": "Test League",
        "realm": "poe2",
        "jewels": [],
        "passives": {
            "hashes": [],
            "specialisations": {},
            "skill_overrides": {},
            "jewel_data": {},
            "quest_stats": {},
        },
        "skills": [
            {"typeLine": "Spark", "name": "", "properties": [], "socketedItems": [], "support": False}
        ],
        "equipment": [
            {
                "inventoryId": "Ring",
                "id": "test-item",
                "rarity": "Rare",
                "ilvl": 35,
                "name": "Test Band",
                "typeLine": "Iron Ring",
                "baseType": "Iron Ring",
                "identified": True,
                "explicitMods": ["+10 to maximum Life"],
                "properties": [],
                "frameType": 2,
                "sockets": [],
                "socketedItems": [],
            }
        ],
    }


def frames(real, temp, market=False):
    """Boot native Lua with GUI calls stubbed and file exchange confined to a disposable directory."""
    boot = (LUA_DIR / "boot.lua").read_text()
    boot = boot.replace('GetScriptPath() return ""', "GetScriptPath() return opts.dir")
    boot = boot.replace(
        "function LoadModule(name, ...)",
        """function LoadModule(name, ...)
        if name=="Modules/Main" then
            local path, payload = GetScriptPath, INPUT_JSON
            -- Exercise native C function detection without opening a GUI.
            if opts.market then GetScriptPath, INPUT_JSON = os.clock, nil end
            local module = assert(loadstring(opts.main,"@Main.lua"))(...)
            GetScriptPath, INPUT_JSON = path, payload
            return module
        end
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
local function resolve(name)
    if opts.market and name:sub(1,2)=="./" then return opts.dir..name:sub(2) end
    return name
end
local ready=false
local original=io.open
io.open=function(name,mode)
    name=resolve(name)
    if not ready and name==root.."read" then return nil end
    if name:sub(1,#root)==root then return openFile(name,mode) end
    return original(name,mode)
end
os.remove=function(name)
    name=resolve(name)
    if name==root.."read" then return remove(name) end
end
os.rename=function(a,b)
    a,b=resolve(a),resolve(b)
    if a:sub(1,#root)==root and b:sub(1,#root)==root then return rename(a,b) end
end
local tick=GetTime()
GetTime=function() tick=tick+250 return tick end
app.main:SetMode("BUILD",opts.dir.."/Builds/Example.xml","Example",opts.xml)
frame()
app.main.modes.BUILD:ResetModFlags()
app.main.modes.BUILD.dbFileName="./Builds/Example.xml"
if opts.market then
    -- Simulate the renderer's inactive-window check after weak references
    -- have been collected. The bridge must keep a yielded thread alive.
    collectgarbage()
    local polling = false
    for co in pairs(coroutine._list()) do
        if coroutine.status(co)=="suspended" then polling=true end
    end
    assert(polling)
    app.main.modes.BUILD.importTab.lastLeague="Test League"
    app.main.modes.BUILD.importTab.lastCharacterHash=common.sha1("Fixture")
    app.main.api={authToken="fixture",ValidateAuth=function(_,callback) callback(true,false) end}
    function app.main.api:DownloadCharacter(realm,name,callback)
        assert(realm=="poe2" and name=="Fixture" and not coroutine.running())
        local f=assert(io.open("./poe_api_response.json","rb"))
        local raw=f:read("*a")
        f:close()
        callback(raw)
    end
    local calls=0
    -- Keep PoB's request queue, rate limiter, search and item parser intact.
    function app:DownloadPage(url,cb,options)
        local response
        if opts.market=="items" then
            if options.body then
                local body=json.decode(options.body)
                local query=body.query
                assert(body.sort.price=="asc" and query.status.option=="securable")
                local price=query.filters.trade_filters.filters.price
                assert(price.option=="divine" and price.max==3)
                calls=calls+1
                local stats=query.stats[1].filters
                if calls==1 then
                    assert(query.type=="Breach Tablet" and #stats==1)
                    assert(stats[1].id=="pseudo.pseudo_number_of_uses_remaining")
                    assert(stats[1].value.min==10)
                    response={id="fixture",result={"1","2","3","5"},total=4}
                else
                    assert(calls==2 and query.type=="Expedition Logbook" and #stats==0)
                    response={id="fixture",result={"4"},total=1}
                end
            else
                local ids=assert(url:match("/fetch/([^?]+)"))
                response={result={}}
                for id in ids:gmatch("%d+") do
                    local item={name="Test Breach",rarity="Rare",typeLine="Breach Tablet",ilvl=80,
                        properties={{name="{0} uses remaining",values={{"10",0}},displayMode=3}},
                        explicitMods={{description="45% increased Quantity of Hiveblood found in Map"}}}
                    if id=="4" then
                        item={name="",rarity="Normal",typeLine="Expedition Logbook",ilvl=80}
                    end
                    -- Listing 5 disappeared between search and fetch.
                    if id~="5" then
                        local price={currency=id=="2" and "chaos" or "divine",amount=id=="3" and 4 or 2}
                        table.insert(response.result,{id=id,item=item,listing={
                            price=price,account={name="DO_NOT_INCLUDE"},whisper="DO_NOT_INCLUDE"}})
                    end
                end
            end
        elseif options.body then
            local query=json.decode(options.body)
            if query.sort.price then
                assert(query.sort.price=="asc" and query.query.stats[1].type=="and")
                assert(query.query.filters.trade_filters.filters.price.max==3)
            else
                assert(query.sort["statgroup.0"]=="desc")
            end
            assert(#query.query.stats[1].filters>0)
            calls=calls+1
            assert(calls<=2)
            local ids={tostring(calls)}
            if query.sort.price then
                for i=2,101 do table.insert(ids,tostring(i)) end
            end
            response={id="fixture",result=ids,total=#ids}
        else
            response={result={}}
            local ids=assert(url:match("/fetch/([^?]+)"))
            for id in ids:gmatch("%d+") do
                table.insert(response.result,{id=id,
                item={name="Test Band",rarity="Rare",typeLine="Iron Ring",ilvl=35,
                      explicitMods={{description="+90 to maximum Life"}}},
                listing={price={currency="divine",amount=1},
                         account={name="DO_NOT_INCLUDE"},whisper="DO_NOT_INCLUDE"}})
            end
            assert(#response.result<=10)
        end
        cb({header="HTTP/1.1 200 OK",body=json.encode(response)})
    end
end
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
    if market:
        item = "Rarity: RARE\nTest Band\nIron Ring\nItem Level: 35\nImplicits: 0\n+10 to maximum Life"
        data.update(market=market)
        data["xml"] = data["xml"].replace(
            "</PathOfBuilding2>",
            f'<Items activeItemSet="1"><Item id="1">{item}</Item><Item id="2">{item}</Item>'
            '<ItemSet id="1" title="Default"><Slot name="Ring 1" itemId="1"/>'
            '<Slot name="Ring 2" itemId="2"/></ItemSet></Items></PathOfBuilding2>',
        )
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

    def test_mechanic_dependencies(self):
        program = b"\n".join(
            path.read_bytes()
            for path in (
                LUA_DIR / "mechanics.lua",
                LUA_DIR / "profiles.lua",
                Path(__file__).with_name("mechanics.lua"),
            )
        )
        old = Path.cwd()
        try:
            os.chdir(self.real.home)
            with os.add_dll_directory(str(self.real.home)):
                self.assertEqual(run(program, b"{}"), b"ok")
        finally:
            os.chdir(old)

    def test_profiles_round_trip(self):
        initial = json.dumps({"character": character()}).encode()
        cache = self.temp.home / "poe_api_response.json"
        cache.write_bytes(initial)
        build = ProfileSource(source="character", sha256=sha(initial), skill="Spark")
        result = evaluate(
            self.temp,
            build,
            "apply",
            character=True,
            new_name="Profiles",
            rules=Rules(),
            assumptions={"burst": {"conditionEnemyShocked": True}},
        )
        self.assertEqual(cache.read_bytes(), initial)
        self.assertFalse(result["copy"]["overwritten"])
        self.assertNotIn("xml", result)
        plans = result["profiles"]
        self.assertEqual(plans["mapping"]["enemyIsBoss"], "None")
        self.assertEqual(plans["boss"]["enemyIsBoss"], "Pinnacle")
        self.assertNotIn("conditionEnemyShocked", plans["boss"]["settings"])
        self.assertTrue(plans["burst"]["settings"]["conditionEnemyShocked"])
        self.assertGreater(
            plans["burst"]["stats"]["CombinedDPS"], plans["boss"]["stats"]["CombinedDPS"]
        )
        saved = ProfileSource(source="saved", name="Profiles", group=result["hero"]["group"])
        data = evaluate(self.temp, saved, "analyze")
        self.assertEqual(data["hero"]["skill"], "Spark")
        self.assertEqual(data["current"], result["current"])
        self.assertTrue(
            any(f["var"] == "conditionEnemyShocked" and f["adjustable"] for f in data["fields"])
        )
        self.assertFalse(any(f["var"].startswith("quest") for f in data["fields"]))
        suggestions = evaluate(self.temp, saved, "suggest")
        self.assertTrue(any(p["var"] == "conditionEnemyShocked" for p in suggestions["probes"]))
        with self.assertRaisesRegex(ValueError, "invalid_profile_assumption"):
            evaluate(self.temp, saved, "compare", assumptions={"mapping": {"questFake": True}})
        with self.assertRaisesRegex(ValueError, "inactive_skill"):
            evaluate(self.temp, ProfileSource(source="saved", name="Profiles", group=9999), "compare")

    def test_profile_selection_and_minion_metrics(self):
        fixture = character()
        fixture["skills"][0]["typeLine"] = "Skeletal Warrior"
        cache = self.temp.home / "poe_api_response.json"
        cache.write_bytes(json.dumps({"character": fixture}).encode())
        build = ProfileSource(
            source="character", sha256=sha(cache.read_bytes()), skill="Skeletal Warrior"
        )
        result = evaluate(self.temp, build, "compare", character=True)
        self.assertEqual(result["hero"]["gem"], build.skill)
        self.assertIn("Minion.Life", result["profiles"]["baseline"]["stats"])
        fixture["skills"] *= 2
        cache.write_bytes(json.dumps({"character": fixture}).encode())
        build.sha256 = sha(cache.read_bytes())
        with self.assertRaisesRegex(ValueError, "ambiguous_skill"):
            evaluate(self.temp, build, "analyze", character=True)

    def test_stock_line_endings(self):
        temp = self.temp
        temp.main.parent.mkdir()
        lf = self.real.main.read_bytes().replace(b"\r\n", b"\n")
        for original in (lf, lf.replace(b"\n", b"\r\n")):
            temp.main.write_bytes(original)
            self.assertEqual(temp.install(trade=True), "installed-trade")
            self.assertEqual(temp.install(remove=True), "original")
            self.assertEqual(temp.main.read_bytes(), original)
            temp.backup.unlink()

    def test_verified_recovery(self):
        rt = self.temp
        for name in pinned_files(rt.version, True):
            target = rt.home / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((self.real.home / name).read_bytes())
        original = rt.main.read_bytes()
        guard = Recovery(rt, True)
        guard.check()
        self.assertEqual(rt.recovery["state"], "not_installed")
        rt.install(trade=True)
        installed = rt.main.read_bytes()
        guard.check()
        self.assertEqual(rt.recovery["state"], "verified")
        # A same-version integrity repair can also replace the extension.
        rt.main.write_bytes(original)
        guard.check()
        self.assertEqual(rt.recovery["state"], "restored", rt.recovery)
        self.assertEqual(rt.main.read_bytes(), installed)
        rt.main.write_bytes(b"-- unrelated changes")
        guard.check()
        self.assertEqual(rt.recovery["state"], "blocked")
        self.assertEqual(rt.main.read_bytes(), b"-- unrelated changes")
        rt.main.write_bytes(original)
        manifest = rt.home / "manifest.xml"
        initial = manifest.read_bytes()
        release = self.real.version
        branch, number = release.rsplit(".", 1)
        patch = f"{branch}.{int(number) + 1}"
        manifest.write_bytes(initial.replace(release.encode(), patch.encode()))
        guard.check()
        self.assertEqual(rt.version, patch)
        self.assertEqual(rt.recovery["state"], "restored", rt.recovery)
        self.assertEqual(rt.main.read_bytes(), installed)
        self.assertEqual(rt.backup.read_bytes(), original)
        rt.main.write_bytes(original)
        mod = rt.home / "Classes/TradeQuery.lua"
        mod.write_bytes(b"-- changed")
        guard.check()
        self.assertEqual(rt.recovery["state"], "blocked")
        self.assertEqual(rt.main.read_bytes(), original)
        mod.write_bytes((self.real.home / "Classes/TradeQuery.lua").read_bytes())
        for mismatch in (*SUPPORTED_VERSIONS, "0.29.0"):
            if mismatch == release:
                continue
            manifest.write_bytes(initial.replace(release.encode(), mismatch.encode()))
            guard.check()
            self.assertEqual(rt.recovery["state"], "blocked")
            self.assertEqual(rt.main.read_bytes(), original)
        manifest.write_bytes(initial)
        rt.install(remove=True)
        guard.check()
        self.assertEqual(rt.recovery["state"], "not_installed")
        self.assertEqual(rt.main.read_bytes(), original)

    def test_quest_hashes_in_character_and_export(self):
        fixture = character()
        fixture["passives"].update(
            hashes=[46213, 14354, 55625, 7855],
            quest_stats=[],
            skill_overrides={
                "7855": {"id": "QuestFlagRewardPassiveTattoo3_2Used_", "name": "Test", "stats": []}
            },
        )
        cache = self.temp.home / "poe_api_response.json"
        initial = json.dumps({"character": fixture}).encode()
        cache.write_bytes(initial)
        current = inspect_character(self.temp, skill="Spark")
        self.assertEqual(current["stats"]["Spirit"], 100)
        name = "Ngamahu's Test" if self.real.version == "0.26.0" else "Tattoo of Ngamahu"
        self.assertEqual(current["questRewards"]["mapped"][name], 2)
        source = inspect_character(self.temp, current["sha256"], export=True)
        rebuilt = self.temp.worker(source)
        self.assertEqual(rebuilt["stats"]["Spirit"], 100)
        self.assertEqual(cache.read_bytes(), initial)

    def test_native_quest_variants(self):
        if self.real.version == "0.26.0":
            self.skipTest("Native quest nodes require 0.27.0 or later")
        fixture = character()
        fixture["passives"].update(
            hashes=[64768, 7855, 7753, 22820],
            quest_stats=["+100 to Spirit"],
            skill_overrides={
                "64768": {
                    "id": "QuestFlagRewardPassiveJusticeScaleActive2",
                    "name": "Goddess of Justice",
                },
                "7855": {"id": "unknown", "name": "Fire Tattoo of Ngamahu"},
                "22820": None,
            },
        )
        cache = self.temp.home / "poe_api_response.json"
        cache.write_bytes(json.dumps({"character": fixture}).encode())
        current = inspect_character(self.temp, skill="Spark")
        rewards = current["questRewards"]
        self.assertEqual(rewards["source"], "passive_tree")
        self.assertEqual(rewards["mapped"], {"Goddess of Justice": 2, "Uhtred's Boon": True})
        self.assertEqual(rewards["unresolved"], ["Clan Relics", "Tattoo of Ngamahu"])
        self.assertEqual(current["stats"]["Spirit"], 10)
        nodes = {node["id"]: node for node in current["passives"]}
        self.assertIn("30% increased Mana Recovery from Flasks", nodes[64768]["stats"])

    def test_character_and_custom_filters(self):
        temp = self.temp
        temp.main.parent.mkdir()
        temp.main.write_bytes(self.real.main.read_bytes())
        self.assertEqual(temp.install(trade=True), "installed-trade")
        cache = temp.home / "poe_api_response.json"
        fixture = character()
        cache.write_bytes(json.dumps({"character": fixture}).encode())
        imported = inspect_character(temp, skill="Spark")
        self.assertEqual(imported["hero"]["skill"], "Spark")
        self.assertEqual(imported["equipment"]["Ring 1"]["name"], "Test Band, Iron Ring")
        with ThreadPoolExecutor(1) as pool:
            task = pool.submit(frames, self.real, temp, True)
            try:
                api = Market(temp, allow_character=True)
                base = temp.live(timeout=12)
                cmd = {"mode": "character_refresh", "token": base["hero"]["token"]}
                cache.write_bytes(json.dumps({"character": dict(fixture, name="Another")}).encode())
                with self.assertRaisesRegex(ValueError, "wrong_character"):
                    temp.live(cmd)
                cache.write_bytes(json.dumps({"character": fixture}).encode())
                refreshed = temp.live(cmd)
                self.assertEqual(refreshed["state"], "complete")
                self.assertEqual(temp.live()["hero"]["characterRefresh"], refreshed)
                jobs = [{"slot": "Ring 1", "weights": [{"stat": "Life", "weightMult": 1}]}]
                filters = {
                    "Ring 1": SlotFilter(
                        category="accessory.ring", stats={"explicit.stat_1": {"min": 10}}
                    )
                }
                plan = api.prepare(
                    base,
                    jobs,
                    "div",
                    3,
                    filters=filters,
                    group=1,
                    profile="mapping",
                    character_sha256=imported["sha256"],
                    rules=Rules(),
                )
                self.assertEqual(plan["source"], "character")
                self.assertEqual(plan["pages"], 10)
                self.assertEqual(plan["maxItemsPerSlot"], 100)
                self.assertFalse(plan["submitted"])
                self.assertNotIn("Fixture", str(plan))
                cache.write_bytes(cache.read_bytes() + b" ")
                with self.assertRaisesRegex(ValueError, "cache changed"):
                    api.start(plan["plan_id"])
                cache.write_bytes(json.dumps({"character": fixture}).encode())
                run = api.start(plan["plan_id"])
                result = api.review(run["run_id"], wait=25)
                self.assertEqual(result["source"], "character")
                self.assertEqual(result["hero"]["profile"]["settings"]["enemyIsBoss"], "None")
                self.assertEqual(result["checked"], 100)
                self.assertIn("MissingColdResist", result["excludedByReason"])
                self.assertFalse(result["bestSingles"])
                self.assertEqual(temp.live()["equipment"], base["equipment"])
                self.assertEqual(temp.live()["hero"]["revision"], base["hero"]["revision"])
            finally:
                (temp.bridge / "stop").touch()
                self.assertEqual(task.result(), b"true")

    def test_item_search_without_equipment_slot(self):
        temp = self.temp
        temp.main.parent.mkdir()
        temp.main.write_bytes(self.real.main.read_bytes())
        self.assertEqual(temp.install(trade=True), "installed-trade")

        def start(run_id, base, stats):
            query = {
                "status": {"option": "securable"},
                "type": base,
                "stats": [{"type": "and", "filters": stats}],
                "filters": {"trade_filters": {"filters": {"price": {"option": "divine", "max": 3}}}},
            }
            return {
                "mode": "trade_items_start",
                "id": run_id,
                "league": "Test League",
                "limit": 3,
                "currency": "divine",
                "pages": 1,
                "jobs": [{"body": json.dumps({"query": query, "sort": {"price": "asc"}})}],
            }

        def complete(command):
            temp.live(command)
            deadline = time.monotonic() + 5
            while True:
                result = temp.live({"mode": "trade_items_results", "id": command["id"]})
                if result["state"] != "pending" or time.monotonic() > deadline:
                    break
            self.assertEqual(result["state"], "complete", result)
            self.assertNotIn("DO_NOT_INCLUDE", str(result))
            return result

        with ThreadPoolExecutor(1) as pool:
            task = pool.submit(frames, self.real, temp, "items")
            try:
                status = temp.live({"mode": "trade_items_status"}, timeout=12)
                self.assertEqual(status["trade"], "ready")
                self.assertEqual(status["league"], "Test League")
                uses = {"id": "pseudo.pseudo_number_of_uses_remaining", "value": {"min": 10}}
                tablet = start("a" * 24, "Breach Tablet", [uses])
                with self.assertRaises(ValueError):
                    temp.live(dict(tablet, id="f" * 24, limit=2))
                result = complete(tablet)
                # The mock accepts exactly one search per item type.
                self.assertEqual(temp.live(tablet), result)
                (row,) = result["results"][0]["rows"]
                self.assertEqual(
                    set(row), {"key", "price", "currency", "raw", "base", "name", "rarity", "ilvl"}
                )
                self.assertTrue(row["key"])
                self.assertEqual(row["base"], "Breach Tablet")
                self.assertEqual((row["price"], row["currency"]), (2, "divine"))
                self.assertIn("Breach Tablet", row["raw"])
                self.assertIn("10 uses remaining", row["raw"])
                self.assertIn("45% increased Quantity of Hiveblood found in Map", row["raw"])
                temp.live({"mode": "trade_items_collect", "id": tablet["id"]})

                logbook = start("b" * 24, "Expedition Logbook", [])
                (row,) = complete(logbook)["results"][0]["rows"]
                self.assertIn("Expedition Logbook", row["raw"])
                temp.live({"mode": "trade_items_collect", "id": logbook["id"]})
                self.assertEqual(temp.live({"mode": "trade_items_status"})["trade"], "ready")
            finally:
                (temp.bridge / "stop").touch()
                self.assertEqual(task.result(), b"true")

    def test_trader_without_popup(self):
        temp = self.temp
        temp.main.parent.mkdir()
        temp.main.write_bytes(self.real.main.read_bytes())
        self.assertEqual(temp.install(trade=True), "installed-trade")
        with ThreadPoolExecutor(1) as pool:
            task = pool.submit(frames, self.real, temp, True)
            try:
                api = Market(temp)
                base = temp.live(timeout=12)
                self.assertEqual(base["hero"]["trade"], "ready")
                with ThreadPoolExecutor(3) as readers:
                    results = [readers.submit(temp.live) for _ in range(3)]
                    for r in results:
                        self.assertEqual(r.result()["hero"]["token"], base["hero"]["token"])
                self.assertTrue((temp.bridge / "bridge.status").read_text().startswith("active "))
                jobs = [
                    {"slot": s, "weights": [{"stat": "Life", "weightMult": 1}], "required": []}
                    for s in ("Ring 1", "Ring 2")
                ]
                locale = TradeLocale(language="fr", bases={"Iron Ring": "Bague en fer"})
                plan = api.prepare(base, jobs, "div", 3, link_locale=locale, pages=2)
                self.assertEqual(plan["pages"], 2)
                self.assertEqual(plan["maxItemsPerSlot"], 20)
                for invalid in [0, 11, True, 1.5]:
                    with self.assertRaisesRegex(ValueError, "pages"):
                        api.prepare(base, jobs, "div", 3, pages=invalid)
                self.assertFalse(plan["submitted"])
                self.assertTrue(plan["queries"]["Ring 1"]["weights"])
                self.assertIn("tradeUrl", plan["queries"]["Ring 1"])
                sent = api.start(plan["plan_id"])
                self.assertTrue(sent.get("submitted"), sent)
                self.assertTrue(api.start(plan["plan_id"])["repeated"])
                result = api.review(sent["run_id"], pair=["Ring 1", "Ring 2"], wait=5)
                self.assertEqual(result["state"], "complete", result)
                self.assertEqual(result["checked"], 3)
                self.assertEqual(result["tradeUrlKind"], "filtered_search")
                self.assertEqual(
                    result["searchUrls"]["Ring 1"]["tradeUrl"], plan["queries"]["Ring 1"]["tradeUrl"]
                )
                offers = result["bestPairs"][0]["offers"]
                self.assertEqual(len(offers), 2)
                for offer in offers:
                    localized = offer["localizedTradeUrl"]
                    self.assertTrue(localized.startswith("https://fr.pathofexile.com/trade2/"))
                    encoded = localized.rsplit("/", 1)[1]
                    local = json.loads(gzip.decompress(base64.urlsafe_b64decode(encoded + "===")))
                    prefix, payload = offer["tradeUrl"].rsplit("/", 1)
                    self.assertEqual(
                        prefix, "https://www.pathofexile.com/trade2/search/poe2/Test%20League"
                    )
                    self.assertNotIn("=", payload)
                    body = gzip.decompress(
                        base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))
                    )
                    self.assertNotIn(b"DO_NOT_INCLUDE", body)
                    query = json.loads(body)
                    self.assertEqual(local, dict(query, type="Bague en fer"))
                    self.assertEqual(query["type"], "Iron Ring")
                    self.assertEqual(
                        query["filters"]["type_filters"]["filters"]["ilvl"], {"min": 35, "max": 35}
                    )
                    self.assertEqual(
                        query["filters"]["trade_filters"]["filters"]["price"],
                        {"option": "divine", "min": 1, "max": 1},
                    )
                    self.assertEqual(query["stats"][0]["filters"][0]["value"], {"min": 90, "max": 90})
                self.assertEqual(
                    result["bestSingles"][0]["offers"][0]["tradeUrl"], offers[0]["tradeUrl"]
                )
                self.assertEqual(temp.live()["hero"]["trade"], "ready")
                cheaper = api.review(
                    sent["run_id"],
                    pair=["Ring 1", "Ring 2"],
                    budget=1,
                    link_locale=TradeLocale(language="en"),
                )
                reviewed = cheaper["bestSingles"][0]["offers"][0]
                self.assertNotIn("localizedTradeUrl", reviewed)
                self.assertEqual(reviewed["tradeUrl"], offers[0]["tradeUrl"])
                self.assertEqual(cheaper["checked"], 2)
                self.assertEqual(cheaper["bestPairs"], [])
                self.assertGreater(result["bestPairs"][0]["changes"]["Life"], 0)
                self.assertNotIn("DO_NOT_INCLUDE", str(result))
                self.assertEqual(temp.live()["equipment"], base["equipment"])
                self.assertEqual(temp.live()["hero"]["revision"], base["hero"]["revision"])
            finally:
                (temp.bridge / "stop").touch()
                self.assertEqual(task.result(), b"true")
        self.assertEqual(temp.install(remove=True), "original")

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
