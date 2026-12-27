# Spending priorities

## Read the decision before the ranking

`current.best` is the strongest affordable positive score. It may still be a poor purchase. `decisionBasis.extraScorePoints` subtracts the best free score (or zero) from it. The default `step_percent` is **5 percentage points of weighted score**. Example — free +10%, paid +13%, difference 3 points. Keep the free path or save. This threshold is adjustable. It is not a DPS gain or an exchange rate.

| decision | Action |
|---|---|
| keep / free | Keep current gear or take the verified free option. No paid cost. |
| save | Explain nextStep, saveFromNow and saveAfterCurrent. The latter assumes buying current.best, even if the decision is to skip it. |
| review_upgrade | Verify the actual rolls, re-price, [rerun the affected searches](second-pass.md) and check the whole bundle. |
| manual_review / incomplete / replay_only | Explain the missing evidence. Withhold a paid recommendation. |

`current.left` describes the candidate. When skipping the purchase the player's funds remain intact. Use `current.replay.changes` for the tested affordable candidate, subject to the per-variant limit. For a free alternative reconstruct the exact options by `bestFree.keys`. Do not price an unowned gem at zero. Rank only known costs. Test unpriced changes separately and state the missing price.

Use one current budget and one currency. Choose goals and weights with a clear meaning. Give separate skills or parts their own resolved contexts on one revision. A floor of `max_loss_percent: 0` preserves the primary metric for that goal. Also protect utility, resource availability and defenses. A shortlist is not a proof of the market optimum.

- Run the [equipment review](equipment.md) first. Use `pob_optimize_budget` for free changes and several price tiers. Include real weapons, armour and jewellery, jewels, gems, supports and rune costs where relevant. Report constraints and gaps in coverage. Replay timed finalists when possible. Keep archived and unparsed offers out of current buying recommendations.
- In 0.17, `auto_positions` defaults to true for gear. Read `freeReplay`, `relativeTo`, `current.best.gainVsFreePercent` in goal order, and `coverage.slots`. If a staged item is already owned, reuse `after_equipping` in both calls and exclude its cost. Confirm every selected move with one combined replay. Check destination slots and keep original receipt slots for rechecks. When slot-specific rune preparation or fees lock positions, run the other side separately.
- Use `pob_plan_upgrades` with verified item texts, support alternatives and same-currency prices. Keep one key per listing, include free improvements, and inspect `frontier`, exclusions and per-goal deltas. State the weights and assumed conditions. A weighted score is separate from DPS. Report when keeping the current setup is preferable.
- For completed trade runs use `pob_optimize_trade` with the run IDs, one budget and one to three goals on the same live revision or character digest. Carry confirmed `combat` settings into each goal. Supply verified fees and any requested socket layout. Read `cache`, `coverage`, `truncated`, `replacedWarnings`, `manualReview`, `rejected` and `frontier`. Inspect the actual listing links and missing skills. Historical replay can test logic and cannot verify current prices. This report never triggers a new search.
- Verify the final packages in `pob_test_changes`. Include removals, replacement gems and required travel in the same variant. Verify actual node changes, warnings, free points, attributes, resources and defenses. Never count an unavailable metric as zero.

Use `pob_optimize_budget` tiers for the best free option, affordable single and mixed upgrades, then savings. Use `listing_key` for a priced jewel from a new socket route. Include that receipt and price the entire path once. Explain `nextStep`, `saveFromNow` and `saveAfterCurrent` when available. Do not assume resale income. For timed comparisons of gear use `pob_optimize_trade` with a tested rotation. Mixed static packages still require independent time checks.

Price all required components in the current league. Use `pob_trade_filters` for mandatory properties and `pob_trade_weights` to discover alternatives. Compare a single expensive upgrade with cheaper combinations. For two replacements pass both slots in `pair` with one shared budget. Recalculate the entire package together, including lost stats, sockets, supports, quality, anoint, runes, fees and respec currency. Avoid double-counting gear or assuming an unsold item will fund the purchase. Keep currencies separate unless a conversion was verified. For things the equipment search cannot price, use an authorized source or mark the cost unknown.
Lead with one next move. For each stage give prerequisites, what to keep, what to change in order, total spend, remaining funds, gain, downside and an in-game check before proceeding. Show the time of the price check and links. Cached listings may have sold or changed price. Do not buy, reserve or contact sellers.
Explicitly list what to farm for. For each costly dependency explain why cheaper substitutes fail, which cheaper items are worth keeping, the minimum acceptable rolls and the lowest verified price of a working package. Give the shortfall after today's purchases and a trigger for searching again. If the budget or prices are unknown, give a conditional priority and identify the missing inputs. Never invent a price floor from a capped search. Recommend saving when no affordable option improves the goal enough.

## Example

“25 div for bosses while preserving clear.” Groups 2 and 4 are illustrative. Here both use direct DPS, with triple weight for the boss. Reuse resolved builds and actual completed run IDs. Replace the estimated gem cost. Compare area, pace and uptime separately. A mixed package still needs a timing check.

Replace all example identifiers, groups, names, conditions and costs. These arguments never authorize a request. Each entry pairs a tool name with its arguments.

```json
[
  {"tool":"pob_context","arguments":{"build":{"source":"live","token":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","group":2,"config":1,"weapon_set":1,"profile":"boss"},"rules":{}}},
  {"tool":"pob_context","arguments":{"build":{"source":"live","token":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","group":4,"config":1,"weapon_set":1,"profile":"mapping"},"rules":{}}},
  {"tool":"pob_optimize_budget","arguments":{"goals":[{"build":{"source":"live","token":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","group":2,"config":1,"weapon_set":1,"profile":"boss"},"metric":"TotalDPS","weight":3,"max_loss_percent":0},{"build":{"source":"live","token":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","group":4,"config":1,"weapon_set":1,"profile":"mapping"},"metric":"TotalDPS","weight":1,"max_loss_percent":0}],"budget":25,"currency":"div","tiers":[0,10,25,40],"run_ids":["cccccccccccccccccccccccc"],"rules":{},"options":[{"key":"gem-21","cost":8,"changes":[{"op":"skill","group":2,"gem":1,"level":21}]}]}},
  {"tool":"pob_optimize_trade","arguments":{"goals":[{"build":{"source":"live","token":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","group":2,"config":1,"weapon_set":1,"profile":"boss"},"metric":"TotalDPS","weight":3,"max_loss_percent":0},{"build":{"source":"live","token":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","group":4,"config":1,"weapon_set":1,"profile":"mapping"},"metric":"TotalDPS","weight":1,"max_loss_percent":0}],"budget":25,"currency":"div","run_ids":["cccccccccccccccccccccccc"],"rules":{},"allow_tradeoffs":false}}
]
```
