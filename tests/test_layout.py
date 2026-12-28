"""Keep module dependencies acyclic and the ordered Lua bundle complete."""

import ast
import unittest
from graphlib import TopologicalSorter
from pathlib import Path

from pob2_mcp.worker import LUA_DIR, OFFLINE_MODULES, offline_program


class LayoutTests(unittest.TestCase):
    def test_internal_imports_have_no_cycles(self):
        source = Path(__file__).resolve().parents[1] / "src" / "pob2_mcp"
        graph = TopologicalSorter()
        for file in source.glob("*.py"):
            tree = ast.parse(file.read_text(encoding="utf-8"))
            # Include local imports inside functions as well as top-level dependencies.
            imports = {
                node.module
                for node in ast.walk(tree)
                if isinstance(node, ast.ImportFrom) and node.level == 1 and node.module
            }
            graph.add(file.stem, *imports)
        graph.prepare()  # Raises CycleError with the offending import path.

    def test_worker_and_live_sources(self):
        self.assertEqual(OFFLINE_MODULES[0], "boot")
        self.assertEqual(OFFLINE_MODULES[-1], "offline")
        # market.lua only belongs in an explicitly installed Trade bridge.
        self.assertCountEqual([*OFFLINE_MODULES, "market"], [p.stem for p in LUA_DIR.glob("*.lua")])
        self.assertNotIn("market", OFFLINE_MODULES)
        self.assertTrue(offline_program())
