# pob2-mcp

For a complete review, use the [evidence and replay workflow](skills/pob2-gear/references/audit.md). `pob_audit` identifies gaps from real results. `pob_reoptimize` repeats the selected searches on a detached loadout without submitting trade requests.

Ask your [MCP](https://modelcontextprotocol.io/) client to review a [Path of Building 2](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2) build using PoB's own calculations. Start with a saved build and compare passive paths, supports, jewels and equipment. PoB can stay closed.

[Documentation](docs/README.md) · [Tool reference](docs/tools.md) · [Upgrading](docs/upgrading.md) · [Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md)

> I have 20 div. What would help this character most against bosses without slowing down mapping? Check free changes first and leave my build untouched.

The [upgrade workflow](skills/pob2-gear/references/optimize.md) compares alternatives on the same character. A client can use the built-in guide even without a separate skill. Results cover the combinations tested. Check the reported limits and verify the full loadout before buying.

## Quick start

Use **64-bit Windows**, **Python 3.12+**, [uv](https://docs.astral.sh/uv/) and a trusted installation of PoB2 **0.28.1**, **0.27.0** or **0.26.0**. Replace the example path with the folder containing `Path of Building-PoE2.exe`.

```powershell
git clone https://github.com/nazarovsa/pob2-mcp.git
Set-Location pob2-mcp
uv tool install . --python 3.13
pob2-mcp setup --home "C:\Games\PoB2"
pob2-mcp doctor --home "C:\Games\PoB2"
```

Check `nativePlatform`, `buildsAvailable` and `testedVersions` in the report. Register the stdio entry printed by `setup` in your MCP client and reconnect. See [setup options](docs/setup.md#quick-start) for a wheel, a custom XML directory or a client that cannot find the executable.

### Set up with AI

Give your local assistant the [read-only setup prompt](docs/setup.md#set-up-with-ai). It covers installation, client configuration and a connection check.

### Check the connection

1. Call `pob_status`. Confirm the PoB version, `serverVersion` and `access="read-only"`. Review `onboarding.issues`.
2. Call `pob_builds` and choose a saved character. Confirm the source and revision before comparing changes.
3. Call `pob_guide` with `{"topic":"optimize"}` for a budget question. For one example, pass `{"tool":"pob_optimize_tree"}`. See the [complete guide](skills/pob2-gear/SKILL.md).

## Optional Live bridge

The default server reads saved XML and simulates changes offline. The [Live bridge](docs/live.md) can read unsaved edits. Installing it modifies `Modules/Main.lua` and keeps a backup. Close PoB before installing or removing it. [Editing and saving](docs/setup.md#choose-the-access-level) require separate access.

## Trade search through PoB

With [Live and Trade](docs/trade.md) enabled, PoB handles sign-in, searches and rate limits. You can [price an item without a build](docs/trade.md#price-items-without-a-build) or [compare equipment](docs/trade.md#search-for-equipment-upgrades) for the open character. The server cannot buy items or contact sellers.

Check [local data and scope](docs/live.md#local-data-and-scope) before sharing reports. Your MCP client may send build details to its model provider.

## Where to go next

- [Compare saved builds](docs/analysis.md), [check similar builds on poe.ninja](skills/pob2-gear/references/build-analysis.md) and [plan upgrades](docs/optimization.md).
- [Model combat](docs/combat.md) and understand [what the engine covers](docs/engine-coverage.md).
- [Check version migrations](docs/upgrading.md) for bridge changes, old trade clients and missing quest rewards.
- [Explore the architecture](docs/architecture.md) or [run the tests](CONTRIBUTING.md#run-the-tests).
