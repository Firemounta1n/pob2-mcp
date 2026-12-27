# pob2-mcp

A local [Model Context Protocol](https://modelcontextprotocol.io/) server for [Path of Building Community for Path of Exile 2](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2). Ask an MCP client to inspect a build, compare passive or equipment changes using PoB's own calculations, and save a separate variant.

**Target** · 64-bit Windows, Python 3.12+, installed or portable PoB2 **0.28.1**, **0.27.0** or **0.26.0**. You supply a trusted installation. Standalone calculations work offline. Optional [trade search](#trade-search-through-pob) uses your signed-in PoB session.

**Upgrading to [PoB2 0.27.0](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/releases/tag/v0.27.0)** moves campaign rewards to the passive tree. Check older builds for missing quest nodes before comparing stats. When the saved XML contains old quest settings and the active tree has no recognized quest nodes, saved calculations return `questWarning`. The server leaves the original XML alone.

[Set up with AI](#set-up-with-ai) · [Manual setup](#quick-start)

## Set up with AI

Paste this into a local AI assistant that can run PowerShell and configure MCP, such as Codex. Replace the example folder with the one containing `Path of Building-PoE2.exe`. If your assistant only supports chat, ask it to walk you through [Quick start](#quick-start) one step at a time.

```text
Set up https://github.com/nazarovsa/pob2-mcp for this MCP client on Windows.
My portable PoB2 folder is C:\Games\PoB2. I only want to read saved builds
and simulate changes. Leave PoB2 and my builds untouched.

1. Check the folder, Git and uv. Follow the repository's Quick start to
   install the server, run setup --home with my folder and run doctor.
   If I give a custom XML folder, pass --builds to setup, doctor and serve.
   Stop if the version is missing from testedVersions or nativePlatform is not true.
2. Register pob2 as a stdio server in this client's configuration format.
   Use the full path to pob2-mcp.exe and the argument list printed by setup.
   Preserve other entries.
   Do not run install-live or enable live access, trade or writing.
3. Tell me how to reconnect. If the tools are available, call pob_status
   first. Check onboarding, call pob_guide with topic "start", then pob_builds.
   Report the PoB version, serverVersion, access level, issues and build count.
```

After reconnecting, try *Check my [connection](#check-the-connection) and list my saved builds without changing anything.*

**Optional [Live and Trade](#trade-search-through-pob).** Close PoB2 first. This step modifies `Modules/Main.lua` and keeps a backup.

> Enable Live and Trade for the same PoB2 folder following the README. Keep build writes disabled. Walk me through restarting PoB2, signing in there, opening an imported build and reconnecting MCP. Verify readiness with `pob_status` without submitting a search.

## Quick start

Install from this repository with [uv](https://docs.astral.sh/uv/reference/cli/#uv-tool-install).

```powershell
git clone https://github.com/nazarovsa/pob2-mcp.git
cd pob2-mcp
uv tool install . --python 3.13
```

If you already have a trusted wheel, you can skip the clone and install the local file with `uv tool install "C:\Downloads\pob2_mcp-0.17.0-py3-none-any.whl" --python 3.13`. Use the actual path and filename.

Choose the directory containing the PoB2 executable. For a portable copy the default XML folder is `Builds` beside the executable. If `installed.cfg` exists the default is `Documents\Path of Building (PoE2)\Builds` under your home directory.

```powershell
pob2-mcp setup --home "C:\Games\PoB2"
pob2-mcp doctor --home "C:\Games\PoB2"
```

An explicit `--home` takes precedence over `POB2_HOME` and the location saved in `%LOCALAPPDATA%\pob2-mcp\home.txt`. Interactive `setup` offers candidate directories when neither `--home` nor `POB2_HOME` is set.

For redirected Documents or a custom XML folder, use the following commands instead. `setup` includes `--builds` in the printed arguments but saves only the PoB2 location. Keep both paths in your client configuration, including when you add optional flags later. Live open also checks the directory configured in PoB.

```powershell
pob2-mcp setup --home "C:\Games\PoB2" --builds "D:\My Builds"
pob2-mcp doctor --home "C:\Games\PoB2" --builds "D:\My Builds"
```

Check that `doctor` reports your XML folder in `builds`, `buildsAvailable=true`, `nativePlatform=true` and a PoB `version` listed in `testedVersions`. Register the printed stdio configuration in your MCP client and reconnect. The following example uses the custom folder. If the client cannot find the executable, use its absolute path from `Get-Command pob2-mcp`.

```json
{
  "mcpServers": {
    "pob2": {
      "command": "pob2-mcp",
      "args": ["serve", "--home", "C:\\Games\\PoB2", "--builds", "D:\\My Builds"]
    }
  }
}
```

### Check the connection

1. Call `pob_status` first. Compare `version` (PoB) and `serverVersion` (pob2-mcp) with the installations you chose. With the default connection, expect `access="read-only"` and `liveEnabled`, `tradeEnabled` and `writable` all `false`.
2. Read `onboarding.capabilities` and `onboarding.availableTools` for this connection. Check `onboarding.issues` and `onboarding.nextSteps` if a feature is unavailable. For detached calculations, check `reports.sources`. A live snapshot needs the Live bridge and `--live`. Live reports need the Trade bridge and `--live --trade`. Reading the guide and calculating reports never submit a market search.
3. Call `pob_guide` with `{"topic":"start"}` to read the [guide](#planning-a-build-transition) and see its topics. Clients with resource support can also read `pob2://guides/gear`. `onboarding.guide` provides the URI, topics and SHA-256 digest of the starting page.
4. Call `pob_builds`. If the list is empty, check for valid PoB2 XML files directly in the folder reported by `doctor`.

Only enable optional features on request. For example, try *For the saved build I choose, show the selected skill, active configuration and elemental resistances. Leave my files untouched.*

## Choose the access level

Set `--access` in the MCP connection's `args`. Each connection gets its own tool catalog. For example, with the [Live bridge](#optional-live-bridge) installed, this Codex entry allows editing the current build in memory.

```toml
[mcp_servers.pob2_portable]
command = 'C:\Tools\pob2-mcp.exe'
args = ['serve', '--home', 'C:\Games\PoB2', '--live', '--access', 'edit']
```

| Build access | Tools available with `--live` |
| --- | --- |
| `read-only` (default) | Inspect saved and open builds, simulate changes and compare variants. |
| `edit` | Also use `pob_preview`, `pob_edit`, `pob_view` and `pob_undo`. Changes stay in PoB until you save them yourself. Requires `--live`. |
| `all` | Also use `pob_open`, `pob_save` and `pob_save_copy`. With `--profiles`, also use `pob_config_apply`. |

Reconnect the MCP client after changing the arguments. Check `pob_status.access`, `liveEditable` and `saveEnabled` and confirm the bridge responds under `live`. Changing access alone requires no bridge reinstall or PoB restart. The client cannot change access through a tool call.

`--allow-write` remains an alias for `--access all`. Use only one. The legacy `--profile-copies` permission works without an explicit mode and reports `access="profile-copies"`. It conflicts with explicit `read-only` and `edit`. Build access leaves optional features such as trade searches, character cache refresh and bridge recovery under their own flags.

| Server arguments | Capabilities |
| --- | --- |
| `serve` | Read saved builds, simulate changes, rank alternatives. PoB2 can stay closed. |
| `serve --access all` | Also save a new XML copy of a simulated variant. Existing files are protected. |
| `serve --live` | Also inspect the currently open build including unsaved edits. Requires the bridge below. |
| `serve --live --trade --access all` | Edit and save builds in PoB2 with trade search enabled. |
| `serve --live --trade` | [Price individual items](#price-items-without-a-build) or search and simulate equipment upgrades through PoB. Build edits stay disabled. |
| `serve --character` | Inspect and simulate the last character cached by PoB. No account request. |
| `serve --profiles` | Inspect, suggest and compare combat configurations in an isolated worker. |
| `serve --planner "C:\Games\BuildPlanner"` | Allow read-only comparisons against local game planner files in one absolute directory. |
| `serve --profiles --profile-copies` | Also save verified profiles to a new XML. Existing builds and the editor remain untouched. |
| `serve --live --trade --character` | Also refresh that character through PoB and use the cache as a trade baseline. |
| `serve --check-updates` | Enable a manual version check against the official GitHub release and master manifest. |

Write tools are absent from the default catalog. Enable them only for a trusted client. Use your client's approval controls for individual changes.

### Standalone

The server reads XML metadata directly and runs the installed Lua engine in a child process for calculations. It stubs rendering and input. No changes to the installation are needed for Standalone. Supply names from `pob_builds` without extensions. Only XML files directly in the selected directory are listed.

| Tool | Purpose |
| --- | --- |
| `pob_status` | Check PoB and server versions, the bridge, permissions and [onboarding](#check-the-connection). |
| `pob_guide` | Read a guide topic and discover the other topics. Starts with `start` by default. |
| `pob_context` | Verify source revision, configuration, selected effect, weapon set, mechanics, metrics and checks. |
| `pob_trade_catalog` | Find local trade categories, modifier IDs, prefixes and ambiguities without a market request. |
| `pob_builds` | List local builds and their SHA-256 digests. |
| `pob_snapshot` | Read `hero`, `equipment`, `inventory`, `skills`, `passives`, `sets`, `configs` or `stats` from an explicit source. |
| `pob_nodes` | Search the passive tree by name or ID. Inspect paths and jewel slots. |
| `pob_calculate` | Evaluate a saved build with optional in-memory changes. |
| `pob_compare` | Rank up to 32 independent alternatives by one numeric output. Baseline is index 0. |
| `pob_power_report` | Rank paths or refunds by up to eight stats using the first for ordering. |
| `pob_compare_builds` | Import a second PoB2 build in memory and inspect seven sections of differences. |
| `pob_breakdown` | List Calcs keys, then inspect formula lines, tabular entries and radii. |
| `pob_modifier_sources` | [Trace a native modifier](docs/modifiers.md), conditions, limits, passive effects and isolated bonus probes. |
| `pob_optimize_jewels` | [Rank joint socket assignments](docs/jewels.md) with equipped, inventory, explicit and cached jewels on one snapshot. |
| `pob_optimize_socket_paths` | [Compare a new socket and jewel to a passive branch](docs/socket_paths.md) at the same point budget. |
| `pob_analyze_gear` | [Audit all gear](skills/pob2-gear/references/equipment.md), compare free placements and individual modifiers, and draft searches offline. |
| `pob_optimize_budget` | [Compare purchases and free changes](docs/budget.md) by budget tier, including weapons, armour, gems, supports, passives and runes. |
| `pob_trade_recheck` | [Check a shortlist](docs/recheck.md) against new native trade results. Prepare locally, explicitly submit once and poll the receipt. |
| `pob_weapon_sets` | Check assigned weapon sets, equipped weapons and calculated skill eligibility. |
| `pob_anoints` | Rank replacements of the current amulet anoint and return recipes. |
| `pob_test_changes` | Check up to 16 independent bundles against one baseline, with constraint flags. |
| `pob_support_gems` | Rank support replacements for the selected effect with compatibility checks and cost changes. |
| `pob_optimize_links` | Evaluate simultaneous replacements across the current support group, with optional locked sockets and cost or stat bounds. |
| `pob_optimize_tree` | Shortlist common passive routes and recheck actual allocations and refunds across up to three setups. |
| `pob_optimize_weapon_tree` | Jointly optimize the shared tree and all unlocked weapon pools, or replay a specific plan across them. |
| `pob_plan_upgrades` | Compare priced items and complete support alternatives within one budget across up to three setups. |
| `pob_encounter` | Estimate damage and flat resource costs over timed phases using explicit event counts and contact time on one snapshot. |
| `pob_simulate_rotation` | Replay openers, charge gates, triggered hits, simultaneous effects and expiry chains. Compare costs, timings and seeded damage distributions across weapon trees or support swaps. |
| `pob_runes` | Replace one rune or soul core in a simulated equipped item and rank the results. |
| `pob_full_dps` | Inspect contributions to PoB Full DPS, included groups and resource warnings. |
| `pob_uniques` | Preview default unique templates in one active slot. |
| `pob_planners` | With `--planner`, list game plans with digests, counts and manual set III hints. |
| `pob_compare_planner` | With `--planner`, compare a digest-pinned plan to a detached build by nodes, skills or overview. |
| `pob_save_copy` | Apply changes to a digest-checked source and write a new named XML file. |

For example, pass these arguments to `pob_compare` after replacing the example name. Read `stats` first to choose a metric available for the selected skill.

```json
{
  "name": "Example",
  "metric": "AverageDamage",
  "variants": [
    [{"op": "config", "values": {"conditionEnemyShocked": false}}],
    [{"op": "config", "values": {"conditionEnemyShocked": true}}]
  ]
}
```

These scenarios model two assumptions. Check whether the character can inflict shock and sustain it. Damage may describe only one skill part. Inspect resource reservations, attributes and passive point costs before relying on a ranking.

### Detached reports

Check `pob_status.reports` first. All calculation reports use the same `build` selector. The default installation can read saved builds. A character cache requires `--character`, a matching `sha256` and a group or skill. A live build requires `--live --trade` and the latest token. This uses the existing export bridge without a market request. Calculations run in a separate worker, even for an open build. Reports never save, patch PoB or select a GUI tab.

Start with `pob_compare_builds` and check both selections and the active configurations. A target takes a saved name or the complete PoB2 clipboard code in `code`. The latter is decoded locally with a 16 MiB XML limit. A target may also specify `sha256`, `skill` or `group`. No URL, archive or game planner file is fetched or interpreted as a complete PoB build.

```json
{
  "build": {"source":"saved", "name":"Current"},
  "target": {"name":"Reference"},
  "section":"nodes",
  "metric":"TotalDPS"
}
```

- `overview` reports raw differences between independent setups. Check `config`, custom modifier warnings and skill parts before drawing conclusions. Numeric gaps have different units.
- `items` and `jewels` try same-slot replacements. Missing slots and inactive weapon sets can prevent an estimate. A replacement still needs a requirements check.
- `nodes`, `skills`, `supports` and `config` use [CompareTab](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/dev/src/Classes/CompareTab.lua) for independent estimates. Nodes exclude travel. A new group is considered alongside existing groups. A support may be appended without removing another one. Missing deltas are unscored. Never add independent effects together.

Use `pob_power_report` to recheck a whole route with the [Tree calculator](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/dev/src/Classes/CalcsTab.lua).

```json
{
  "build": {"source":"saved", "name":"Current", "group":1},
  "metrics":["TotalDPS","AverageDamage","TotalEHP","PhysicalMaximumHitTaken"],
  "distance":3, "scope":"common", "mode":"unallocated", "sort":"per_point"
}
```

Choose numeric metrics from the selected skill. `single` is the effect of the node alone and `delta` includes the path. Positive values are gains after the action, including in `allocated` refund mode. Scope `active` also admits specialized paths for the active weapon. Refund estimates exclude mixed point pools and socket dependencies. Check choice nodes separately. Use an English name fragment or numeric ID in `query` to narrow the scan. Pagination applies after ranking. Check `truncated`, `skipped`, selection and warnings before recommending a result.

Run `pob_test_changes` with that same build, a `metrics` list and a `variants` array of action arrays. Each starts from the original build. Check `allocated`, `refunded`, their set numbers, `missing`, attribute and resource flags, and point budgets. This is especially important when PoB automatically adds travel or removes dependent nodes. Use separate calls for mapping and boss conditions.

The optional build overrides `config`, `weapon_set`, `stat_set` and `part` use one-based selections. Inspect `pob_weapon_sets` before selecting a weapon. An explicit `weapon_set` fails if PoB switches away from it. For a hypothetical shared loadout only, `"weapon_set":2, "assume_weapons_from":1, "group_sets":{"8":[2]}` simulates the first set in the empty second set and assigns group 8 to II only. Results echo these assumptions. Nothing is inferred about the player's actual hotkeys. Inspect `pob_breakdown` with no key first, then pass an exact key such as `Life`. The Calcs tab can have a different buff mode from MAIN.

For `pob_anoints`, the baseline includes the current enchant. The preview replaces the first anoint. Check skipped names, recipes, crafting restrictions and prices separately. Some older PoB releases lack individual report APIs. In that case the server returns an explicit unavailable error.

### Combat windows in 0.7.0

Detached reports accept a `combat` object inside each `build`. This includes the selectors in link search, tree search, priced upgrades and encounters. It is separate from configuration profile assumptions and trade overrides. The worker selects the config, weapon set and skill first, then checks the inputs against PoB. Each variant keeps the same conditions. Removing a support removes its modifiers even when its condition stays true. Neither the saved XML nor the open editor is updated.

Use native boolean combat checks or bounded integer counters, up to 24 inputs. `enemyDistance` uses PoB units (10 per metre). The worker accepts `momentumDamage` for a skill with Momentum even when its checkbox is hidden. Only include conditions established for the chosen setup. Inspect `selection.combat` and avoid manually multiplying the resulting damage.

### Moving to 0.17.0

Reconnect after updating the server and use `pob_guide(topic="equipment")`. This upgrade adds detached calculations and leaves the 0.16.0 live bridge unchanged. Follow the previous bridge migration below if upgrading from an earlier version.

Start with `pob_analyze_gear` on the same `goals` as the budget report. Review the active item set, free placements, affix controls and search directions. These local plans make no trade requests. Use `after_equipping` for items already acquired since the last import. For gear, `pob_optimize_budget` includes owned ring placements by default. Inspect `current.best.gainVsFreePercent` per goal, `coverage.slots` and `truncated` before using any candidate. Locked positions, missing prices and unsupported modifiers require separate checks.

### Moving to 0.16.0

You can now [price items without a build](#price-items-without-a-build), including tablets with a minimum number of uses. The three new tools require `--live --trade`. Existing equipment searches keep their build and context checks.

To upgrade, save any open work, close PoB2 and stop the server. [Update the server and reinstall the Trade bridge](#trade-search-through-pob) with `pob2-mcp install-live --trade` even if you already had Trade enabled. Restart PoB2 and reconnect your MCP client. PoB2 loads the new Lua code at startup.

### Moving to 0.15.0

A player can start with one sentence, for example *I play this character, have 20 div, should I change gear, gems or passives?* The [upgrade workflow](skills/pob2-gear/references/optimize.md) covers a saved build without any optional access. The same flow supports a matching live hero or cache. Live market submissions still require explicit search permission. No separate skill installation is necessary.

- After `pob_status` call `pob_guide(topic="optimize")`. For one exact example use `pob_guide(tool="pob_optimize_links")`. Every command, including optional actions, has a schema-tested template and result guidance. Registration, readiness and permission are separate.
- `pob_context` exposes passive point estimates where available. Treat projected points and zero checked combinations as unresolved. Read the [budget decision](skills/pob2-gear/references/budget.md) before ranking purchases.
- Re-optimize after proposed equipment via the optional [after_equipping parameter](skills/pob2-gear/references/second-pass.md) without a save or a live edit. Compare the entire package on the original. Use the [player answer and progress check](skills/pob2-gear/references/player-answer.md) to identify missing work and explain the result.
- Reinstall the updated server and reconnect. No new bridge or permissions are required for these additions.

### Moving to 0.14.0

Check `pob_status.onboarding` and call `pob_guide` for the relevant workflow. The 0.14.0 skill covered ten topics, including runnable argument shapes with illustrative values. Use `pob_context` before comparing changes. Its suggestions use the selected native effect. If damage comes from another effect, verify the payload and count before interpreting Full DPS.

**Breaking trade API change.** Both search planners now require `build` and `context_id`. Move the selection, profile and overrides inside `build`. Use the exact resolved build and rules from `pob_context`, restoring the same live token locally. Search requires the matching context ID alongside the plan ID. Resolve a fresh context and replan after a source or scenario change. A saved XML remains suitable for offline comparisons. The live market requires a verified live or character context. See the [trade examples](skills/pob2-gear/references/trade.md) and [multi-goal budget](skills/pob2-gear/references/budget.md).

### From burst timing to a purchase decision in 0.13.0

1. Compare complete activations, prorated damage and modeled strikes in `pob_simulate_rotation`. Inspect the strike sources and the moments where the choice changes.
2. Compare a new socket plus its jewel against ordinary passives with `pob_optimize_socket_paths`. Confirm the points available in game before using a projection.
3. Give `pob_optimize_budget` completed gear searches and priced alternatives. Check the best free option, achievable upgrades and the next savings threshold. This screen uses static metrics. Replay gear finalists with `pob_optimize_trade` and the same rotation before relying on short bursts.
4. After confirming the player's search request and budget, use `pob_trade_recheck` to reprice the shortlist. Missing listings remain unconfirmed. Verify availability and the full cost again before buying. No tool makes purchases.

### Trade, jewels and modifier sources in 0.12.0

1. Use [modifier sources](docs/modifiers.md) to identify the relevant native modifiers, applicability and remaining headroom. Check individual global probes in each skill and configuration. Verify actual gear separately.
2. Use [jewel optimization](docs/jewels.md) to compare free rearrangements and priced jewels across the allocated sockets. Check locked nodes, search coverage, goals and verified placements.
3. Use `pob_optimize_trade` with the optional `rotation` argument to replay eligible packages. This preserves static constraints and tests complete equipment on the same frozen build. Read the [trade rotation example](#trade-rotation-replay) before using its scores.

### Secondary effects in 0.11.0

`pob_simulate_rotation` accepts optional `triggers` alongside the original actions and rotations. All builds use the same event clock. PoB supplies the selected skill's stats and costs. The caller supplies event timing and conditions. Do not infer a heavy stun per hit, an actual kill rate, or an impact on the chosen enemy from a visible trigger.

The native regression fixture links Despair and [Imminent Doom](https://poe2db.tw/us/Imminent_Doom) in group 1. This example **assumes** the curse gets removed 0.25 seconds after casting. A cast alone cannot establish removal. Both skills share the group. Select the actual effect by its exact name.

```json
{
  "seconds": 2,
  "actions": {
    "cast": {"mode":"utility","build":{"name":"Example","source":"saved","config":2,"group":1,"skill":"Despair"}},
    "blast": {"mode":"hit","secondary":true,"free":true,
              "build":{"name":"Example","source":"saved","config":2,"group":1,"skill":"Doom Blast"}}
  },
  "rotations": [{"name":"One removal","opening":["cast"]}],
  "triggers": {"doom":{"event":"finish","source":"cast","delay":0.25,"effect":"blast"}}
}
```

| Event | Required input | Timing |
| --- | --- | --- |
| `finish` | `source` | Once after a completed manual action and its grants |
| `during` | `source`, `attempts` | Equally spaced opportunities during a paid manual use. Last one at its completion, before completion grants. A partial use can trigger. |
| `tick` | `source`, `interval` | One stream per active persistent instance, starting one interval after creation and strictly before expiry |
| `expire` | `source` | Once on natural expiry, including any extension. Refresh and eviction cancel pending ticks and expiry. |
| `at` | `times` | Chronological seconds from the beginning, independent of the player's animation. Use for measured or hypothetical encounter events. |

Rules target an `effect` declared with `secondary:true`. A rule can also grant counters via `gain`, grant flat `life_gain` or `mana_gain`, or extend a running primary. Example fragments for a build with three such actions follow. The fraction and limits here are illustrative.

```json
{
  "spawn":{"event":"at","times":[3,3.8,5.5],"effect":"satellite",
           "extend":{"target":"aura","fraction":0.2,"max_extra":1}},
  "ground":{"event":"expire","source":"satellite","effect":"pool"},
  "pulse":{"event":"tick","source":"aura","interval":0.15,
           "requires":{"buff":1},"chance":0.5,"cooldown":0.1,"effect":"bolt"}
}
```

- Each opportunity checks `while_active` and counter thresholds in `requires`, rule cooldown, then `every` and `chance`. Winning the roll starts the rule cooldown. At `delay` seconds later the effect selects its own condition, checks its own cooldown and pays once. A failed payment blocks the proc and all grants. No automatic retries. Source cooldowns, action time and recovery continue. A secondary never switches the active weapon. Its selected build is an explicit snapshot.
- Secondary player skills must be triggered or triggerable in PoB. A triggerable flag alone requires external evidence. Missing cost fields require an explicit `free:true` assumption. A reported positive cost cannot be waived. Unsupported proxies and recursive chains are rejected. See [PoB trigger handling](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/dev/src/Modules/CalcTriggers.lua).
- A secondary `hit` adds AverageDamage once. Secondary `dps` requires a single independently ticking instance with TotalDPS consistent with AverageDamage × HitSpeed. Secondary `dot` uses TotalDotInstance. Never multiply a proc by the native trigger rate as well. Use `max_active` for overlapping instances (1–16, default 1, oldest replaced). `contact` scales continuous damage only. Set tick eligibility separately. `extend.fraction` and `max_extra` are fractions of the original duration. A missing or expired target cannot be revived.
- Supply `seed` and `trials` for reproducible time and damage comparisons. The first seeded timeline is returned alongside `distribution` for repeated trials, including mean per-action contributions, status counts and empirical percentiles. Use `deltaMeanDamage` across alternatives. Inspect `procs`, `triggered`, `peakActive`, `instanceSeconds`, `remainingEffects` and `extendedSeconds`. The latter includes extension beyond the window. Trials represent supplied chances only. Stun thresholds, real event frequency, movement, stored uses, target overlap and leech are not inferred.
- Limits per call are 12 trigger rules, 128 trials, 512 total script executions across comparisons and 120,000 queued events, with at most 12,000 per execution. Overflow fails explicitly. Only timeline display can be truncated.

### Rotation simulator in 0.10.0

Use `pob_simulate_rotation` when you know the intended buttons and want to compute the number of activations that fit. Use `pob_encounter` for pre-counted events. Both use a frozen PoB snapshot. The simulator never sends inputs to the game or changes the build.

The following illustrative setup assumes a successful setup hit grants three removable Frenzy Charges and that the second group has a native three-charge burst. Replace group numbers and conditions with those of the selected build. All actions require one source revision and encounter configuration.

```json
{
  "seconds": 8, "checkpoints": [3,5,8], "swap_seconds": 0.1,
  "actions": {
    "setup": {
      "build":{"source":"saved","name":"Example","group":1,"weapon_set":2},
      "mode":"utility", "gain":{"FrenzyCharges":3}
    },
    "strike": {
      "build":{"source":"saved","name":"Example","group":2,"weapon_set":1,
               "combat":{"useFrenzyCharges":true,"overrideFrenzyCharges":3}},
      "mode":"burst"
    }
  },
  "rotations":[
    {"name":"Empty start","loop":["setup","strike"]},
    {"name":"Prepared","initial":{"FrenzyCharges":3},"opening":["strike"],"loop":["setup","strike"]}
  ]
}
```

**Clock and activation rules**

- An optional `opening` plays once, followed by `loop` until the window ends. Use a key, `{"wait":0.2}` or `{"action":"strike","on_block":"skip"}` in either. The default `wait` policy waits for cooldown or pool recovery and stops at an unsatisfied counter. `stop` stops immediately and `skip` moves on. An all-skipped loop stalls. No first-use swap. Later set changes take the supplied `swap_seconds`, default zero. No animation cancels or stored cooldown uses.
- A skill pays flat Life and Mana upfront. Recovery uses a single signed PoB rate throughout the action and until the next starts. Starting pools default to the first setup's unreserved caps. Scripts can set `life` and `mana`. Cap changes may discard excess resources. Incoming damage, leech and automatic on-hit recovery are outside this model. Supply measured `life_gain` or `mana_gain` per completed action if appropriate. Review additional costs in warnings.
- Timing uses the [PoB offence output](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/dev/src/Modules/CalcOffence.lua). Review `timeSource`. The duration of a complete burst is estimated from AverageBurstDamage divided by TotalDPS. WarcryCastTime takes precedence over a cooldown-limited Time. Supply measured `use_time` or `cooldown` where needed. Each `hit` counts one AverageDamage, `burst` one complete AverageBurstDamage and `utility` no damage. All pay once, even if cut short. The separate `linearBurstEstimate` prorates unfinished bursts as a sensitivity check only.
- `strikeDamage` credits the modeled strikes that have landed by each checkpoint. The [native skill model](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/dev/src/Data/Skills/act_str.lua#L24753-L24760) can supply a windup, attack speed and damage ramp. Simultaneous hits share one timestamp. Their combined damage is already included. Review `strikeSource` and `strikeWeightSource`. Equal spacing is an approximation. Unknown counts credit complete bursts only. Use `strike_times` as increasing fractions of an activation and optional `strike_weights` to test measured schedules.
- `dps` starts a persistent effect on completion using TotalDPS, native Duration or a supplied `duration`, and `contact` between 0 and 1 (default 1). The effect keeps its activation snapshot. Recasting the same socket group replaces the effect. Separate groups can overlap. Do not mix in Full DPS or count the same damage twice.

**Resources and buffs**

- Counters start empty unless supplied in `initial`. `requires` checks a minimum, `spend` consumes upfront and `gain` grants on completion. Declare custom `pools` such as `{"Empowered":{"cap":3,"duration":8}}`. The entire stack expires together and refreshes on gain. Explicit gains assume a successful event. PoB's `facts.produces` alone never credits a resource.
- Required consuming charge skills pay the selected snapshot's removable count. A different actual count blocks that snapshot. For different charge counts precompute conditional cases with matching `useFrenzyCharges` and `overrideFrenzyCharges` (or Power or Endurance). Use higher thresholds first. The cap excludes minimum charges. A varying removable cap requires separate runs.
- Native [Glory](https://poe2db.tw/us/Glory) gates use the base skill even for a secondary damage stat set. For example group 8 uses `Glory8`. Gains must be supplied separately for each skill. One gain per completion, at least 0.5 seconds apart per pool. Decay begins 15 seconds after the last gain at two points per second. A non-banner active interval blocks further gains for that skill when duration is known.
- Each ability can have ordered `conditions` such as `[{"when":{"Empowered":1},"combat":{"conditionEmpowered":true},"spend":{"Empowered":1}}]`. Set the base combat input to false. The first matching threshold selects a recalculated setup and can spend additional counters. `disabled_groups` suppresses other skill groups on the detached copy. A matching case can replace this list with `[]`. PoB flags outside these rules stay fixed. A timer or named counter by itself grants no damage.

**Comparisons and diagnostics**

Pass `alternatives` such as `[{"name":"Tree","tree_plan":<plan>},{"name":"Links","supports":[{"group":2,"gem":3,"name":"Rapid Casting II"}]}]`, replacing the placeholder with a verified plan from `pob_optimize_weapon_tree`. Use supported socket names for the actual skill. Each alternative independently replays the original schedules. Check tree point warnings, setup changes, `status`, `blocked`, `started`, `completed`, `firstCompletion`, `resources`, `checkpoints` and `timeline` before using damage deltas. A blocked or life-depleted run can still contain damage. Damage per second uses the entire requested window.

Limits are 12 actions, four scripts, two alternatives, 30 distinct native calculations including alternatives, 600 seconds and 1,500 steps per script. Timeline truncation only limits displayed events. A missing calculation or timeout fails the comparison. Treat results as conditional until event timing and availability have been checked in play.

### Example for pob_encounter

Suppose a skill delivers one complete series in the opening two seconds. A second skill stays on the target for three of the next five seconds. The following example assumes that group 1 has Momentum and a multi-hit burst. Substitute the actual groups and configurations.

```json
{
  "evidence": "assumed",
  "phases": [
    {"name": "Opening", "seconds": 2, "actions": [
      {"build": {"source": "saved", "name": "Example", "group": 1, "combat": {"momentumDamage": true}},
       "mode": "burst", "events": 1, "paid_uses": 1}
    ]},
    {"name": "Sustain", "seconds": 5, "actions": [
      {"build": {"source": "saved", "name": "Example", "group": 2},
       "mode": "dps", "active_seconds": 3, "paid_uses": 1}
    ]}
  ]
}
```

Phases are consecutive and include downtime. Use separate phases when buffs change. Actions in the same phase share an enemy configuration and can overlap. Use each socket group once per phase. All actions require the same build and revision. The worker reloads its snapshot for each distinct setup. Limits are eight phases, six actions per phase, sixteen total actions and one hour.

| Mode | User-supplied quantity | Native basis |
| --- | --- | --- |
| `hit` | `events` counts hit attempts | `AverageDamage` already accounts for hit chance |
| `burst` | `events` counts completed series | `AverageBurstDamage` includes the average repeated hits |
| `dps` | `active_seconds` counts time on target | `TotalDPS` for one selected effect |
| `utility` | Only `paid_uses` | No damage contribution |

Use `paid_uses` for the number of upfront payments in each phase, including zero for an effect already running. The report applies flat Life and Mana costs once per payment. It takes the phase recovery rate from `recovery_from` (one-based, default 1), preferring NetRegen to RegenRecovery. Missing values remain unknown. `extraRecoveryPerSecond` describes the average uncovered cost under these assumptions. Review costs and timings separately for channelled, percentage and other resources. The estimate omits pool caps, incoming hits, additional on-hit and leech recovery, and charge generation. It cannot certify sustain or cooldown feasibility. Use `observed` only for counts and timing obtained from play.

### Optimization in 0.6.0

These three read-only reports use the same local PoB engine. No prices are fetched and no changes are saved. The reports assume the selected combat configuration. Keep map and boss conditions separate and check resource sustain, activation requirements and trigger rates in game.

**Whole support groups.** For `pob_optimize_links` the first metric is maximized. Omit `sockets` to try all enabled socketed supports. Provide a list of replaceable gem positions to lock everything else. The main gem is position 1. Existing gem instances retain levels and quality. New supports use the PoB default level and zero quality.

```json
{"build":{"source":"saved","name":"Example","group":1},"metrics":["TotalDPS","TotalEHP"],"sockets":[2,3],"candidates":["Rapid Casting I","Rapid Casting II","Controlled Destruction","Pierce II"],"minimum":{"TotalEHP":500},"maximum":{"ManaCost":50}}
```

- In specified mode, give up to 32 exact English names. The pool also contains the existing supports. The calculator chooses which positions to replace and which new gems to insert. One ordering is tested per distinct combination. `exhaustive` only refers to this pool, the chosen sockets and `max_changes`. The current setup appears separately in `baseline`.
- In automatic mode omit `candidates`. The first pass tries each candidate in a single position, preferring a matching family. A second pass recomputes combinations of the shortlisted gems. A gem that only works after another swap may be missed. Repeat with explicit candidates for those interactions. `exclude` only blocks new gems.
- The default protects area radius, duration and cooldown. Use `allow_tradeoffs=true` to inspect sacrifices. Bounds can refer to metrics or reported costs. A call stops after `max_trials` (default 1500, maximum 3000) or its time allowance. Inspect `screenedOut`, `shortlist`, `checked`, `planned`, `exclusions`, `truncated` and `improved`. Replay the returned `changes` together in a single `pob_test_changes` variant.

**Common passive points.** With `pob_optimize_tree`, pass 0–3 available `points` and a `max_refund` of 0–3. One common route up to three points long is tested per proposed change. Both budgets cannot be zero. This example spends one assumed free point and allows one refund.

```json
{"build":{"source":"saved","name":"Example","group":1},"points":1,"max_refund":1,"metric":"TotalDPS","additional":[{"build":{"source":"saved","name":"Example","group":2,"config":2},"metric":"AverageHit","weight":2}],"protect":[1234],"rules":{"minimums":{"Life":1000}}}
```

Identify essential nodes with `protect`. The search excludes choices, sockets, keystones and specialized paths. Power Report estimates select up to 12 packages. Each proposal is replayed in every setup on one frozen snapshot. Read actual point changes, per-goal deltas, warnings and rejected counts. A weighted gain can hide a loss on one setup. Verify free points and existing overspend warnings before changing the tree.

**Shared and specialized routes in 0.9.0.** Use `pob_weapon_sets` first. Choose one meaningful skill, stat and configuration per unlocked set. Use `pob_power_report` with `scope="weapon"` to inspect paths for just that set, including specialized branches starting at shared nodes. Use `pob_optimize_weapon_tree` for combined swaps. This illustrative setup prioritizes clearing, then boss damage, then the speed of a utility attack.

```json
{
  "goals": [
    {"build":{"source":"saved","name":"Example","weapon_set":1,"group":1,"config":2},"metric":"AverageHit","weight":2},
    {"build":{"source":"saved","name":"Example","weapon_set":2,"group":2,"config":1},"metric":"TotalDPS","weight":3},
    {"build":{"source":"saved","name":"Example","weapon_set":3,"group":3,"config":1},"metric":"Speed","weight":1}
  ],
  "points":0, "distance":3, "max_refund":2, "protect":[1234], "candidates":8
}
```

- Omit the third goal on a two-set character. Use the same source revision throughout. Borrowing weapons and changing group assignments are explicit simulations. The engine needs native weapon-set paths, tested on PoB 0.28.1. Results reflect the selected skill and conditions in each set.
- Pool 0 is shared. Total cost is shared points plus the largest paid weapon pool. For example, 90 shared and 27/30/30 weapon points cost 120. Adding three points to I costs zero additional total points. `budget.native` retains [PoB counters](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/dev/src/Classes/PassiveSpec.lua) including free weapon masteries. `budget.bySet` excludes nodes that never contributed to ordinary point expenditure. `roomAtCurrentCost` is conditional on the loaded tree being legal.
- `points` allows 0–3 additional confirmed points of total spend. `budget.limit` estimates available points from level, act milestones and ExtraPoints. Check quest completion. Only use `bonus_points` for verified earned points missing from this estimate. It adjusts the ceiling and grants no automatic spend. Already over budget? The search permits cost-neutral changes for review and cannot increase the gap.
- `distance` (1–3) and `max_refund` (0–3) apply separately to pool 0 and each set. `lock_common` leaves pool 0 alone. Protect enabling passives by ID. Automatic search mixes local paths, pairs of branches and refunds. It excludes sockets, ascendancies, choices, keystones and grants. Shortlisting is heuristic. The server runs up to three isolated workers in parallel and reloads the same XML for every finalist in every set. An incomplete replay returns no ranking.
- Read `goals[].coverage`, `verified`, `rejected`, `rows`, `review` and `noRefund`. Each plan stands on its own. Score is the weighted mean of percentage changes. Each goal accepts `rules` and `max_loss_percent`. Default review flags include unconfirmed points, any goal or EHP loss, lower maximum charges, shorter duration, smaller radius and longer cooldown. `max_ehp_loss_percent` defaults to zero. Review conditional mechanics, charge generation and attributes. An exact route still depends on the assumptions used.
- Replay by passing returned `plan` objects in `plans` to this same tool, with the original goals and bounds. Each plan contains `refund` (all IDs including dependents) and `add` (ordered `{"id":123,"set":2}` steps). A transfer explicitly refunds and re-adds a branch in its new pool. `allocated[].from` identifies the linked anchor PoB used. Replay also reports neutral or negative results. No live editing or planner writes.

**Priced packages.** With `pob_plan_upgrades`, use one to three `goals` referring to the same saved build, cached character or live token. Vary groups, stat sets, configurations and weights. Supply one option per listing or whole set of support changes, priced in one currency. This illustrative price is arbitrary.

```json
{"goals":[{"build":{"source":"saved","name":"Example","group":1},"metric":"TotalDPS"}],"budget":5,"currency":"div","options":[{"key":"support-A","cost":1,"changes":[{"op":"skill","group":1,"gem":2,"name":"Rapid Casting II"}]}]}
```

Use the complete item text or an inventory ID for an equip change. Take a support alternative directly from a verified `pob_optimize_links` row. Include a goal for every changed support group. Reusing an option key fails validation. Alternatives aimed at the same slot or group are mutually exclusive. Include free options at cost zero. At most ten options and sixteen affordable packages can be compared. `max_picks` defaults to two and can range from one to three.

Each package is recalculated in every setup. By default no goal, duration, radius or cooldown may deteriorate. A goal can explicitly permit a `max_loss_percent`. Weights indicate priorities across percentage changes. The resulting score is dimensionless. Read `frontier` for the cheapest improvements at successive score levels and `rejected` for constraints. A timeout returns no ranking. Verify live trade prices separately.

### Single-slot reports and planner comparisons

For `pob_support_gems` choose a group and the one-based gem index to replace. The example below assumes the second gem is a support. Check the effect first. Meta skills can contain other active gems in later positions. In `pob_optimize_budget`, pass only the existing active gem position plus level or quality for those effects. A named replacement requires a real support position. Omitting `socket` in the support search assumes an unlocked free socket. A full group requires an explicit replacement.

```json
{"build":{"source":"saved","name":"Example","group":1},"socket":2,"metrics":["TotalDPS","TotalEHP"],"limit":10}
```

Inspect the old gem, exclusions, resource costs and flags for side effects like a longer cooldown. Repeat for other skill parts and check the final combination with `pob_test_changes`. The first metric controls ordering. Check `truncated` before treating any scan as complete.

For `pob_runes`, use the exact equipped slot name from PoB and the one-based socket number. The default `kind="runes"` includes both runes and soul cores. To restrict to cores, use the following arguments.

```json
{"build":{"source":"saved","name":"Example"},"slot":"Weapon 1","socket":1,"kind":"SoulCore","metrics":["TotalDPS","Life"]}
```

For `pob_uniques`, omit `socket` and `kind`. Inspect the default variant and verify actual item rolls, sockets, requirements, availability and price separately. These tools run locally without contacting trade.

For `pob_full_dps`, omit both group lists to read the current selections. Use `build.full_dps_groups` such as `[1,3]` to carry an explicit list into a report and subsequent optimization. The single-call `groups` argument still works alone. Inspect the returned effects and counts. Check overlap, cooldowns and trigger rates before using the total. Full DoT and burst are separate measures.

For a game plan, start with `pob_planners`. Pass a returned `filename` and `sha256` with `build` to `pob_compare_planner`. Inspect `overview`, then request `section="nodes"` and `section="skills"`. The optional directory accepts direct UTF-8 `.build` files up to 2 MiB. A changed file requires a fresh digest. A PoB engine without native ImportTree and ImportSkills reports `planner_import_unavailable`. Review duplicates, unresolved attributes, disconnected paths and any manual set III hints. A game plan alone cannot supply the author's equipment, DPS or configuration.

Some local exports use the note `Только III · вручную` on a shared node or a plain Russian attribute hint such as `Сила +5`. The report keeps the encoded assignment, shows the hint separately and counts matches with the base in `tree.manualSetMatches` and `tree.manualAttributeMatches`. A structural difference can reflect this encoding even when the player's allocation matches the hint.

### Combat configurations

With `--profiles`, use the same `build` object across these tools. Choose a saved name, a character digest and skill with `--character`, or a fresh editor token with `--live --trade`. Live inspection uses the bridge's local export without sending a trade request. The active group is the default for saved and live builds. Select another enabled group by its one-based number or unambiguous skill name.

1. `pob_config_analyze` reports visible PoB options, the selected skill, groups, effective conditions and modifier thresholds. Inspect `mechanics.skills` for `produces`, `requires`, `consumes`, `blocked` and weapon set availability. The selected action has `selected:true`. A dependent passive or gem shows what benefits from a condition. It does not establish uptime.
2. `pob_config_suggest` measures independent changes against baseline, including supported counter limits and breakpoints. Only probes with a measurable change in the tracked stats are listed. Never add their deltas together.
3. `pob_config_compare` evaluates all four scenarios with optional per-profile assumptions and build rules. For example, when the indicated switch is adjustable, try this request.

```json
{
  "build": {"source": "saved", "name": "Example", "group": 1},
  "assumptions": {"burst": {"conditionEnemyShocked": true}},
  "rules": {}
}
```

4. `pob_config_apply` requires `--profile-copies` or `--access all` alongside `--profiles`. Supply the same inputs, a current `build.sha256` and an unused `new_name`. It keeps the original config selected in the new build and reopens the serialized XML in a second worker to check the selected skill, sets and calculations before publishing. Live exports are for inspection only.

| Profile | Assumptions |
| --- | --- |
| `baseline` | Original target with managed temporary overrides cleared. Native effects, manual quest choices and custom modifiers remain in force. |
| `mapping` | Normal target, a recent kill when available, a single setup for charges and applicable counter or projectile breakpoints. |
| `boss` | Pinnacle target with the minimum supported charge count for one use and applicable resource thresholds. No forced kills. |
| `burst` | Pinnacle target with one charge setup capped by PoB, conditional peak counters and compatible short effects. |

#### Reading mechanic dependencies

The worker reads active skill types, selected stat sets, applicable supports, modifier thresholds and calculated outputs. It inspects neutral inputs for each target so a checked box cannot supply its own evidence. The resolver follows supported conversions backwards from the selected skill. A producer must be available on the selected weapon set. When an earlier action spends a debuff to produce a resource, the debuff stays off for the next action. A hit from the selected skill cannot fund its own upfront cost.

Read each profile's `setup` in order within a resource, then review `settings`, `reasons`, `warnings` and `unmet`. A missing removable charge makes the calculation a reference only, even when PoB displays damage. Check the target level and pre-existing custom inputs. These are conditional snapshots before a use. They do not predict charge regeneration, weapon swaps, exact timing, target susceptibility or sustained DPS. Some builds will have identical scenarios.

The resolver recognizes structured charge grants, selected hit conversions, resource breakpoints, typed producers and consumers, certain repeated-hit conditions, triggers, compatible warcries and bounded counters. It leaves unsupported dependencies for review. A chance to shock cannot determine shock magnitude. Effects on another weapon set require a separate assumption. Player, minion and proxy effects are kept separate.

Overrides accept visible `adjustable` switches and bounded integer counts. For a charge count, use the field reported by `mechanics.charges[resource].override` within its limits. A positive count enables its parent switch. Explicit charge inputs assume an independent source. Quest choices, custom text and unknown limits cannot be set this way.

Resolve `build.profile` and a flat `build.overrides` with `pob_context` before either trade planner. A review keeps the bound profile and rules. To evaluate cached listings under different conditions, make a separate goal for the same source revision in `pob_optimize_trade` or `pob_optimize_budget`.

### Character cache and build constraints

With `--character`, call `pob_character` without arguments to inspect skills and the cache timestamp. It reads `poe_api_response.json` from the PoB directory. A character list or incomplete response cannot be simulated. The worker imports passives, recalculates equipment permissions, imports gear and checks the primary slots. It runs in a separate process and leaves the editor and saved files alone.

For stats, supply a unique enabled gem name in `skill` or a one-based `group` from the response. For example, use `{"section":"stats","group":2,"rules":{}}` if the intended skill is in group 2. Pass a saved name in `compare_saved` to check the saved level, league and differences in equipped item text. This comparison does not check the tree or combat configuration. To test changes separately, pass the returned `sha256` and a [change batch](#change-batches). Reinspect after a cache change. The local export may be older than the character in game and does not include unsaved editor changes.

With Live, Trade and Character enabled, `pob_character_refresh` takes the current live token and asks PoB to refresh its usual cache. It requires a matching character and league in the cache or character list and the open build's last import. This replaces the local API response, even with build edits disabled. Only request a refresh explicitly. Inspect `pob_status.live.characterRefresh` until the matching request completes. If it fails or remains unconfirmed, check the cache before deciding what to do. Never automatically resubmit.

On 0.27.0 and 0.28.1 the worker uses the native quest nodes. It resolves choices by API ID, including the two identically named Goddess of Justice options, and checks the chosen variants after reloading the XML. `questRewards.source` is `passive_tree` and the keys in `mapped` use the tree's reward names. Check `unresolved` before relying on totals. Unknown choices stay unresolved. The worker never adds legacy configuration bonuses to native nodes.

On 0.26.0 the worker maps known 1.0 quest passives to equivalent configuration controls when `quest_stats` lacks campaign lines. Both paths affect detached imports and trade plans built from them. They leave the open editor and saved XML unchanged. See [the import issue](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/issues/2835) and the [RePoE data export](https://github.com/repoe-fork/dat-export).

Use `rules` with `pob_character`, `pob_calculate` or `pob_context`. Pass the same rules to a trade planner. `pob_trade_review` inherits them from the plan. An empty object checks elemental caps, attributes and resources. A chaos shortfall is reported on the baseline. A replacement must keep chaos capped if it was capped, otherwise it must preserve or improve the current total. Use `{"resists":{"Chaos":"cap"}}` to always require the cap.

- `resists` maps Fire, Cold, Lightning and Chaos to `"cap"`, `"ignore"` or a minimum uncapped value. Chaos Inoculation exempts chaos resistance. Losing it during a simulation is flagged. One life alone never implies immunity.
- `mana` and `spirit` accept `"auto"`, `"required"` or `"ignore"`. Zero pools are valid in auto mode. Negative unreserved values need investigation. Use `"life":"one"` to require one life.
- `minimums` sets final numerical thresholds such as `{"EnergyShield":5000}`. Trade planner `minimums` outside `rules` are individual item filters instead. Review returns `baselineFlags` and `excludedByReason`. A rule override applies only to that review.

### Planning a build transition

The [gear review skill](skills/pob2-gear/SKILL.md) is bundled in the wheel. Read it with `pob_guide` even with Live and Trade disabled. Choose a topic from `pob_status.onboarding.guide.topics` and pass it as `topic` or read `pob2://guides/gear/{topic}` in a client that supports MCP resources.

Local skill installation is optional. Copy the entire [pob2-gear directory](skills/pob2-gear), including `references`, into your client's skills folder. If you have only the installed wheel, copy the contents of `pob2_mcp/gear_guide` into a folder named `pob2-gear` there. Review local changes before updating a copy. The server never installs or overwrites client skills.

The guide starts with the target build and its required mechanics. It compares the target tree on the player's equipment with the current character, then tests complete, playable stages. Each stage includes the cost of dependencies, remaining budget, trade-offs and what to save for. A market search still requires a player request. A suggested workflow does not change MCP permissions.

### Optional Live bridge

Close PoB2 before installing or removing the module. Use a separate portable copy if the installation already has a modified `Modules/Main.lua`.

```powershell
pob2-mcp install-live
pob2-mcp doctor
```

Start PoB2, open a build and reconnect the MCP server with `--live`. A successful `pob_status` reports `live.bridgeVersion` equal to 2. PoB must be processing frames. The installer checks the original module digest and keeps a byte-for-byte backup under `PobMcp`. To restore it, close PoB2, run `pob2-mcp remove-live` and restart. After a PoB update check compatibility again.

1. **Read** · Get the latest `hero.token` with `pob_snapshot` using `source="live"`. The server never silently substitutes a saved file.
2. **Preview** · `pob_preview` activates named copies of the tree, item, skill and config sets. Newly imported items appear in the shared item inventory. The preview is visible and unsaved.
3. **Edit** · `pob_edit` applies a batch to the active sets. Verify the returned node additions and removals. `pob_view` changes the selected PoB tab. `pob_undo` keeps up to six MCP steps with undo and redo. Manual changes that advance the revision invalidate this history.
4. **Save** · `pob_save` writes the entire live build including manual edits. A new copy leaves the active file unchanged. Only the current file can be overwritten, using its current `overwrite_sha256`. Backups go to `PobMcp/backups`. Undo does not revert files. `pob_open` requires a clean live build and the target digest. Confirm the result with `pob_status`.

Use a fresh token for each command. On a timeout or stale token, check the actual state before deciding what to do. Never replay a write automatically.

### Trade search through PoB

The optional [Lua bridge](src/pob2_mcp/market.lua) ships with the server. Installing it patches only `Modules/Main.lua`. Stock Trader files stay in place. The MCP client starts the server over stdio. PoB handles sign-in, market requests and rate limiting. Leave the Trader window closed. There is no CLI switch to enable for each search.

**Install or upgrade.** Complete Quick start above. For an existing installation, stop the MCP server, close PoB2 and run these commands from the cloned repository.

```powershell
git pull --ff-only
uv tool install . --python 3.13 --force
```

With PoB2 closed, run the following for either a fresh installation or an upgrade. The installer checks the original module or a recognized previous bridge with its intact backup. If it reports an unknown modification, use a clean portable installation.

```powershell
pob2-mcp install-live --trade
pob2-mcp doctor
```

Expect `installed-trade`. Update your client's entry and reconnect. Add `--access edit` for in-memory changes or `--access all` for editing and saving.

```json
{
  "mcpServers": {
    "pob2": {
      "command": "pob2-mcp",
      "args": ["serve", "--live", "--trade"]
    }
  }
}
```

Start PoB2 and sign in through PoB. Close modal dialogs and keep PoB processing frames. Call `pob_status` and check `tradeEnabled`. For equipment upgrades, load a character with an imported league and check `live.trade` and the selected build. A disk status of `installed-trade` alone does not confirm the running process loaded the bridge.

On a live timeout, check that the correct portable copy is running with its own folder as the working directory. Restore the window if minimized. The bridge keeps processing frames when another window has focus, with a 100 ms background delay. An optional `lastBridgeEvent` records the last state transition and its file timestamp. `started` means the bridge reached a frame, `background_unavailable` means the idle worker failed to start, `active` means the bridge claimed a ticket, and `claim_failed` indicates a file access problem. An old marker can outlive the process.

#### Price items without a build

Use `pob_trade_items` to prepare a local search for one item type in an explicit league. It needs no build, slot, context ID or weights. This example looks for a Breach Tablet with at least 10 uses and at least 10% increased monster effectiveness. The limit is two divines for the whole tablet.

```json
{
  "league": "Conquerors of Wraeclast",
  "filters": {
    "base": "Breach Tablet",
    "uses_remaining": 10,
    "stats": {"explicit.stat_2065500219": {"min": 10}}
  },
  "currency": "div",
  "budget": 2,
  "pages": 2,
  "link_locale": {"language": "ru", "bases": {"Breach Tablet": "Плитка Разлома"}}
}
```

Give at least one English `base`, item `name`, trade `category` or numeric `stats` filter. You can also constrain `rarity`, `item_level` and `corrupted`. The `uses_remaining` minimum (1–10) counts toward the 30-stat limit. Set a per-listing `budget` in `div`, `ex` or `c`. The default is two pages of up to ten results each. Choose 1–10 pages.

1. Inspect `submitted=false`, `query`, `tradeUrl` and the league. Keep the returned `plan_id`. Preparing this plan sends no market request.
2. Only with explicit search permission, pass that `plan_id` once to `pob_trade_items_search` within 15 minutes. PoB sends the search through its signed-in queue. Keep `run_id` and check `state`. The default wait is 20 seconds.
3. Use `pob_trade_items_review` with the same `run_id` to poll or sort the results. Both calls accept `wait_seconds` from 0 to 45. Review defaults to zero. Never resubmit after a timeout.

On completion, compare `received`, `rejected` and `matched`. Review returns up to `top` offers (1–100, default 10). Set `sort_by` to `price` (default) or `price_per_use`. Sorting by cost per use only ranks the fetched listings. Compare each offer's `raw` text and `price` with `usesRemaining` and `pricePerUse`. Unknown uses leave both fields null and sort last by cost per use. A two-divine tablet with ten uses costs 0.2 div per use.

The top-level `tradeUrl` reopens the original filters. Each offer's link narrows the price and, where available, the item level and uses. Keep any [localized link](#trade-links-across-languages) alongside the English one. Check current prices and rolls because those links can match several listings.

#### Search for equipment upgrades

1. **Prepare locally.** Read the live equipment and stats with `pob_snapshot`. Resolve `pob_context`, then pass its `build`, `rules` and `contextId` as `build`, `rules` and `context_id`. Restore the same live token in the returned build. Call `pob_trade_weights` with exact equipped slot names, one to eight positive stat weights, a budget and currency (`div`, `ex` or `c`). Optionally pass `minimums` mapping trade stat IDs to positive values. Replace the illustrative identifiers and build below with the resolved values.

   ```json
   {"build":{"source":"live","token":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","group":2,"config":1,"weapon_set":1,"profile":"boss"},"context_id":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","rules":{},"slots":["Ring 1","Ring 2"],"weights":{"Life":1},"budget":2,"currency":"div"}
   ```

   The server runs PoB's Find Best generator against a detached copy of the active sets, including unsaved edits. This needs the local `Data/QueryMods.lua` file. Inspect the returned league, baseline, filters and `submitted=false`.
   Both planners default to 10 pages per slot, up to 100 listings. Pass an integer `pages` from 1 to 10 to choose a smaller search or specify the limit explicitly. Each page can return up to 10 listings. Inspect `maxItemsPerSlot` before submitting. Larger searches use more native fetch requests and can take longer. The native rate limiter stays active.
2. **Search once.** Only on an explicit market request, with `live.trade=ready`, pass the returned `plan_id` and matching `context_id` to `pob_trade_search`. Plans expire after 15 minutes or a live build change. PoB searches slots in sequence with the full price ceiling per slot. The server waits up to 20 seconds by default (`wait_seconds` accepts 0–45). It simulates completed results without equipping or saving anything in the open build.
3. **Review.** Pass `run_id` to `pob_trade_review` for pending results or to compare cached listings again. Add `"pair":["Ring 1","Ring 2"]` to test both replacements together under one total budget. A listing cannot fill both slots. You can lower `budget` or set `top` from 1 to 10. Scores use weighted percentage changes from the baseline. Verify item text, relevant skill conditions, fees and availability yourself.

Each ranked result includes an `offers` array. Use each offer's `name`, `cost` and `tradeUrl` to show separate links for both items in a pair. The URL uses PoB's compressed search format and filters by league, base, item level when available and recognized modifier rolls. With fewer than three matched rolls it also filters by the original price. Otherwise it can find a repriced item. The returned cost and budget calculation always reflect the original snapshot. It contains no seller name or login data. Creating a link does not contact the market. A filtered search can match multiple items or none after a sale or price change. Check the name, item details and current price before trading.

#### Trade rotation replay

Pass one or more completed local receipts with the same league and currency. Replace the illustrative run ID and token. Choose groups and measurements for your build. In this example a player manually casts a single-hit ability. Each goal first screens items and complete packages. The selected rotation then determines their final order.

```json
{
  "run_ids":["aaaaaaaaaaaaaaaaaaaaaaaa"],
  "goals":[{"build":{"source":"live","token":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","config":2,"group":1},"metric":"TotalDPS"}],
  "budget":30,"currency":"div","max_picks":2,"final_limit":8,
  "rotation":{
    "seconds":5,"checkpoints":[2,5],"limit":3,
    "actions":{"cast":{"mode":"hit","build":{"source":"live","token":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","config":2,"group":1}}},
    "rotations":[{"name":"Sustained","loop":["cast"],"weight":2},
                 {"name":"Move","loop":["cast",{"wait":0.4}],"weight":1,"max_loss_percent":3}]
  }
}
```

The simulation accepts the action, condition, trigger, pool and seed settings of `pob_simulate_rotation`. Package changes come from validated cache records including required rune replacements. Original groups are tracked across gear swaps for selected, assigned and disabled groups. Loss of skills, supports, constraints or a complete script can exclude a combination even after a successful screen. Timeouts clear the ranking. Replaying a different revision with `allow_stale` is research only.

- Set `rotation.limit` from 1 to 5, default 3. The cap can shrink to keep the control and finalists within 60 native setup calculations and 1,024 script executions. A large static shortlist can miss rotation winners. Check `rotation.checked`, `rotation.untested`, `truncated`, `manualReview` and `rejected`.
- `rotation.baseline` holds the control. Each finalist has `staticScorePercent` and a list of rotation results. For bursts the score compares summed strike damage at 1, 2, 3, 5, 10, 15 and 30 seconds within the fight, at 85% and 95% of its duration, and at its end. Duplicate times and zero reference damage are excluded. Other scripts use the end time. Added display checkpoints cannot change the ranking. Repeated trials use mean damage at each window.
- The package score is the weighted mean of script gains. The default allows zero loss per script. Inspect `rotation.belowFloor` for rejected packages and `timingFlags` for sensitivity to the chosen method or window. A `review_timing` decision requires review before recommending a purchase.
- The default call without `rotation` retains static package scoring. Neither mode sends a trade search or changes the build.

#### Trade packages in 0.8.0

After `pob_trade_review` completes, call `pob_optimize_trade` with one to six cached run IDs. This read-only tool uses the live bridge for a snapshot and revision checks. It never submits, collects or repeats a market request. It requires `--live --trade`. Use the latest live token, or the current character digest with `--character`. Every goal needs the same source revision. Replace the illustrative IDs below with actual results and use the relevant skill groups and configs.

```json
{
  "run_ids": ["1234567890abcdef12345678", "fedcba0987654321fedcba09"],
  "currency": "div",
  "budget": 50,
  "max_picks": 3,
  "goals": [
    {"build": {"source":"live","token":"0123456789abcdef0123456789abcdef","group":1,"config":3},
     "metric":"TotalDPS","weight":2},
    {"build": {"source":"live","token":"0123456789abcdef0123456789abcdef","group":2,"config":4},
     "metric":"AverageBurstDamage","weight":1}
  ]
}
```

- Every price must be in the same currency. Add fixed fees for purchases with `slot_costs` or `listing_costs` keyed by slot or offer key. Both add to the price. Optional `"runes":{"Helmet":[{"socket":1,"name":"Perfect Iron Rune","cost":0.1}]}` requests that exact socket setup on every shortlisted helmet. The example cost is arbitrary. Only changed sockets cost extra. Check in-game restrictions separately. Prices for setup and runes are caller supplied. The search link targets the item before changes.
- By default each goal is protected against loss. Set its `max_loss_percent` to allow a specific trade-off. Use `build.combat` for assumptions, including confirmed conditions that are missing in a fresh import. Use `rules` to replace cached constraints. If cached constraints differ, explicit rules are required. The search weights from the original runs do not rank the final packages.
- The tool checks up to 1,100 distinct slot/listing choices. Each package uses distinct slots and listings. The preliminary screen keeps singles that miss requirements so another item can compensate. Packages contain up to four items, default three. The default `package_limit` is 200 combinations in addition to the singles, maximum 1,000. Larger pools use a bounded selection including low prices, complementary modifiers and several package sizes.
- The top candidates are fully re-equipped from the original XML in each scenario, default `final_limit` 10 and maximum 16. Read `coverage`, `truncated`, `cache.partial`, `rejected` and `manualReview`. The latter contains options with unmodeled original modifiers or lost item skills. They are excluded from the automatic decision. A complete combination search still has a separate final replay limit. The calculation budget is 160 seconds. A timeout returns no partial ranking.
- `rows` includes exact simulated changes, costs, budget remaining and filtered search links. The `frontier` lists improvements over cheaper verified options. A score is a weighted mean of percentage changes. Check availability and the actual listing before recommending a purchase. `allow_stale:true` permits historical replay against a changed revision only within the same league and currency. Read the cache age even if the build is unchanged.

#### Trade links across languages

Use the English `tradeUrl` as supplied, regardless of the player's language. For alternatives use `queries[key].tradeUrl` in a plan or `searchUrls[slot].tradeUrl` in a completed review. These links preserve the original search filters and price ceiling. The website controls sorting. Changing a URL's host alone can invalidate the base name inside the compressed query.

The item planner, both equipment planners and `pob_trade_review` accept an optional `link_locale`. Use the English PoB name in the search filter. To add a second link, provide the language and any exact base translations verified in the target trade UI.

```json
{"link_locale":{"language":"fr","bases":{"Iron Ring":"Bague en fer"}}}
```

The server always retains `tradeUrl`. It adds `localizedTradeUrl` for language-neutral filters or matching base translations. Supported extra language tags are `de`, `es`, `fr`, `ja`, `ko`, `pt`, `ru` and `th`. Regional variants such as `pt-BR` use the primary language. Unknown languages, missing translations and named-item searches keep the English link alone. The server cannot check caller-supplied translations against the website. Leave out uncertain translations.

Language preferences stay local to the plan. A cached equipment review can override them without sending another market search. Pass `{"link_locale":{"language":"en"}}` to return only English links. When sharing a guide, check item and alternative links in the signed-in trade UI. A successful decode alone cannot confirm a live listing.

If the connection times out, check `live.tradeRun` and review the matching receipt. Use `pob_trade_items_review` for standalone items and `pob_trade_review` for equipment. Never automatically repeat a search. `busy` means the current batch is running. For `review_previous_run`, collect the last run before starting another. For `login_required`, sign in within PoB. Equipment searches require an imported league and the same live revision throughout the search and review.

**Disable or remove.** Stop the server, close PoB2 and run `pob2-mcp install-live` without `--trade` to keep only the live build bridge, or `pob2-mcp remove-live` to restore the original module. Remove the corresponding client flags and restart both programs. Plans and cached listings in `PobMcp/market` remain local and may be deleted with the server stopped.

### Custom trade filters

Use `pob_trade_filters` to prepare a price-sorted search for explicit stat ranges. Replace both sample identifiers and use the exact selection from `pob_context`. For example, this plan sets a price ceiling of two divines, requires at least 60 maximum life and ranks the simulated results by Life. Inspect the returned query before calling `pob_trade_search`.

```json
{
  "build": {"source":"live","token":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","group":2,"config":1,"weapon_set":1,"profile":"boss"},
  "context_id": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "filters": {
    "Ring 1": {
      "category": "accessory.ring",
      "stats": {"explicit.stat_3299347043": {"min": 60}}
    }
  },
  "weights": {"Life": 1},
  "rules": {},
  "budget": 2,
  "currency": "div"
}
```

Each slot accepts a category, optional `base`, optional `pdps` bounds and 1–30 trade stat IDs with `min`, `max` or both. All of the specified stats must match. PoB owns the authenticated request. The tool accepts no URL, seller or account fields.

Both equipment planners require an explicit live or character context. For a cached character resolve `pob_context` with `build.source="character"` and `build.sha256` from `pob_character`. The bridge checks the character and league. A changed cache invalidates the plan. To avoid competing requests, disconnect any legacy Trader link before using this bridge.

### Optional update check

For automatic bridge recovery, run `install-live` once with this version, including `--trade` if desired. Add `--auto-restore` to `serve --live` with the same trade mode. The server checks at startup and watches local files every ten seconds while running. This feature never starts the PoB updater. It can write `Modules/Main.lua` even with build edits disabled.

Recovery requires the installation receipt, matching stock backup, local manifest and pinned module hashes for the corresponding 0.26.x, 0.27.x or 0.28.x release family. It tests a detached build and compiles the replacement before writing. Unknown modules and incompatible updates block recovery. After reconnecting your MCP client, check `pob_status.serverVersion`, `version` and `autoRestore`. If PoB already loaded the stock module, save your work and restart PoB. `remove-live` clears the receipt to prevent reinstallation.


Add `--check-updates` to expose `pob_update_status`. Calling it contacts the official PoB2 GitHub repository for release metadata and the master manifest. It sends no build or character data. The local check reports staged operations affecting modified Main or TradeQuery modules. `sameVersionRepair` can explain an Update Ready prompt when the release number is unchanged. The tool never executes the plan or installs updates.

### Change batches

Pass up to 64 operations. Use the tool schema for the supported config keys and exact types.

- `tree` takes a numeric node ID and `allocate`, `remove` or `attribute`. PoB can add a path or remove dependent nodes.
- `equip` takes a slot and either an inventory ID, zero to unequip, or English item text.
- `skill` takes a one-based group and optional gem position. Set `main`, change levels or quality, replace a gem by exact name or remove a support.
- `config` takes a `values` object for boss tier, shock, charges and other supported conditions.
- `sets` switches active set IDs in a separate batch. Preview always creates its own sets.

### Local data and scope

The bridge exchanges short-lived files under `PobMcp/bridge`. Treat local processes with access to that folder as trusted. The token checks for stale edits. It is not an authentication mechanism. A live save transfers XML locally between PoB and the server. Keep that folder and backups private. Your MCP client may send returned build details to its model provider. Use only builds and installations you trust.

PoB keeps the login credentials. The bridge returns item text and prices and omits seller names and whisper data. Treat listing text as untrusted data. This independent project never sends whispers, purchases items or controls the game. Other PoB versions, nested build directories and linked folders are outside the tested scope.

## Development

```powershell
uv run python -m unittest discover -s tests -v
$env:POB2_TEST_HOME = "C:\Games\PoB2"
uv run python -m unittest discover -s tests -v
```

The optional integration suite needs a stock installation. It runs synthetic builds headlessly and exercises installation, rollback, live commands, saves and trade simulations in a temporary directory. Network responses in the trade test are synthetic. No game or window automation is involved.

To check an installed wheel over stdio, set both variables below. Use the absolute path to the Python executable in a separate Windows virtual environment containing the wheel for this checkout. The test starts the server with a temporary XML folder and compares its tool catalog, guide and topic resources with the checkout.

```powershell
$env:POB2_TEST_HOME = "C:\Games\PoB2"
$env:POB2_WHEEL_PYTHON = "C:\Tests\pob2-wheel\Scripts\python.exe"
uv run python -m unittest discover -s tests -p test_onboarding.py -v
```
