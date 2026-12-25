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
   Stop if the version is missing from testedVersions or nativePlatform is not true.
2. Register pob2 as a stdio server in this client's configuration format.
   Use the full path to pob2-mcp.exe. Pass serve, --home and my PoB2
   folder as three separate arguments. Preserve other entries.
   Do not run install-live or enable live access, trade or writing.
3. Tell me how to reconnect. If the tools are available, call pob_status
   and then pob_builds. Report the version, permissions and build count.
```

After reconnecting, try *Call `pob_status` and then `pob_builds`. List my saved builds without changing anything.* Expect `liveEnabled`, `tradeEnabled` and `writable` to be `false`. If the list is empty, check for XML files directly inside `Builds`.

**Optional [Live and Trade](#trade-search-through-pob).** Close PoB2 first. This step modifies `Modules/Main.lua` and keeps a backup.

> Enable Live and Trade for the same PoB2 folder following the README. Keep build writes disabled. Walk me through restarting PoB2, signing in there, opening an imported build and reconnecting MCP. Verify readiness with `pob_status` without submitting a search.

## Quick start

Install from this repository with [uv](https://docs.astral.sh/uv/). Substitute the actual PoB2 folder on your machine.

```powershell
git clone https://github.com/nazarovsa/pob2-mcp.git
cd pob2-mcp
uv tool install . --python 3.13
pob2-mcp setup --home "C:\Games\PoB2"
pob2-mcp doctor
```

Running `setup` without a path offers candidate directories. It stores only the chosen location in `%LOCALAPPDATA%\pob2-mcp\home.txt` and prints a client configuration. An explicit `--home` takes precedence over `POB2_HOME` and the saved location.

For a Windows installation, set `--home` to the directory containing the executable. When `installed.cfg` is present the default build folder is `Documents\Path of Building (PoE2)\Builds` under your home directory. Portable installations use `Builds` beside the executable. For redirected Documents or a custom folder, pass `--builds` to both setup and serve. The printed client configuration includes this argument. Check the resolved directory with `doctor`. Live open also checks the directory configured in PoB.

Register this stdio server in your MCP client and reconnect. If the client cannot find the executable, use its absolute path from `Get-Command pob2-mcp`.

```json
{
  "mcpServers": {
    "pob2": {
      "command": "pob2-mcp",
      "args": ["serve"]
    }
  }
}
```

Start with a read-only request such as *List my PoB2 builds. For the one I choose, show the selected skill, active configuration and elemental resistances. Leave my files untouched.*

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
| `serve --live --trade` | Prepare weights, search through PoB and simulate listings. Build edits stay disabled. |
| `serve --character` | Inspect and simulate the last character cached by PoB. No account request. |
| `serve --profiles` | Inspect, suggest and compare combat configurations in an isolated worker. |
| `serve --profiles --profile-copies` | Also save verified profiles to a new XML. Existing builds and the editor remain untouched. |
| `serve --live --trade --character` | Also refresh that character through PoB and use the cache as a trade baseline. |
| `serve --check-updates` | Enable a manual version check against the official GitHub release and master manifest. |

Write tools are absent from the default catalog. Enable them only for a trusted client. Use your client's approval controls for individual changes.

### Standalone

The server reads XML metadata directly and runs the installed Lua engine in a child process for calculations. It stubs rendering and input. No changes to the installation are needed for Standalone. Supply names from `pob_builds` without extensions. Only XML files directly in the selected directory are listed.

| Tool | Purpose |
| --- | --- |
| `pob_status` | Check the version, bridge and available permissions. |
| `pob_builds` | List local builds and their SHA-256 digests. |
| `pob_snapshot` | Read `hero`, `equipment`, `inventory`, `skills`, `passives`, `sets`, `configs` or `stats` from an explicit source. |
| `pob_nodes` | Search the passive tree by name or ID. Inspect paths and jewel slots. |
| `pob_calculate` | Evaluate a saved build with optional in-memory changes. |
| `pob_compare` | Rank up to 32 independent alternatives by one numeric output. Baseline is index 0. |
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

With profiles enabled, both trade planners accept a `profile` plus optional flat `overrides` for that profile. A review without a profile keeps the plan settings. To re-evaluate the same cached listings under different conditions, call `pob_trade_review` with the run ID and the new profile and overrides. This does not submit another search or change the original query.

### Character cache and build constraints

With `--character`, call `pob_character` without arguments to inspect skills and the cache timestamp. It reads `poe_api_response.json` from the PoB directory. A character list or incomplete response cannot be simulated. The worker imports passives, recalculates equipment permissions, imports gear and checks the primary slots. It runs in a separate process and leaves the editor and saved files alone.

For stats, supply a unique enabled gem name in `skill` or a one-based `group` from the response. For example, use `{"section":"stats","group":2,"rules":{}}` if the intended skill is in group 2. Pass a saved name in `compare_saved` to check the saved level, league and differences in equipped item text. This comparison does not check the tree or combat configuration. To test changes separately, pass the returned `sha256` and a [change batch](#change-batches). Reinspect after a cache change. The local export may be older than the character in game and does not include unsaved editor changes.

With Live, Trade and Character enabled, `pob_character_refresh` takes the current live token and asks PoB to refresh its usual cache. It requires a matching character and league in the cache or character list and the open build's last import. This replaces the local API response, even with build edits disabled. Only request a refresh explicitly. Inspect `pob_status.live.characterRefresh` until the matching request completes. If it fails or remains unconfirmed, check the cache before deciding what to do. Never automatically resubmit.

On 0.27.0 and 0.28.1 the worker uses the native quest nodes. It resolves choices by API ID, including the two identically named Goddess of Justice options, and checks the chosen variants after reloading the XML. `questRewards.source` is `passive_tree` and the keys in `mapped` use the tree's reward names. Check `unresolved` before relying on totals. Unknown choices stay unresolved. The worker never adds legacy configuration bonuses to native nodes.

On 0.26.0 the worker maps known 1.0 quest passives to equivalent configuration controls when `quest_stats` lacks campaign lines. Both paths affect detached imports and trade plans built from them. They leave the open editor and saved XML unchanged. See [the import issue](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/issues/2835) and the [RePoE data export](https://github.com/repoe-fork/dat-export).

Use `rules` with `pob_character`, `pob_calculate`, either trade planner or `pob_trade_review`. Omitting the argument preserves the previous checks. An empty object checks elemental caps, attributes and resources. A chaos shortfall is reported on the baseline. A replacement must keep chaos capped if it was capped, otherwise it must preserve or improve the current total. Use `{"resists":{"Chaos":"cap"}}` to always require the cap.

- `resists` maps Fire, Cold, Lightning and Chaos to `"cap"`, `"ignore"` or a minimum uncapped value. Chaos Inoculation exempts chaos resistance. Losing it during a simulation is flagged. One life alone never implies immunity.
- `mana` and `spirit` accept `"auto"`, `"required"` or `"ignore"`. Zero pools are valid in auto mode. Negative unreserved values need investigation. Use `"life":"one"` to require one life.
- `minimums` sets final numerical thresholds such as `{"EnergyShield":5000}`. Trade planner `minimums` outside `rules` are individual item filters instead. Review returns `baselineFlags` and `excludedByReason`. A rule override applies only to that review.

### Planning a build transition

The [gear review skill](skills/pob2-gear/SKILL.md) is bundled in the wheel. Clients that support MCP resources can read `pob2://guides/gear` even with Live and Trade disabled. For a client with local skills, copy the file to `pob2-gear/SKILL.md` under its skills directory. The server never installs or overwrites client skills.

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

With PoB2 closed, run the following for either a fresh installation or an upgrade. The installer recognizes the original module and previous bridges through 0.2.1 with intact backups. If it reports an unknown modification, use a clean portable installation.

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

Open PoB2, sign in through PoB and load a character with an imported league. Close modal dialogs and keep PoB processing frames. Call `pob_status`. Check `tradeEnabled`, `live.trade` and the selected build. A disk status of `installed-trade` alone does not confirm the running process loaded the bridge.

On a live timeout, check that the correct portable copy is running with its own folder as the working directory. Restore the window if minimized. The bridge keeps processing frames when another window has focus, with a 100 ms background delay. An optional `lastBridgeEvent` records the last state transition and its file timestamp. `started` means the bridge reached a frame, `background_unavailable` means the idle worker failed to start, `active` means the bridge claimed a ticket, and `claim_failed` indicates a file access problem. An old marker can outlive the process.

1. **Prepare locally.** Read the live equipment and stats with `pob_snapshot`. Call `pob_trade_weights` with exact equipped slot names, one to eight positive stat weights, a budget and currency (`div`, `ex` or `c`). Optionally pass an active gem name in `skill` and a `minimums` object mapping trade stat IDs to positive values. Here is a two-ring example.

   ```json
   {"slots":["Ring 1","Ring 2"],"weights":{"Life":1},"budget":2,"currency":"div"}
   ```

   The server runs PoB's Find Best generator against a detached copy of the active sets, including unsaved edits. This needs the local `Data/QueryMods.lua` file. Inspect the returned league, baseline, filters and `submitted=false`.
   Both planners default to 10 pages per slot, up to 100 listings. Pass an integer `pages` from 1 to 10 to choose a smaller search or specify the limit explicitly. Each page can return up to 10 listings. Inspect `maxItemsPerSlot` before submitting. Larger searches use more native fetch requests and can take longer. The native rate limiter stays active.
2. **Search once.** Only on an explicit market request, with `live.trade=ready`, pass the returned `plan_id` to `pob_trade_search`. Plans expire after 15 minutes or a live build change. PoB searches slots in sequence with the full price ceiling per slot. The server waits up to 20 seconds by default (`wait_seconds` accepts 0–45). It simulates completed results without equipping or saving anything in the open build.
3. **Review.** Pass `run_id` to `pob_trade_review` for pending results or to compare cached listings again. Add `"pair":["Ring 1","Ring 2"]` to test both replacements together under one total budget. A listing cannot fill both slots. You can lower `budget` or set `top` from 1 to 10. Scores use weighted percentage changes from the baseline. Verify item text, relevant skill conditions, fees and availability yourself.

Each ranked result includes an `offers` array. Use each offer's `name`, `cost` and `tradeUrl` to show separate links for both items in a pair. The URL uses PoB's compressed search format and filters by league, base, item level when available and recognized modifier rolls. With fewer than three matched rolls it also filters by the original price. Otherwise it can find a repriced item. The returned cost and budget calculation always reflect the original snapshot. It contains no seller name or login data. Creating a link does not contact the market. A filtered search can match multiple items or none after a sale or price change. Check the name, item details and current price before trading.

#### Trade links across languages

Use the English `tradeUrl` as supplied, regardless of the player's language. For alternatives use `queries[key].tradeUrl` in a plan or `searchUrls[slot].tradeUrl` in a completed review. These links preserve the original search filters and price ceiling. The website controls sorting. Changing a URL's host alone can invalidate the base name inside the compressed query.

Both planners and `pob_trade_review` accept an optional `link_locale`. Use the English PoB name in the search filter. To add a second link, provide the language and any exact base translations verified in the target trade UI.

```json
{"link_locale":{"language":"fr","bases":{"Iron Ring":"Bague en fer"}}}
```

The server always retains `tradeUrl`. It adds `localizedTradeUrl` for language-neutral filters or matching base translations. Supported extra language tags are `de`, `es`, `fr`, `ja`, `ko`, `pt`, `ru` and `th`. Regional variants such as `pt-BR` use the primary language. Unknown languages, missing translations and named-item searches keep the English link alone. The server cannot check caller-supplied translations against the website. Leave out uncertain translations.

Language preferences stay local to the plan. A cached review can override them without sending another market search. Pass `{"link_locale":{"language":"en"}}` to return only English links. When sharing a guide, check item and alternative links in the signed-in trade UI. A successful decode alone cannot confirm a live listing.

If the connection times out, check `live.tradeRun` and review that run before doing anything else. Never automatically repeat a search. `busy` means the current batch is running. For `review_previous_run`, collect the last run before starting another. For `login_required`, sign in within PoB. For `missing_league`, load an imported build. Keep the same live revision throughout the search and review.

**Disable or remove.** Stop the server, close PoB2 and run `pob2-mcp install-live` without `--trade` to keep only the live build bridge, or `pob2-mcp remove-live` to restore the original module. Remove the corresponding client flags and restart both programs. Plans and cached listings in `PobMcp/market` remain local and may be deleted with the server stopped.

### Custom trade filters

Use `pob_trade_filters` to prepare a price-sorted search for explicit stat ranges. For example, this plan sets a price ceiling of two divines, requires at least 60 maximum life and ranks the simulated results by Life. Inspect the returned query before calling `pob_trade_search`.

```json
{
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

Both planners default to the live build. For the cached character, pass `character_sha256` from `pob_character` and the selected `skill` or `group`. The bridge checks the character and league. A changed cache invalidates the plan. To avoid competing requests, disconnect any legacy Trader link before using this bridge.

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
