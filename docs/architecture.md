# Architecture

[Documentation](README.md) · [Engine coverage](engine-coverage.md) · [Contributor checks](../CONTRIBUTING.md)

One server process serves one trusted Windows PoB2 installation. The client starts it over stdio. Saved builds support offline reports. A running PoB process is involved only when a request uses the optional bridge.

```mermaid
flowchart TD
    Client["MCP client"] <-->|stdio| Server["Python server"]
    Server --> Guide["Bundled guide and examples"]
    Server --> Reports["Reports and optimizers"]
    XML["Saved XML or character cache"] --> Reports
    Reports -->|JSON| Worker["Isolated Python worker"]
    Worker --> Engine["Bundled Lua and installed PoB engine"]
    Server -->|Optional requests| Bridge["Local file bridge"]
    Bridge <--> PoB["Running PoB2"]
    Bridge -->|Live export| Reports
    PoB -->|Authorized search| Trader["PoB Trader"]
```

## Follow a calculation

1. [The CLI](../src/pob2_mcp/__main__.py) resolves paths and access flags. [The server](../src/pob2_mcp/server.py) registers tools and resources. A connection's tool list describes available calls. [Onboarding](../src/pob2_mcp/onboarding.py) also checks whether the data and live session are ready.
2. [Report inputs](../src/pob2_mcp/analysis.py) specify the character source and skill selection. For a multi-goal search, [pin_snapshot](../src/pob2_mcp/optimization.py) reads saved XML, imports the enabled character cache or obtains a live export. [Context](../src/pob2_mcp/context.py) binds the resolved selection, snapshot and rules to a context ID.
3. [Runtime](../src/pob2_mcp/runtime.py) starts [worker.py](../src/pob2_mcp/worker.py) with isolated Python in the PoB installation directory. The worker loads the installation's `lua51.dll`. It concatenates [our Lua modules](../src/pob2_mcp/lua) in `OFFLINE_MODULES` order. They share local variables across chunks. `boot.lua` stubs rendering and input, and `offline.lua` dispatches the request.
4. Python checks the result, goals and [constraints](../src/pob2_mcp/checks.py). [Budget planning](../src/pob2_mcp/budget.py) and [equipment placement](../src/pob2_mcp/gear_packages.py) share [candidate and conflict rules](../src/pob2_mcp/budget_picks.py). Compare complete replays against the same source. A bounded search can miss a better combination.

A detached calculation reads a copy. Editing an active set, saving a file, refreshing a cache and installing a bridge each require their own explicit operation. Keep MCP stdout for protocol messages.

## Live and Trade

- `install-live` verifies the original `Modules/Main.lua` or a recognized earlier installation before changing it. It embeds `snapshot.lua` and `control.lua`, plus `market.lua` for Trade. [Recovery](../src/pob2_mcp/restore.py) checks the installation receipt, backup, manifest and supported module hashes. [Update checks](../src/pob2_mcp/updates.py) are independent.
- Live commands exchange short-lived files under `PobMcp/bridge`. A token detects a stale revision. Local file permissions determine who can access that directory. Check state after a timeout before deciding whether to act again.
- [Equipment plans](../src/pob2_mcp/market.py) require a matching context. [Standalone item plans](../src/pob2_mcp/trade_items.py) use a league and item filters. They have separate receipts. PoB owns the signed-in session and rate limiting. Preparing a plan and submitting a search are distinct calls.
- Local reports can use [cached offers](../src/pob2_mcp/trade_cache.py). [Rechecking a shortlist](recheck.md) requires a fresh authorized submission. No tool contacts sellers.

## Where to make a change

| Change | Entry point | Verify |
| --- | --- | --- |
| Tool, flag or schema | [Server](../src/pob2_mcp/server.py), feature registrar and [CLI](../src/pob2_mcp/__main__.py) | Check the default and optional catalogs, [tool reference](tools.md) and [argument examples](../src/pob2_mcp/guide_tools.py). |
| Build analysis or search | [Analysis](../src/pob2_mcp/analysis.py), [tree](../src/pob2_mcp/tree_search.py), [jewels](../src/pob2_mcp/jewels.py), [equipment](../src/pob2_mcp/gear_analysis.py) or [rotation](../src/pob2_mcp/rotation.py) | Compare a complete candidate on the original build and check warnings and coverage. |
| Native calculation or bridge | [Lua sources](../src/pob2_mcp/lua), worker order and runtime | Run the [stock PoB suite](../CONTRIBUTING.md#native-tests). Review compatibility and rollback for a bridge change. |
| Assistant workflow | [Skill and references](../skills/pob2-gear/SKILL.md), [progress checks](../src/pob2_mcp/workflow.py) | Run [guide coverage](../tests/test_workflow.py) and the [installed wheel check](../tests/test_onboarding.py). |

## Distribution contents

[pyproject.toml](../pyproject.toml) maps `src/pob2_mcp` to the Python package and `skills/pob2-gear` to `pob2_mcp/gear_guide`. Keep a single copy of each guide chapter. The wheel includes the Python code, the Lua modules and the bundled guide. The [source distribution](../MANIFEST.in) also contains the project documentation, tests, native fixture and package verification script. Users supply PoB2 separately.
