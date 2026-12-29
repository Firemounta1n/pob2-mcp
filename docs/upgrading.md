# Upgrade the server or PoB2

[Documentation](README.md) · [Changelog](../CHANGELOG.md) · [Clean setup](setup.md#quick-start)

## Choose the steps for your installation

| Current setup | What to do |
| --- | --- |
| Saved builds only | Update the server, run `doctor` and reconnect. No module installation is needed. |
| Live without Trade | Check the bridge state after updating. Enable [Live](live.md) only if you use it. |
| Trade on MCP 0.15.0 or earlier | Follow [Trade bridge](#trade-bridge) when upgrading to 0.18.0. |
| Trade on MCP 0.16.x or 0.17.x | Keep the current bridge. Update the server and reconnect. Check that `pob_status.audit.cursor` exists. A reconnect starts a new evidence window. |
| Equipment planner client written before MCP 0.14.0 | [Migrate the planner calls](#trade-client-migration) and regenerate plans. |
| Older saved builds opened in PoB2 0.27.0 or 0.28.1 | Check [campaign rewards](#campaign-rewards) before trusting totals. |

## Update the server

Save open work and stop the old MCP server. Close PoB2 before changing a bridge. Keep your existing client flags and any custom `--builds` path.

From a clean checkout on the branch you intend to use, run the following in PowerShell.

```powershell
git pull --ff-only
uv tool install . --python 3.13 --force
```

For a downloaded wheel, compare its SHA-256 with the corresponding line in the release's `SHA256SUMS.txt`. Replace the example filename with the exact wheel you verified. Use the wheel command instead of the checkout commands.

```powershell
Get-FileHash .\pob2_mcp-0.18.0-py3-none-any.whl -Algorithm SHA256
Get-Content .\SHA256SUMS.txt
```

After the hashes match, install the wheel.

```powershell
uv tool install --python 3.13 --force .\pob2_mcp-0.18.0-py3-none-any.whl
```

Run `pob2-mcp doctor --home "C:\Games\PoB2"` with your own folder. Check the bridge state and PoB version. Reconnect and verify `pob_status.serverVersion`, `access` and `onboarding.issues`. The guide ships with the wheel. If you also use a [client skill](setup.md#planning-a-build-transition), update the complete directory including its references.

## Trade bridge

Build-independent searches were introduced during 0.16.0. A 0.15.0 Trade installation needs an updated bridge even if it already supported equipment searches. With PoB and the old server stopped, update the package, then [install the Trade bridge](trade.md#enable-trade) and restart PoB. An unrecognized `Modules/Main.lua` needs manual review. Preserve the existing file and backup.

Check `live.maxTradePages` if a much older bridge rejects a search. Bridges from before configurable pagination accept `pages=2`. Use an up-to-date bridge for the current ten-page default.

## Trade client migration

Since 0.14.0, both search planners require `build` and `context_id`. Move the selection, profile and overrides inside `build`. Use the exact resolved build and rules from `pob_context`, restoring the same live token locally. Search requires the matching context ID alongside the plan ID. Resolve a fresh context and replan after a source or scenario change. A saved XML remains suitable for offline comparisons. The live market requires a verified live or character context. See the [trade examples](../skills/pob2-gear/references/trade.md) and [multi-goal budget](../skills/pob2-gear/references/budget.md).

## Campaign rewards

[PoB2 0.27.0](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/releases/tag/v0.27.0) moved campaign rewards to the passive tree. Check older builds for missing quest nodes before comparing stats. When the saved XML contains old quest settings and the active tree has no recognized quest nodes, saved calculations return `questWarning`. The server leaves the original XML alone.

Compare a copy, verify the chosen nodes in PoB and inspect unresolved rewards in [character imports](analysis.md#character-cache-and-build-constraints).

## Check for PoB updates

Add `--check-updates` to expose `pob_update_status`. Calling it contacts the official PoB2 GitHub repository for release metadata and the master manifest. It sends no build or character data. The local check reports staged operations affecting modified Main or TradeQuery modules. `sameVersionRepair` can explain an Update Ready prompt when the release number is unchanged. The tool never executes the plan or installs updates.

After a PoB update, check the installed version, original module and backup before enabling [bridge recovery](live.md#bridge-recovery).
