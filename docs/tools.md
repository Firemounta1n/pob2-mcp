# MCP tool reference

[Documentation](README.md) · [Client setup](setup.md) · [Engine limits](engine-coverage.md)

Each row gives a server command that exposes the tool. Keep your `--home` and `--builds` paths. Flags can also grant access to data in existing tools. Registration alone does not establish readiness or permission to act.

Use `tools/list` for the connected client's schemas and `pob_status` for `onboarding.availableTools`, `capabilities`, `issues` and `nextSteps`. For a single example, call `pob_guide` with `{"tool":"pob_optimize_links"}`. Replace the sample values with your chosen build and current revision.

## Read saved builds and compare changes

For a prepared attack use `build.combat.warcryMode="MAX"`. Use `"AVERAGE"` to check the native average calculation, which can change with cooldowns. Test `build.combat.deliriousPercentage` on 0, 20, 40, 60, 80 or 100 as a separate stress test. See the [mapping checks](../skills/pob2-gear/references/audit.md#mapping-and-delirium) before interpreting either setting.

| Tool | Server command | Purpose |
| --- | --- | --- |
| `pob_status` | `serve` | Check PoB and server versions, the bridge, permissions and [onboarding](setup.md#check-the-connection). |
| `pob_guide` | `serve` | Read a chapter, request one schema-tested example or check progress on a budget question. |
| `pob_audit` | `serve` | Verify [observed evidence](../skills/pob2-gear/references/audit.md) for a pinned review. A supplied reference runs all native Compare sections. |
| `pob_reoptimize` | `serve` | Automatically check the current or staged loadout with the same revision, equipment and goals. Use bounded batches for slow builds. |
| `pob_builds` | `serve` | List local builds and their SHA-256 digests. |
| `pob_snapshot` | `serve` | Read `hero`, `equipment`, `inventory`, `skills`, `passives`, `sets`, `configs` or `stats` from an explicit source. |
| `pob_nodes` | `serve` | Search the passive tree by name or ID. Inspect paths and jewel slots. |
| `pob_calculate` | `serve` | Evaluate a saved build with optional in-memory changes. |
| `pob_compare` | `serve` | Rank up to 32 independent alternatives by one numeric output. Baseline is index 0. |
| `pob_context` | `serve` | Verify source revision, configuration, selected effect, weapon set, mechanics, metrics and checks. |
| `pob_compare_builds` | `serve` | Import a second PoB2 build in memory and inspect seven sections of differences. |
| `pob_power_report` | `serve` | Rank paths or refunds by up to eight stats using the first for ordering. |
| `pob_test_changes` | `serve` | Check up to 16 independent bundles against one baseline, with constraint flags. |
| `pob_breakdown` | `serve` | List Calcs keys, then inspect formula lines, tabular entries and radii. |
| `pob_full_dps` | `serve` | Inspect contributions to PoB Full DPS, included groups and resource warnings. |
| `pob_modifier_sources` | `serve` | [Trace a native modifier](modifiers.md), conditions, limits, passive effects and isolated bonus probes. |
| `pob_weapon_sets` | `serve` | Check assigned weapon sets, equipped weapons and calculated skill eligibility. |
| `pob_support_gems` | `serve` | Rank support replacements for the selected effect with compatibility checks and cost changes. |
| `pob_anoints` | `serve` | Rank replacements of the current amulet anoint and return recipes. |
| `pob_runes` | `serve` | Replace one rune or soul core in a simulated equipped item and rank the results. |
| `pob_uniques` | `serve` | Preview default unique templates in one active slot. |
| `pob_analyze_gear` | `serve` | [Audit all gear](../skills/pob2-gear/references/equipment.md), compare free placements and individual modifiers, and draft searches offline. |
| `pob_optimize_links` | `serve` | Evaluate simultaneous replacements across the current support group, with optional locked sockets and cost or stat bounds. |
| `pob_optimize_tree` | `serve` | Shortlist common passive routes and recheck actual allocations and refunds across up to three setups. |
| `pob_optimize_weapon_tree` | `serve` | Jointly optimize the shared tree and all unlocked weapon pools, or replay a specific plan across them. |
| `pob_optimize_jewels` | `serve` | [Rank joint socket assignments](jewels.md) with equipped, inventory, explicit and cached jewels on one snapshot. |
| `pob_optimize_socket_paths` | `serve` | [Compare a new socket and jewel to a passive branch](socket_paths.md) at the same point budget. |
| `pob_plan_upgrades` | `serve` | Compare priced items and complete support alternatives within one budget across up to three setups. |
| `pob_optimize_budget` | `serve` | [Compare purchases and free changes](budget.md) by budget tier, including weapons, armour, gems, supports, passives and runes. |
| `pob_encounter` | `serve` | Estimate damage and flat resource costs over timed phases using explicit event counts and contact time on one snapshot. |
| `pob_simulate_rotation` | `serve` | Replay openers, charge gates, triggered hits, simultaneous effects and expiry chains. Compare costs, timings and seeded damage distributions across weapon trees or support swaps. |
| `pob_trade_catalog` | `serve` | Find local trade categories, modifier IDs, prefixes and ambiguities without a market request. |

## Read optional sources and profiles

A planner path must be absolute. `--live` also lets existing tools inspect the open editor. [Detached reports](analysis.md#detached-reports) on the open build need `--live --trade`.

| Tool | Server command | Purpose |
| --- | --- | --- |
| `pob_character` | `serve --character` | Inspect the [local character cache](analysis.md#character-cache-and-build-constraints) and simulate changes offline. |
| `pob_planners` | `serve --planner DIR` | List local game plans with digests, counts and manual set III hints. |
| `pob_compare_planner` | `serve --planner DIR` | Compare nodes or skills from a digest-pinned plan with a detached build. |
| `pob_config_analyze` | `serve --profiles` | Inspect native fields, conditions, thresholds and mechanic dependencies. |
| `pob_config_suggest` | `serve --profiles` | Suggest four scenarios and measure independent changes from the baseline. |
| `pob_config_compare` | `serve --profiles` | Compare the current setup and four [detached scenarios](combat.md#combat-configurations). |
| `pob_update_status` | `serve --check-updates` | Check official PoB release metadata and staged module replacements without installing anything. |

## Edit or save builds

Only enable [write access](setup.md#choose-the-access-level) when requested. `--access all` includes the edit permissions when Live is enabled. With `--profiles` it also enables `pob_config_apply`. The narrower `--profile-copies` mode saves only a separate profile file.

| Tool | Server command | Purpose |
| --- | --- | --- |
| `pob_save_copy` | `serve --access all` | Apply changes to a digest-checked source and write a new named XML file. |
| `pob_config_apply` | `serve --profiles --profile-copies` | Verify the four profiles and write a new XML copy. |
| `pob_preview` | `serve --live --access edit` | Create and change copies of the live sets. Visible in the editor until discarded or saved. |
| `pob_edit` | `serve --live --access edit` | Change the active live sets in memory. Confirm dependent changes after editing. |
| `pob_view` | `serve --live --access edit` | Select a PoB tab. |
| `pob_undo` | `serve --live --access edit` | Undo or redo an MCP edit in memory. Files stay unchanged. |
| `pob_open` | `serve --live --access all` | Open a saved build in a clean editor. Confirm the result with `pob_status`. |
| `pob_save` | `serve --live --access all` | Save the whole live build. A new copy is the default. Overwriting requires the current file digest. |

## Use PoB for trade and character refresh

[Connect the Trade bridge](trade.md#enable-trade) and check readiness first. Equipment plans require a verified live or matching cached character. Standalone pricing requires a league. Submit each authorized search once and keep its receipt.

| Tool | Server command | Purpose |
| --- | --- | --- |
| `pob_trade_weights` | `serve --live --trade` | Prepare Find Best filters using the build and context returned by `pob_context`. |
| `pob_trade_filters` | `serve --live --trade` | Prepare [explicit filters](trade.md#custom-trade-filters) for the selected equipment slots. |
| `pob_trade_search` | `serve --live --trade` | Submit an equipment plan once via PoB with the matching `context_id`. |
| `pob_trade_review` | `serve --live --trade` | Read the equipment receipt, re-rank cached offers or compare a pair under one budget. |
| `pob_optimize_trade` | `serve --live --trade` | Rank [cached equipment packages](trade.md#trade-packages) and optionally replay rotations. |
| `pob_trade_recheck` | `serve --live --trade` | [Recheck a shortlist](recheck.md). Prepare locally, submit once on request and poll with the original `check_id`. |
| `pob_trade_items` | `serve --live --trade` | Prepare a [standalone item search](trade.md#price-items-without-a-build) in an explicit league. |
| `pob_trade_items_search` | `serve --live --trade` | Submit a standalone plan once via PoB. |
| `pob_trade_items_review` | `serve --live --trade` | Poll a standalone receipt or sort its results, including by price per use. |
| `pob_character_refresh` | `serve --live --trade --character` | Ask PoB to refresh the matching character. This replaces the local cache. |
