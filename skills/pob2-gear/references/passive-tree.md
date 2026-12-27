# Passive points and socket opportunities

## Saved build examples

Replace the example revision and selections with the actual results from `pob_context`. The two weapon goals assume two unlocked sets and a utility skill in group 2. Add a third goal when unlocked. A utility metric must reflect that set's job. The socket trial assumes one verified point. Confirm the actual budget first.

```json
[
  {"tool":"pob_optimize_tree","arguments":{"build":{"source":"saved","name":"Example","sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","group":1,"config":2,"weapon_set":1,"profile":"boss"},"additional":[{"build":{"source":"saved","name":"Example","sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","group":1,"config":2,"weapon_set":1,"profile":"mapping"},"metric":"TotalDPS","weight":1}],"metric":"TotalDPS","points":0,"max_refund":1,"rules":{}}},
  {"tool":"pob_optimize_weapon_tree","arguments":{"goals":[{"build":{"source":"saved","name":"Example","sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","group":1,"config":2,"weapon_set":1,"profile":"boss"},"metric":"TotalDPS","weight":1},{"build":{"source":"saved","name":"Example","sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","group":2,"config":2,"weapon_set":2,"profile":"boss"},"metric":"TotalEHP"}],"points":0,"max_refund":1}},
  {"tool":"pob_optimize_jewels","arguments":{"goals":[{"build":{"source":"saved","name":"Example","sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","group":1,"config":2,"weapon_set":1,"profile":"boss"},"metric":"TotalDPS","weight":1},{"build":{"source":"saved","name":"Example","sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","group":1,"config":2,"weapon_set":1,"profile":"mapping"},"metric":"TotalDPS","weight":1}],"rules":{}}},
  {"tool":"pob_optimize_socket_paths","arguments":{"goals":[{"build":{"source":"saved","name":"Example","sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","group":1,"config":2,"weapon_set":1,"profile":"boss"},"metric":"TotalDPS","weight":1},{"build":{"source":"saved","name":"Example","sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","group":1,"config":2,"weapon_set":1,"profile":"mapping"},"metric":"TotalDPS","weight":1}],"points":1,"max_refund":0,"rules":{}}}
]
```

Read `pointBudget` in context, weapon sets and common-tree reports. For a deficit or a projected route, disclose the mismatch before any advice. Compare the paid and raw counts. A zero-net swap still requires verification across sets. `partialSearch` describes scope even if `truncated` is false. Use the complete jewel row's `changes` in the original order, including clearing occupied destinations. A multi-jewel permutation cannot be reduced to the first changed slot. Recheck a gear finalist with the [second pass](second-pass.md).

Use `pob_nodes` for an ID or a name fragment in the intended saved or live tree. Identify the exact route before refunding anything. Match IDs and class-specific effects. Check the complete route and the player's earned point budget.

- Run `pob_power_report` for nearby paths and allocated refunds. Inspect common and weapon points separately. Use the whole path including travel. Re-run for each relevant skill and scenario. Mention truncated or skipped candidates. Compare anoints via `pob_anoints` with the current amulet equipped.
- For a game planner target, use `pob_planners` and pass its filename and digest to `pob_compare_planner`. Read overview, nodes and skills. Resolve disconnected nodes, unknown IDs, attribute choices and manual set III hints before recommending refunds. Check `manualSetMatches` and `manualAttributeMatches` when notes encode choices. Never infer missing gear or DPS.
- For common routes use `pob_optimize_tree` with realistic free points, protected node IDs and map and boss goals. Review exact refund paths and the cost in defenses. Resolve baseline overspend warnings before suggesting a respec. State that coverage is local.
- For weapon trees inspect `pob_weapon_sets`, then use `pob_optimize_weapon_tree` with one goal per unlocked set in order, same snapshot and confirmed combat inputs. Use an appropriate utility metric for setup skills. Distinguish borrowed weapons from actual equipment. Protect enabling passives and check duration, stun and charge generation separately. Compare paid and native counts, the level estimate and in-game points. Only supply `bonus_points` for verified unmodeled rewards. Check `noRefund`, `rows`, `review`, the exact anchors and per-set deltas. Replay `plans` with identical goals and limits. Never mix rows or apply a hypothetical plan to the live tree.

## Jewels

- Use `pob_optimize_jewels` for free rearrangements before adding inventory ids, priced candidates or completed trade run IDs. Check allocated and locked sockets, unparsed originals, assignments, EHP, unique limits and coverage. Keep removals of unmodeled originals in manual review.
- Use `pob_optimize_socket_paths` to compare a jewel and all travel nodes with ordinary branches. Confirm available common points, refunds, attribute choices and locked nodes. Label added points as projections.

Compare the best verified branch, reallocating existing jewels and a new socket plus its travel at equal net points. A negative point estimate or an excess per weapon set requires reconciliation. Give the player an exact common/set refund sequence only after checking the whole proposal.
