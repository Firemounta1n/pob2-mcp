# Equipment review and purchase decisions

Use this route for a budget review, including when a player asks whether saving is better. For a narrow follow-up reuse verified results for the same revision. Keep simulations detached from the editor.

## 1. Audit the whole loadout

- Read `pob_status`, then `pob_guide(topic="optimize")`. Check hero, revision, level, league, remaining budget and currency. Identify the target build's essential grants, triggers, resource loop and defensive requirements before ranking items.
- Use `pob_weapon_sets` and `pob_context` per goal. Carry the returned build, including group, skill part, combat settings, configuration and set, into one to three `goals` on the same revision. Restore the original token for live only. Set a positive metric and weight per goal. By default give clearing and boss damage equal weight and protect both. Preserve common `rules` and state any accepted losses.
- Start with `pob_analyze_gear(goals=…, stage="inventory", rules=…)`. Omit `slots` for a full review. Each later stage includes earlier stages. A single `stage="searches"` call with the budget can supply all four reports.
- If confirmed purchases are absent from the source, supply their exact equip operations in `after_equipping` consistently to gear and budget calls. Record staged slots, what is already paid and any unverified details. Never charge twice. Refresh the context after an actual import.
- Inspect every row in `inventory.slots` and reconcile `inventory.coverage` with active sets. Check hands, armour, jewellery, flasks, charms and extra slots. Resolve missing references. Verify whether empty or unlisted slots are unlocked, shared or intentionally unused. Check passive jewels separately.
- Review base, quality, sockets, runes, affixes, rolls, corruption and granted skills. Treat unknown tiers as unknown. Compare the current roll, the tier range and higher tiers attainable on a replacement. Check level, variant and crafting constraints before proposing a change.

## 2. Establish the best free placement

- Read `stage="owned"`. Inspect the unchanged control, `owned.rows`, flags, errors and `bestFree`. A move maps each destination to its original source. Apply it simultaneously. Check the left and right ring bonuses and hand-specific skills on every affected set.
- Automatic trials cover occupied ring positions and hand permutations within a set. Independently test relevant stash items, spare sockets, jewels or changes across sets with verified ownership. Never use one physical copy twice. Include other verified zero-cost options in the budget comparison.
- Establish one feasible free loadout for all goals. Record its actual metrics and exact placement. If the control fails, a cap binds or `bestFree` is missing, verify the baseline manually before claiming a paid improvement.

## 3. Measure what drives the build

- Read `stage="affixes"` on the same baseline. Check `affixCoverage.referenceMove`, `referenceStats`, `controlErrors`, skipped lines and per-slot counts. Use `sourceSlot` to identify the original item after a move.
- For each effect, `without` measures what removing a line or rune group costs. `max_roll` measures movement to an explicit upper bound. Inspect signed `perGoalDelta`, `perGoalPercent` and `constraintFlags`. Missing or rejected probes remain unknown. A hybrid modifier can span several lines.
- Rank promising changes by actual benefit across goals, including utility, defenses and resources. Treat higher rolls as hypotheses. Check quality, rune, catalyst, anoint and gem upgrades against a full replacement. Never add separate line effects or assume an upper roll is craftable.

## 4. Search several ways per slot

- Use `summary_only=true` to see the strongest measured lines and draft purposes. Repeat with `summary_only=false` for full arguments. Keep the same slot scope or recheck `bestFree`.

- Inspect `stage="searches"` with the remaining budget and currency. Read every `searches.slots` row, status, notes and direction. These are local drafts. No listings have been requested. Check categories and IDs against `pob_trade_catalog`.
- Compare measured properties, native weights, defensive totals, alternative damage types and combinations that shift requirements elsewhere. Initial 80% thresholds and mean damage ranges are search heuristics. Verify both endpoints, test stronger rolls and relax incidental restrictions. For uniques check base, variant, grants, sockets and corruption separately.
- For an authorized search use the [trade workflow](trade.md). Add the matching live or character `build`, `context_id` and `rules` for equipment planners. Saved XML supports offline tests. Standalone `pob_trade_items` drafts require a verified league and separate item review. Never pass standalone receipts as equipment runs.
- Check league, currency, budget and page depth before submission. Request 10 pages per equipment slot by default. Submit once, poll the corresponding review tool and distinguish received, checked and eligible counts. Track coverage for slots and pairs separately.

## 5. Compare complete packages against free

- If you staged purchases, use `freeReplay.fromOriginal` and `current.replay.fromOriginal` for the pinned original. Each includes the purchases still worn exactly once. The shorter `changes` entries are relative to the staged baseline.

- Use `pob_optimize_budget(goals=…, budget=…, currency=…, rules=…)` with verified `options` and/or completed equipment `run_ids` and the same staged baseline. Compare one expensive item, several cheaper replacements and free alternatives. Include setup costs once. Exclude unsold inventory from available funds.
- For a new ring compare keeping either old ring in either position. Check equivalent hand orders, other active sets and pairs. If one item loses resistance or an attribute, test moving the deficit to another slot under one shared budget. Keep final floors intact. Check a safe equip order.
- Read `decision`, `decisionBasis`, `bestFree`, coverage and exclusions. Compare actual free and paid values for each goal. Report absolute change as paid minus free. Check the winner's `gainVsFreePercent` or calculate 100 × (paid / free − 1) from both replays for a positive free value. A move from 110 to 121 is +11 and +10%. The weighted score threshold uses percentage points.
- Replay the complete free and paid variants in `pob_test_changes` per goal on the pinned original, including staged purchases. Check actual skill selection, triggers, requirements, resistance caps, EHP, maximum hits, startup, sustain, reserved resources, rotation and lost grants. Use the [second pass](second-pass.md) before recommending a purchase.

## 6. Report coverage and give a decision

- Account for every slot. List what was kept and why, what was tested, which searches ran and which slots still need work. Separate incomplete data, no listings, rejected items, capped searches and unusable controls. Inspect `truncated`, `owned.capped`, `affixCoverage`, `coverage`, `manualReview` and replacement warnings. Expand limited runs or describe the gap. A shortlist supports a conclusion about that sample only.
- Follow the [budget decision](budget.md). Start with the best free move or purchase, then give exact positions, measures before and after, total cost, money left, trade-offs and a savings trigger. For unresolved or historical results withhold a live purchase recommendation.
- Recheck finalists and backups with `pob_trade_recheck`. Place a precise official trade link beside each purchase, with distinguishing rolls, current price and time. For Russian users request `link_locale={"language":"ru"}` and verified base translations where needed. Prefer returned `localizedTradeUrl` with `tradeUrl` as fallback. Verify a separate narrow backup filter. Never imply a listing is reserved or a sale confirmed.
