# Trade search through PoB

[Documentation](README.md) · [Standalone item prices](#price-items-without-a-build) · [Equipment](#search-for-equipment-upgrades) · [Rechecks](recheck.md)

The optional [Lua bridge](../src/pob2_mcp/lua/market.lua) ships with the server. Installing it patches only `Modules/Main.lua`. Stock Trader files stay in place. The MCP client starts the server over stdio. PoB handles sign-in, market requests and rate limiting. Leave the Trader window closed. There is no CLI switch to enable for each search.

## Enable Trade

Complete [setup](setup.md#quick-start) or [upgrade the server](upgrading.md) first. Save open work, close PoB2 and stop the old server. Replace `C:\Games\PoB2` with the trusted folder you chose during setup.

With PoB2 closed, run the following for either a fresh installation or an upgrade. The installer checks the original module or a recognized previous bridge with its intact backup. If it reports an unknown modification, use a clean portable installation.

```powershell
pob2-mcp install-live --trade --home "C:\Games\PoB2"
pob2-mcp doctor --home "C:\Games\PoB2"
```

Expect `installed-trade`. Keep any custom `--builds` path when updating your client's entry. Reconnect after restarting PoB. Add `--access edit` for in-memory changes or `--access all` for editing and saving.

```json
{
  "mcpServers": {
    "pob2": {
      "command": "pob2-mcp",
      "args": ["serve", "--home", "C:\\Games\\PoB2", "--live", "--trade"]
    }
  }
}
```

Start PoB2 and sign in through PoB. Close modal dialogs and keep PoB processing frames. Call `pob_status` and check `tradeEnabled`. For equipment upgrades, load a character with an imported league and check `live.trade` and the selected build. A disk status of `installed-trade` alone does not confirm the running process loaded the bridge.

On a live timeout, check that the correct portable copy is running with its own folder as the working directory. Restore the window if minimized. The bridge keeps processing frames when another window has focus, with a 100 ms background delay. An optional `lastBridgeEvent` records the last state transition and its file timestamp. `started` means the bridge reached a frame, `background_unavailable` means the idle worker failed to start, `active` means the bridge claimed a ticket, and `claim_failed` indicates a file access problem. An old marker can outlive the process.

## Price items without a build

Use `pob_trade_items` to prepare a local search for one item type in an explicit league. It needs no build, slot, context ID or weights. This example looks for a Breach Tablet with at least 10 uses and at least 10% increased monster effectiveness. The limit is two divines for the whole tablet.

<!-- example pob_trade_items -->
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

## Search for equipment upgrades

1. **Prepare locally.** Read the live equipment and stats with `pob_snapshot`. Resolve `pob_context`, then pass its `build`, `rules` and `contextId` as `build`, `rules` and `context_id`. Restore the same live token in the returned build. Call `pob_trade_weights` with exact equipped slot names, one to eight positive stat weights, a budget and currency (`div`, `ex` or `c`). Optionally pass `minimums` mapping trade stat IDs to positive values. Replace the illustrative identifiers and build below with the resolved values.

   <!-- example pob_trade_weights -->
   ```json
   {"build":{"source":"live","token":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","group":2,"config":1,"weapon_set":1,"profile":"boss"},"context_id":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","rules":{},"slots":["Ring 1","Ring 2"],"weights":{"Life":1},"budget":2,"currency":"div"}
   ```

   The server runs PoB's Find Best generator against a detached copy of the active sets, including unsaved edits. This needs the local `Data/QueryMods.lua` file. Inspect the returned league, baseline, filters and `submitted=false`.
   Both planners default to 10 pages per slot, up to 100 listings. Pass an integer `pages` from 1 to 10 to choose a smaller search or specify the limit explicitly. Each page can return up to 10 listings. Inspect `maxItemsPerSlot` before submitting. Larger searches use more native fetch requests and can take longer. The native rate limiter stays active.
2. **Search once.** Only on an explicit market request, with `live.trade=ready`, pass the returned `plan_id` and matching `context_id` to `pob_trade_search`. Plans expire after 15 minutes or a live build change. PoB searches slots in sequence with the full price ceiling per slot. The server waits up to 20 seconds by default (`wait_seconds` accepts 0–45). It simulates completed results without equipping or saving anything in the open build.
3. **Review.** Pass `run_id` to `pob_trade_review` for pending results or to compare cached listings again. Add `"pair":["Ring 1","Ring 2"]` to test both replacements together under one total budget. A listing cannot fill both slots. You can lower `budget` or set `top` from 1 to 10. Scores use weighted percentage changes from the baseline. Verify item text, relevant skill conditions, fees and availability yourself.

Each ranked result includes an `offers` array. Use each offer's `name`, `cost` and `tradeUrl` to show separate links for both items in a pair. The URL uses PoB's compressed search format and filters by league, base, item level when available and recognized modifier rolls. With fewer than three matched rolls it also filters by the original price. Otherwise it can find a repriced item. The returned cost and budget calculation always reflect the original snapshot. It contains no seller name or login data. Creating a link does not contact the market. A filtered search can match multiple items or none after a sale or price change. Check the name, item details and current price before trading.

Offer links use up to six recognized modifier filters. Repeated explicit values for the same stat count toward one total, including matches found after the sixth filter. On a Gold Ring with 15% implicit rarity, 19% explicit rarity and 16% crafted rarity, the link filters for 15% implicit and 35% explicit. For jewels, the same wording can have a separate trade ID. A Sapphire and a ring with mana recovery on kill use different IDs.

## Trade rotation replay

Pass one or more completed local receipts with the same league and currency. Replace the illustrative run ID and token. Choose groups and measurements for your build. In this example a player manually casts a single-hit ability. Each goal first screens items and complete packages. The selected rotation then determines their final order.

<!-- example pob_optimize_trade -->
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

## Trade packages

After `pob_trade_review` completes, call `pob_optimize_trade` with one to six cached run IDs. This read-only tool uses the live bridge for a snapshot and revision checks. It never submits, collects or repeats a market request. It requires `--live --trade`. Use the latest live token, or the current character digest with `--character`. Every goal needs the same source revision. Replace the illustrative IDs below with actual results and use the relevant skill groups and configs.

<!-- example pob_optimize_trade -->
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

## Trade links across languages

Use the English `tradeUrl` as supplied, regardless of the player's language. For alternatives use `queries[key].tradeUrl` in a plan or `searchUrls[slot].tradeUrl` in a completed review. These links preserve the original search filters and price ceiling. The website controls sorting. Changing a URL's host alone can invalidate the base name inside the compressed query.

The item planner, both equipment planners and `pob_trade_review` accept an optional `link_locale`. Use the English PoB name in the search filter. To add a second link, provide the language and any exact base translations verified in the target trade UI.

<!-- fragment -->
```json
{"link_locale":{"language":"fr","bases":{"Iron Ring":"Bague en fer"}}}
```

The server always retains `tradeUrl`. It adds `localizedTradeUrl` for language-neutral filters or matching base translations. Supported extra language tags are `de`, `es`, `fr`, `ja`, `ko`, `pt`, `ru` and `th`. Regional variants such as `pt-BR` use the primary language. Unknown languages, missing translations and named-item searches keep the English link alone. The server cannot check caller-supplied translations against the website. Leave out uncertain translations.

Language preferences stay local to the plan. A cached equipment review can override them without sending another market search. Pass `{"link_locale":{"language":"en"}}` to return only English links. When sharing a guide, check item and alternative links in the signed-in trade UI. A successful decode alone cannot confirm a live listing.

## Custom trade filters

Use `pob_trade_filters` to prepare a price-sorted search for explicit stat ranges. Replace both sample identifiers and use the exact selection from `pob_context`. For example, this plan sets a price ceiling of two divines, requires at least 60 maximum life and ranks the simulated results by Life. Inspect the returned query before calling `pob_trade_search`.

<!-- example pob_trade_filters -->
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

## Delays and incomplete results

If the connection times out, check `live.tradeRun` and review the matching receipt. Use `pob_trade_items_review` for standalone items and `pob_trade_review` for equipment. Never automatically repeat a search. `busy` means the current batch is running. For `review_previous_run`, collect the last run before starting another. For `login_required`, sign in within PoB. Equipment searches require an imported league and the same live revision throughout the search and review.

## Disable or remove

Stop the server, close PoB2 and run `pob2-mcp install-live` without `--trade` to keep only the live build bridge, or `pob2-mcp remove-live` to restore the original module. Remove the corresponding client flags and restart both programs. Plans and cached listings in `PobMcp/market` remain local and may be deleted with the server stopped.
