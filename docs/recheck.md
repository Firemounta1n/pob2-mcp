# Finalist availability and price checks

Use `pob_trade_recheck` with `--live --trade` after ranking items in the same league, currency and build revision. It uses [PoB's Trader](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/dev/src/Classes/TradeQuery.lua) and the existing [bridge](../src/pob2_mcp/lua/market.lua). Only PoB sends marketplace searches. This tool cannot reserve or purchase items.

## Prepare

Keep the preferred package first and include up to two independently tested alternatives. For each offer, copy only the original `run_id`, `slot` and `key`. A moved jewel retains its original search slot. Add setup costs, changed runes and other fixed expenses once per package as `extra_cost` in the same currency. With the budget optimizer, copy each selected row's `recheck` object when it contains market offers. Replace the illustrative IDs and token.

<!-- example pob_trade_recheck -->
```json
{
  "token": "00000000000000000000000000000000",
  "currency": "div",
  "budget": 37,
  "packages": [
    {
      "offers": [
        {"run_id":"111111111111111111111111","slot":"Weapon 1","key":"2222222222222222222222222222222222222222"},
        {"run_id":"111111111111111111111111","slot":"Ring 2","key":"3333333333333333333333333333333333333333"}
      ],
      "extra_cost": 1.5
    },
    {
      "offers": [
        {"run_id":"444444444444444444444444","slot":"Weapon 1","key":"5555555555555555555555555555555555555555"}
      ]
    }
  ]
}
```

Preparation reads the original cache and writes local plan receipts. It sends no searches. For character-based searches also supply the current `character_sha256`. Use `link_locale` only with verified translations. A check can use up to four offers per package, eleven distinct offer references, six original runs and six native batches. The default is ten pages per query.

Inspect the returned `queries`, `budget`, `originalAgeSeconds`, `staleSource` and `check_id`. The usual query matches the original base, item level when known and up to six exact numeric rolls recognized by PoB. If these selectors are unavailable, the tool rebuilds the original slot search. Equal selectors for the same slot and original run share a query. Multiple queries for one slot use separate batches. The price ceiling is the requested budget, allowing a changed price to be found within that range. The initial `rows` show only original costs.

For selectors that include non-explicit modifiers, the query reuses the original slot search. Restricting every roll to the explicit group can hide the intended item. The original search may still miss a listing at its page limit. A result still needs matching item text and key.

## Submit once and check progress

After an explicit player request to search within the given budget, use the same `check_id`, latest live token, `submit=true` and optional `wait_seconds` (0–45). Any changed revision requires a new comparison. Native plans expire after 15 minutes. A durable receipt prevents duplicate submission of each batch.

- `pending` or `unconfirmed` — poll with the same `check_id` alone. An ambiguous timeout never causes a second submission.
- `needs_submit` — a remaining batch has no receipt. Continue the same check with `submit=true` and the token only when authorized.
- `failed` or `rejected` — inspect Trader state before taking further action. No package is selected.
- `complete` — inspect `coverage`, `selection`, `rows` and `run_ids`. Use only the fresh run IDs for another ranking. Avoid combining new and old prices.

The selected rank is the first package with all offers recently observed at a combined cost within budget. A positive observation requires the same source slot, bridge key and item text, including rolls. PoB's bridge can derive a key from text if no listing ID is available. The tool cannot establish seller identity. If a listing is repriced, the updated price and delta feed the total, remaining budget and price-filtered links for recognized rolls. Unchanged extras are the caller's estimate. Re-run the optimizer if a changed price affects which choice offers the best value.

By default, observations older than 120 seconds are marked `aged`. Pass `max_age_seconds` between 1 and 300 for the final review to adjust that window. The tool also excludes future timestamps, changed item text, conflicting prices and invalid rows. Missing results are `not_returned`. Listing limits, price ceilings, site visibility, filters and partial coverage can all cause a miss. Never infer a sale from a miss. Check the listing again before paying.

## Offline verification

Pass the original packages, token, budget, currency and `replay_run_ids` of completed receipts in one call. This compares the two cached observations without contacting PoB or creating a check. Alternatively, supply a previously prepared `check_id` and `replay_run_ids`. Use `allow_stale=true` on the initial call for a historical build revision only. A stale-source check cannot be submitted. Archive comparisons always have `state="replay_only"`, `selection=null` and `availabilityVerified=false`. Comparing the same receipts tests the workflow without establishing fresh availability.
