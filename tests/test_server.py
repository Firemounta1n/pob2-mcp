"""Public tests use only synthetic XML. No installation or character is required."""

import base64
import gzip
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch as mock_patch

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from pydantic import ValidationError

from pob2_mcp.__main__ import main
from pob2_mcp.files import build_path, builds, publish, sha, verify
from pob2_mcp.market import trade_link
from pob2_mcp.models import Config, Equip
from pob2_mcp.profiles import ProfileSource, evaluate
from pob2_mcp.runtime import Runtime, patch
from pob2_mcp.server import create
from pob2_mcp.trade_links import TradeLocale, offer_urls, trade_urls

DISCOVERY = {"pob_guide", "pob_context", "pob_trade_catalog"}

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

    def test_repriced_item_link(self):
        item = {"currency": "divine", "price": 6}
        stats = [{"id": f"explicit.stat_{i}", "value": {"min": i, "max": i}} for i in range(1, 4)]
        selector = {"base": "Iron Ring", "itemLevel": 70, "filters": stats}
        url = trade_link("Test League", item, selector)
        self.assertEqual(url, trade_link("Test League", dict(item, price=9), selector))
        query = self.decode_search(url)
        self.assertNotIn("trade_filters", query["filters"])
        self.assertEqual(query["stats"][0]["filters"], stats)
        self.assertEqual(query["filters"]["type_filters"]["filters"]["ilvl"], {"min": 70, "max": 70})
        self.assertEqual(item["price"], 6)
        for league in ("../path", "..", "Bad\nLeague"):
            with self.assertRaises(ValueError):
                trade_link(league, item, selector)

    def decode_search(self, url):
        blob = url.rsplit("/", 1)[1]
        self.assertRegex(blob, r"^H4sIAAAAAAAA[A-Za-z0-9_-]+$")
        return json.loads(gzip.decompress(base64.urlsafe_b64decode(blob + "=" * (-len(blob) % 4))))

    def test_trade_site_locale_and_envelope(self):
        league = "Conquerors of Wraeclast"
        segment = "/trade2/search/poe2/Conquerors%20of%20Wraeclast/"
        q = {"status": {"option": "securable"}, "stats": [{"type": "and", "filters": []}]}
        # Captured in the RU trade UI, without item filters.
        sample = (
            "H4sIAAAAAAAACqtWKi5JLCktVrKqVsovKMnMz1OyUipOTS4tSkzKSVWq1QHLFytZRVcrlVQWpCp"
            "ZKSXmpSjpKKVl5pSkFoEkYmtjawH6Jta0RwAAAA"
        )
        self.assertEqual(self.decode_search("/" + sample), q)
        locale = TradeLocale(language="ru", bases={"Sapphire": "Сапфир"})
        self.assertEqual(self.decode_search(trade_urls(league, q, locale)["localizedTradeUrl"]), q)
        q["type"] = "Sapphire"
        links = trade_urls(league, q, locale)
        self.assertTrue(links["localizedTradeUrl"].startswith("https://ru.pathofexile.com" + segment))
        self.assertTrue(links["tradeUrl"].startswith("https://www.pathofexile.com" + segment))
        self.assertEqual(self.decode_search(links["localizedTradeUrl"]), dict(q, type="Сапфир"))
        self.assertEqual(self.decode_search(links["tradeUrl"]), q)
        self.assertEqual(q["type"], "Sapphire")
        for unknown in (
            dict(q, type="Unknown"),
            dict(q, name="Unknown"),
            dict(q, type={"option": "X"}),
        ):
            self.assertEqual(trade_urls(league, unknown, locale), trade_urls(league, unknown))
        with self.assertRaises(ValueError):
            trade_urls(league, {"query": q, "sort": {"price": "asc"}})

    def test_offer_localizes_base_and_keeps_rolls(self):
        rows = [{"id": "explicit.stat_669069897", "value": {"min": 7.2, "max": 7.2}}]
        selector = {"base": "Lethal Trap", "itemLevel": 76, "filters": rows}
        item = {"currency": "divine", "price": 10, "raw": "DO_NOT_INCLUDE"}
        locale = TradeLocale(language="ru-RU", bases={"Lethal Trap": "Смертельная ловушка"})
        links = offer_urls("Test League", item, selector, locale)
        en = self.decode_search(links["tradeUrl"])
        ru = self.decode_search(links["localizedTradeUrl"])
        self.assertEqual(ru, dict(en, type="Смертельная ловушка"))
        self.assertEqual(ru["stats"][0]["filters"], rows)
        self.assertNotIn("DO_NOT_INCLUDE", str(ru))

    def test_english_remains_identical_across_locales(self):
        league = "Test & League #1"
        item = {"currency": "divine", "price": 2}
        selector = {"base": "Iron Ring", "itemLevel": 83, "filters": []}
        default = trade_link(league, item, selector)
        self.assertIn("www.pathofexile.com/trade2/search/poe2/Test%20%26%20League%20%231/", default)
        english = self.decode_search(default)
        self.assertEqual(english["type"], "Iron Ring")
        for tag, host, text in [
            ("de-DE", "de", "Eisenring"),
            ("fr", "fr", "Bague en fer"),
            ("ja_JP", "jp", "鉄の指輪"),
            ("ru", "ru", "Железное кольцо"),
        ]:
            with self.subTest(tag=tag):
                locale = TradeLocale(language=tag, bases={"Iron Ring": text})
                links = offer_urls(league, item, selector, locale)
                self.assertEqual(links["tradeUrl"], default)
                local = links["localizedTradeUrl"]
                self.assertTrue(local.startswith(f"https://{host}.pathofexile.com/trade2/"))
                self.assertEqual(self.decode_search(local), dict(english, type=text))
        for tag in ("en-US", "ru", "fr", "ja", "zh-Hant", "xx"):
            locale = TradeLocale(language=tag)
            self.assertEqual(offer_urls(league, item, selector, locale), {"tradeUrl": default})

    def test_neutral_weighted_filter_and_host_allowlist(self):
        q = {
            "status": {"option": "securable"},
            "stats": [
                {"type": "weight", "filters": [{"id": "explicit.stat_1", "value": {"weight": 2.5}}]}
            ],
            "filters": {"trade_filters": {"filters": {"price": {"max": 7.5, "option": "divine"}}}},
        }
        en = trade_urls("Test", q)
        self.assertEqual(list(en), ["tradeUrl"])
        for tag, host in [
            ("pt-BR", "br.pathofexile.com"),
            ("ko", "poe.kakaogames.com"),
            ("es", "es.pathofexile.com"),
            ("th", "th.pathofexile.com"),
        ]:
            links = trade_urls("Test", q, TradeLocale(language=tag))
            self.assertEqual(links["tradeUrl"], en["tradeUrl"])
            self.assertTrue(links["localizedTradeUrl"].startswith("https://" + host + "/trade2/"))
            self.assertEqual(self.decode_search(links["localizedTradeUrl"]), q)
        for bad in ("ru.example.org", "../fr", "https://example.org", "en#test", "jp/"):
            with self.assertRaises(ValidationError):
                TradeLocale(language=bad)
        with self.assertRaises(ValidationError):
            TradeLocale(language="fr", bases={"Iron Ring": " "})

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

    async def test_profile_tools_are_opt_in(self):
        names = {t.name: t for t in await create(self.runtime, profiles=True).list_tools()}
        for action in ("analyze", "suggest", "compare"):
            self.assertTrue(names["pob_config_" + action].annotations.readOnlyHint)
        self.assertNotIn("pob_config_apply", names)
        copies = create(self.runtime, profiles=True, profile_copies=True, live=True)
        names = {t.name: t for t in await copies.list_tools()}
        self.assertFalse(names["pob_config_apply"].annotations.readOnlyHint)
        self.assertNotIn("pob_edit", names)
        self.assertNotIn("pob_save_copy", names)

    def test_profile_source_guards(self):
        for args in (
            {"source": "live", "name": "Example", "token": "a" * 32},
            {"source": "character", "sha256": sha(XML)},
            {"source": "saved", "name": "Example", "group": 0},
            {"source": "live", "token": "a" * 32, "sha256": sha(XML)},
        ):
            with self.assertRaises(ValidationError):
                ProfileSource(**args)
        saved = ProfileSource(source="saved", name="Example")
        with self.assertRaisesRegex(ValueError, "digest"):
            evaluate(self.runtime, saved, "apply", new_name="Copy")
        stale = ProfileSource(source="saved", name="Example", sha256="0" * 64)
        with self.assertRaisesRegex(ValueError, "Source changed"):
            evaluate(self.runtime, stale, "apply", new_name="Copy")
        with self.assertRaisesRegex(ValueError, "unused name"):
            evaluate(self.runtime, stale, "apply", new_name="Example")
        live = ProfileSource(source="live", token="a" * 32)
        with self.assertRaisesRegex(ValueError, "requires"):
            evaluate(self.runtime, live, "compare")
        with self.assertRaisesRegex(ValueError, "digest"):
            evaluate(self.runtime, live, "apply", new_name="Copy", live_export=True)
        self.assertFalse((self.folder / "Copy.xml").exists())

    async def test_offline_start(self):
        server = create(self.runtime)
        _, state = await server.call_tool("pob_status", {})
        diag = state["onboarding"]
        self.assertEqual(diag["availableTools"], sorted(t.name for t in await server.list_tools()))
        self.assertTrue(diag["capabilities"]["saved"])
        self.assertFalse(diag["capabilities"]["liveReports"])
        _, start = await server.call_tool("pob_guide", {})
        self.assertEqual(sha(start["text"].encode()), diag["guide"]["sha256"])
        with self.assertRaises(ToolError):
            await server.call_tool("pob_guide", {"topic": "../server"})

    async def test_capabilities(self):
        for writable, live, count in [
            (False, False, 29),
            (False, True, 29),
            (True, False, 30),
            (True, True, 36),
        ]:
            tools = await create(self.runtime, writable=writable, live=live).list_tools()
            self.assertEqual(len([t for t in tools if t.name not in DISCOVERY]), count)
            self.assertTrue(DISCOVERY <= {t.name for t in tools})
            for name in ("pob_audit", "pob_reoptimize"):
                tool = next(t for t in tools if t.name == name)
                self.assertTrue(tool.annotations.readOnlyHint)
                self.assertFalse(tool.annotations.openWorldHint)
            self.assertEqual(all(t.annotations.readOnlyHint for t in tools), not writable)
            self.assertEqual("pob_save" in {t.name for t in tools}, writable and live)
            self.assertEqual(
                {t.name for t in tools if t.name.startswith("pob_trade_")}, {"pob_trade_catalog"}
            )

    async def test_trade_requires_live_and_opt_in(self):
        offline = await create(self.runtime, trade=True).list_tools()
        self.assertEqual(len(offline), 29 + len(DISCOVERY))
        self.assertIn("pob_analyze_gear", {t.name for t in offline})
        tools = await create(self.runtime, live=True, trade=True).list_tools()
        names = {t.name: t.annotations for t in tools}
        self.assertEqual(len(names), 38 + len(DISCOVERY))
        self.assertTrue(names["pob_trade_items"].readOnlyHint)
        self.assertTrue(names["pob_trade_items_review"].readOnlyHint)
        self.assertTrue(names["pob_trade_items_search"].openWorldHint)
        self.assertFalse(names["pob_trade_items_search"].readOnlyHint)
        self.assertTrue(names["pob_trade_recheck"].openWorldHint)
        self.assertFalse(names["pob_trade_recheck"].readOnlyHint)
        self.assertTrue(names["pob_optimize_trade"].readOnlyHint)
        for key in (
            "pob_optimize_jewels",
            "pob_modifier_sources",
            "pob_optimize_budget",
            "pob_optimize_socket_paths",
        ):
            self.assertTrue(names[key].readOnlyHint)
            self.assertFalse(names[key].openWorldHint)
            self.assertIn(key, {t.name for t in offline})
        self.assertFalse(names["pob_optimize_trade"].openWorldHint)
        self.assertNotIn("pob_optimize_trade", {t.name for t in offline})
        self.assertTrue(names["pob_encounter"].readOnlyHint)
        self.assertTrue(names["pob_trade_filters"].readOnlyHint)
        self.assertNotIn("pob_character_refresh", names)
        self.assertNotIn("pob_edit", names)
        self.assertTrue(names["pob_trade_weights"].readOnlyHint)
        self.assertTrue(names["pob_trade_review"].readOnlyHint)
        self.assertTrue(names["pob_trade_search"].openWorldHint)
        self.assertFalse(names["pob_trade_search"].readOnlyHint)

    def serve(self, *flags):
        home = self.runtime.home
        (home / "lua51.dll").touch()
        (home / "Launch.lua").touch()
        argv = ["pob2-mcp", "serve", "--home", str(home), *flags]
        with mock_patch("sys.argv", argv), mock_patch.object(FastMCP, "run", autospec=True) as run:
            main()
            return run.call_args.args[0]

    async def test_connection_access(self):
        edit = {"pob_edit", "pob_preview", "pob_undo", "pob_view"}
        files = {"pob_open", "pob_save", "pob_save_copy", "pob_config_apply"}
        flags = ("--live", "--trade", "--profiles")
        for options, mode, allowed in [
            ([], "read-only", set()),
            (["--access", "read-only"], "read-only", set()),
            (["--access", "edit"], "edit", edit),
            (["--access", "all"], "all", edit | files),
            (["--allow-write"], "all", edit | files),
        ]:
            with self.subTest(options=options):
                server = self.serve(*flags, *options)
                names = {t.name for t in await server.list_tools()}
                self.assertEqual(names & (edit | files), allowed)
                self.assertTrue({"pob_trade_search", "pob_config_analyze"} <= names)
                with mock_patch.object(Runtime, "live", return_value={"hero": {}}):
                    _, status = await server.call_tool("pob_status", {})
                self.assertEqual(status["access"], mode)
                self.assertEqual(status["writable"], bool(allowed))
                self.assertEqual(status["liveEditable"], "pob_edit" in allowed)
                self.assertEqual(status["saveEnabled"], "pob_save" in allowed)
                self.assertEqual(status["profileCopies"], "pob_config_apply" in allowed)
                for name in (edit | files) - allowed:
                    with self.assertRaisesRegex(ToolError, "Unknown tool"):
                        await server.call_tool(name, {})

    def test_invalid_access(self):
        for flags in [
            ["--access", "edit"],
            ["--access", "unknown"],
            ["--access", "read-only", "--allow-write"],
            ["--access", "read-only", "--profiles", "--profile-copies"],
            ["--live", "--access", "edit", "--profiles", "--profile-copies"],
        ]:
            with self.subTest(flags=flags), mock_patch("sys.stderr", io.StringIO()):
                with self.assertRaises(SystemExit) as exc:
                    self.serve(*flags)
                self.assertEqual(exc.exception.code, 2)
