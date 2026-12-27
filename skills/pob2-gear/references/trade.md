# Price a verified upgrade

A request to find items to buy within the player's budget covers relevant searches, pages and finalist rechecks through PoB. Use the current budget and currency. Examples and old purchases do not authorize a search. Prepare weights or typed filters locally. Inspect the proposed slots, source, league and price limit. Check that the requested player matches the source. Set rules in the plan so they apply to the initial ranking.

## Prepare without sending

Readiness is for a **new submission**. With `live.trade=busy` or `review_previous_run`, match `live.tradeRun` to your search and call `pob_trade_review(run_id=…)` even if `capabilities.trade` is false. For rechecks use the original `check_id` instead. Never start another search while waiting. PoB runs its own queue and rate limiter. An unrelated run cannot supply prices for this request.

1. Require `pob_status.onboarding.capabilities.trade` and check `live.trade`, the league and permissions. `marketSource` indicates an eligible source type only. For live or a matching character cache, resolve `pob_context` per skill. A saved XML cannot anchor this search. Never substitute a different hero, even when the class or skill matches.
2. Find local categories and stat IDs with `pob_trade_catalog`. Search English text or an exact ID, inspect prefix, numericFilter, category evidence and duplicate warnings. Do not truncate option IDs or silently choose the first duplicate. Local discovery does not verify prices.
3. Pass returned `build`, `rules` and `contextId` as `build`, `rules` and `context_id` to `pob_trade_filters` or `pob_trade_weights`. For live, add the same token back to the returned build. Check source, budget, currency, baseline, league, skill, target and requirements. Reject a mismatch. Never carry a context across revisions.
4. Only when authorized, pass `plan_id` and the matching `context_id` to `pob_trade_search` once. Poll `pob_trade_review` with the receipt. An ambiguous timeout never authorizes a duplicate.

Both planners default to 10 pages per slot, up to 100 listings. Keep that depth unless the player asks for a smaller limit or a specific diagnostic requires it. Verify `live.maxTradePages`, `pages`, `maxItemsPerSlot`, `submitted=false` and the league before sending. Only call `pob_trade_search` on an explicit market request. Poll `pob_trade_review` by run ID for pending results. Never automatically resubmit a timed-out search. Report `received`, `checked`, `eligible` and exclusions separately. The cap is not the number found. Checked rows can include pairs. A partial response, an empty market and zero eligible items mean different things.
Price all required components in the current league. Use `pob_trade_filters` for mandatory properties and `pob_trade_weights` to discover alternatives. Compare a single expensive upgrade with cheaper combinations. For two replacements pass both slots in `pair` with one shared budget. Recalculate the entire package together, including lost stats, sockets, supports, quality, anoint, runes, fees and respec currency. Avoid double-counting gear or assuming an unsold item will fund the purchase. Keep currencies separate unless a conversion was verified. For things the equipment search cannot price, use an authorized source or mark the cost unknown.

A review retains the bound selection. Use multiple goals with the same revision in `pob_optimize_trade` or `pob_optimize_budget` for another skill or scenario. Confirm setup costs and non-quantified enabling modifiers.

Use `pair` only for two slots included in that same run, such as both slots of the weights plan below. Inspect `received`, `checked`, `eligible` and `excludedByReason`. Eligible results can lose damage or protection. Re-evaluate the exact finalists against both goals. For exact links use `offers[].tradeUrl` and available localized links, never a manually modified URL. A broad results link does not establish a suitable backup. Test cheaper alternatives under the slot cap and preserve the conditions that made the original work.

Inspect `coverage.slots` and `coverage.pairs` separately. A total of 100 received from two slots could be 50 in each. The requested page count is only a ceiling. A missing slot, no acceptable singles and no compatible pairs are different outcomes.

## Recheck finalists

- With permission for the search and budget, prepare `pob_trade_recheck` for winners and backups. Verify the latest token. Submit once per authorized batch and poll by `check_id`. Re-evaluate changed prices. An aged result or missing key leaves availability unknown.

Use `rows[].recheck` from `pob_optimize_budget` for packages with listings. For `pob_optimize_trade` take `rows[].offers`. For `pob_trade_review` take the offers in bestSingles or bestPairs and the top-level run ID. In each package keep only `run_id`, the original `slot` and `key` per offer. Count runes, preparation and other expenses once under package `extra_cost`.

Prepare packages with the current token, budget, currency and matching character digest when applicable. Inspect the unsent preview. For an authorized check pass only the same `token`, its `check_id` and `submit=true`. Poll pending or unconfirmed batches with token and check_id without submit. Continue needs_submit only for remaining authorized batches. Expired and replay-only matches do not establish availability. A missing listing is inconclusive.

Use English PoB base names for searches in every language. Use the returned `offers[].tradeUrl`, identifying properties and price. A broad discovery `searchUrls[slot].tradeUrl` may include weak items. For alternatives, narrow the filter to the winning properties and slot budget and simulate the cheapest matches. Preserve exact URLs including the host. For an extra localized link, pass `link_locale` to a planner or cached review with a language tag and verified English-to-local `bases`. Keep the English link alongside `localizedTradeUrl`. If the translation is unknown, use English alone. Distinguish a decoded link from a search checked on the actual site.

Keep actual links and localized labels separate. A filtered search can include more than one offer. Compare full rolls, price and the latest observation. Price backup choices separately with narrow, validated filters. Never buy items or message sellers.

## Example

Prepare either a typed filter or a native weight search. These are alternatives. Use the returned context and matching plan for one chosen search. The pair example requires both slots. Submit only after authorization. The recheck example prepares a preview. Use returned offer identities and include all components of the package.

Replace all example identifiers, groups, names, conditions and costs. These arguments never authorize a request. Each entry pairs a tool name with its arguments.

```json
[
  {"tool":"pob_trade_catalog","arguments":{"query":"maximum life","category":"accessory.ring","prefix":"explicit","limit":3}},
  {"tool":"pob_trade_filters","arguments":{"build":{"source":"live","token":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","group":2,"config":1,"weapon_set":1,"profile":"boss"},"context_id":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","budget":25,"currency":"div","weights":{"TotalDPS":1},"rules":{},"filters":{"Ring 1":{"category":"accessory.ring","stats":{"explicit.stat_3299347043":{"min":60}}}}}},
  {"tool":"pob_trade_weights","arguments":{"build":{"source":"live","token":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","group":2,"config":1,"weapon_set":1,"profile":"boss"},"context_id":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","budget":25,"currency":"div","weights":{"TotalDPS":1},"rules":{},"slots":["Ring 1","Helmet"]}},
  {"tool":"pob_trade_search","arguments":{"plan_id":"dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd","context_id":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"}},
  {"tool":"pob_trade_review","arguments":{"run_id":"cccccccccccccccccccccccc","budget":25}},
  {"tool":"pob_trade_recheck","arguments":{"token":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","currency":"div","budget":25,"packages":[{"offers":[{"run_id":"cccccccccccccccccccccccc","slot":"Ring 1","key":"eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee"}],"extra_cost":0}]}}
]
```
