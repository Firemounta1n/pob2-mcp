# Cross-category budget planning

`pob_optimize_budget` asks what to do with a current budget and how much to save. The report compares changes on one pinned character and up to three skill selections. It can run with only supplied options, only cached trade receipts, or both. The tool has no trade submission or save operation.

## Example

Replace the illustrative token, group numbers, run ID and prices. Each scenario must use the same source revision. In the example we have 15 divines and will consider saving up to 60.

<!-- example pob_optimize_budget -->
```json
{
  "goals": [
    {"build":{"source":"live","token":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","group":1},"metric":"TotalDPS","weight":2},
    {"build":{"source":"live","token":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","group":2},"metric":"AverageDamage","weight":1}
  ],
  "budget":15, "tiers":[5,10,25,40,60], "currency":"div",
  "run_ids":["aaaaaaaaaaaaaaaaaaaaaaaa"],
  "options":[
    {"key":"active-21","cost":9,"changes":[{"op":"skill","group":1,"gem":1,"level":21,"quality":20}]},
    {"key":"owned-support","cost":0,"changes":[{"op":"skill","group":1,"gem":2,"name":"Rapid Casting I"}]}
  ],
  "max_picks":3, "final_limit":16, "step_percent":5
}
```

- A saved build is supported for supplied options. Cached trade data requires a live or character source with trading enabled. Receipts must be complete, in the same league and currency. Use `allow_stale:true` only for historical experiments. Changed revisions produce `replay_only`. Age and availability need separate checks even if the build is unchanged.
- Cached choices include weapons, armour, jewellery and jewels. The optimizer uses the receipt's destination slot. Specify `slot_costs`, `listing_costs` and `runes` as in `pob_optimize_trade`. Price each manual option in full, including preparation. A manual item matching a cached listing must cover that listing and its required preparation. Use the same key for the same physical asset and do not duplicate manually supplied item text under alternate identities.
- Each option has one unique key and up to 24 operations. Specify one item (English PoB text or unused inventory ID), changes to existing support sockets, active gem levels or quality, common passive changes, or an indivisible combination with at most one item. Gem 1 can change level up to 21 or quality up to 23 in this report. Verify the proposed roll is obtainable. Supply a goal for each changed group. Preselect support options with `pob_optimize_links`.
- Use the `changes` of a verified `pob_optimize_socket_paths` row as one option. Copy its full `cost` and give the option a descriptive key. For a cached jewel also pass the original physical key as `listing_key` and include the corresponding run in `run_ids`. This preserves the source slot for repricing even when the new passive socket is elsewhere. Specify confirmed free common `points`, `max_refund` and any protected IDs in `protect`. Attribute changes must follow the explicit allocation of that node. Each package can include one tree plan.
- The budget report combines supplied choices with broad automated equipment search. It does not infer a skill upgrade's market price, unlock new support slots or discover new passive routes on its own.

## Reading the result

- `bestFree`, `current` and `tiers` summarize the best positive results among verified finalists. `bestEquipment` is one gear option such as a weapon, armour piece or ring. `bestSingle` includes other individual options, `bestBundle` combines several, and `bestMixed` spans categories. Match the chosen keys to `rows` for actual effects, costs, lost utility and trade links. Negative `left` in a row means it belongs to a future savings tier.
- `step_percent` is an absolute difference in weighted score percentage points. For a purchase now, the improvement must reach that difference over the best free option. `nextStep` gives the cheapest verified higher-cost frontier plan above the current budget that clears the threshold over the best affordable plan. `saveFromNow` assumes the current funds are intact. `saveAfterCurrent` assumes you bought the current winner, reuses only identical options and gives no resale credit. Review `unreusedCurrentKeys` for temporary or differently prepared items.
- The score uses each fully rebuilt package's relative gain under each goal. Current gear is the common baseline. Every finalist goes through a detached PoB calculation, including [slot checks](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/dev/src/Classes/ItemsTab.lua), [skill group processing](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/dev/src/Classes/SkillsTab.lua) and point accounting. Defaults preserve objective floors, cooldown, duration, radius, EHP, existing resource and resistance coverage. Review `goals`, `rejected`, `manualReview` and build warnings. Lost granted skills and unresolved original modifiers cannot drive the automatic recommendation.
- A search is bounded to three options per package, up to 1,000 screened market combinations and 24 fully replayed finalists per goal. Shortlisting reserves room for gear, tier winners, free and mixed alternatives. Larger inputs can miss interactions. Read `coverage`, `truncated` and `cache.partial` before making a claim about search breadth. A timeout discards the ranking. Verify burst timing, resource sustain and trigger uptime separately.
- `rows[].recheck` contains the original receipt references and all costs above the listed prices. For finalists with trade offers pass these objects as `packages` to `pob_trade_recheck` under the user's authorized budget. Recheck manual prices separately. No price in this report guarantees availability.
