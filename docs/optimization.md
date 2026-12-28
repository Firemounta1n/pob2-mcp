# Plan upgrades

[Documentation](README.md) · [Budget examples](budget.md) · [Tool reference](tools.md) · [Engine limits](engine-coverage.md)

## Start from a budget question

A player can start with one sentence, for example *I play this character, have 20 div, should I change gear, gems or passives?* The [upgrade workflow](../skills/pob2-gear/references/optimize.md) covers a saved build without any optional access. The same flow supports a matching live hero or cache. Live market submissions still require explicit search permission. No separate skill installation is necessary.

For a broad review, match the character and league before choosing a reference. A web-enabled client can [compare the ascendancy on poe.ninja](../skills/pob2-gear/references/build-analysis.md) using `pob_guide(topic="build-analysis")` for guidance. Check popular setups, DPS leaders and affordable peers separately. Include the armour and jewellery needed to keep the build viable. For a narrow question or offline review, work directly from the selected build.

- After `pob_status` call `pob_guide(topic="optimize")`. For one exact example use `pob_guide(tool="pob_optimize_links")`. Every command, including optional actions, has a schema-tested template and result guidance. Registration, readiness and permission are separate.
- `pob_context` exposes passive point estimates where available. Treat projected points and zero checked combinations as unresolved. Read the [budget decision](../skills/pob2-gear/references/budget.md) before ranking purchases.
- Re-optimize after proposed equipment via the optional [after_equipping parameter](../skills/pob2-gear/references/second-pass.md) without a save or a live edit. Compare the entire package on the original. Use the [player answer and progress check](../skills/pob2-gear/references/player-answer.md) to identify missing work and explain the result.

## Compare equipment with free changes

Start with `pob_analyze_gear` on the same `goals` as the budget report. Review the active item set, free placements, affix controls and search directions. These local plans make no trade requests. Use `after_equipping` for items already acquired since the last import. For gear, `pob_optimize_budget` includes owned ring placements by default. Inspect `current.best.gainVsFreePercent` per goal, `coverage.slots` and `truncated` before using any candidate. Locked positions, missing prices and unsupported modifiers require separate checks.

Read [the equipment checklist](../skills/pob2-gear/references/equipment.md). Use the same goals and original source for the [final replay](../skills/pob2-gear/references/second-pass.md).

## Compare gems, passives and priced options

These read-only reports use the same local PoB engine. No prices are fetched and no changes are saved. The reports assume the selected combat configuration. Keep map and boss conditions separate and check resource sustain, activation requirements and trigger rates in game.

### Whole support groups

For `pob_optimize_links` the first metric is maximized. Omit `sockets` to try all enabled socketed supports. Provide a list of replaceable gem positions to lock everything else. The main gem is position 1. Existing gem instances retain levels and quality. New supports use the PoB default level and zero quality.

<!-- example pob_optimize_links -->
```json
{"build":{"source":"saved","name":"Example","group":1},"metrics":["TotalDPS","TotalEHP"],"sockets":[2,3],"candidates":["Rapid Casting I","Rapid Casting II","Controlled Destruction","Pierce II"],"minimum":{"TotalEHP":500},"maximum":{"ManaCost":50}}
```

- In specified mode, give up to 32 exact English names. The pool also contains the existing supports. The calculator chooses which positions to replace and which new gems to insert. One ordering is tested per distinct combination. `exhaustive` only refers to this pool, the chosen sockets and `max_changes`. The current setup appears separately in `baseline`.
- In automatic mode omit `candidates`. The first pass tries each candidate in a single position, preferring a matching family. A second pass recomputes combinations of the shortlisted gems. A gem that only works after another swap may be missed. Repeat with explicit candidates for those interactions. `exclude` only blocks new gems.
- The default protects area radius, duration and cooldown. Use `allow_tradeoffs=true` to inspect sacrifices. Bounds can refer to metrics or reported costs. A call stops after `max_trials` (default 1500, maximum 3000) or its time allowance. Inspect `screenedOut`, `shortlist`, `checked`, `planned`, `exclusions`, `truncated` and `improved`. Replay the returned `changes` together in a single `pob_test_changes` variant.

### Common passive points

With `pob_optimize_tree`, pass 0–3 available `points` and a `max_refund` of 0–3. One common route up to three points long is tested per proposed change. Both budgets cannot be zero. This example spends one assumed free point and allows one refund.

<!-- example pob_optimize_tree -->
```json
{"build":{"source":"saved","name":"Example","group":1},"points":1,"max_refund":1,"metric":"TotalDPS","additional":[{"build":{"source":"saved","name":"Example","group":2,"config":2},"metric":"AverageHit","weight":2}],"protect":[1234],"rules":{"minimums":{"Life":1000}}}
```

Identify essential nodes with `protect`. The search excludes choices, sockets, keystones and specialized paths. Power Report estimates select up to 12 packages. Each proposal is replayed in every setup on one frozen snapshot. Read actual point changes, per-goal deltas, warnings and rejected counts. A weighted gain can hide a loss on one setup. Verify free points and existing overspend warnings before changing the tree.

### Shared and specialized routes

Use `pob_weapon_sets` first. Choose one meaningful skill, stat and configuration per unlocked set. Use `pob_power_report` with `scope="weapon"` to inspect paths for just that set, including specialized branches starting at shared nodes. Use `pob_optimize_weapon_tree` for combined swaps. This illustrative setup prioritizes clearing, then boss damage, then the speed of a utility attack.

<!-- example pob_optimize_weapon_tree -->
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

### Priced packages

With `pob_plan_upgrades`, use one to three `goals` referring to the same saved build, cached character or live token. Vary groups, stat sets, configurations and weights. Supply one option per listing or whole set of support changes, priced in one currency. This illustrative price is arbitrary.

<!-- example pob_plan_upgrades -->
```json
{"goals":[{"build":{"source":"saved","name":"Example","group":1},"metric":"TotalDPS"}],"budget":5,"currency":"div","options":[{"key":"support-A","cost":1,"changes":[{"op":"skill","group":1,"gem":2,"name":"Rapid Casting II"}]}]}
```

Use the complete item text or an inventory ID for an equip change. Take a support alternative directly from a verified `pob_optimize_links` row. Include a goal for every changed support group. Reusing an option key fails validation. Alternatives aimed at the same slot or group are mutually exclusive. Include free options at cost zero. At most ten options and sixteen affordable packages can be compared. `max_picks` defaults to two and can range from one to three.

Each package is recalculated in every setup. By default no goal, duration, radius or cooldown may deteriorate. A goal can explicitly permit a `max_loss_percent`. Weights indicate priorities across percentage changes. The resulting score is dimensionless. Read `frontier` for the cheapest improvements at successive score levels and `rejected` for constraints. A timeout returns no ranking. Verify live trade prices separately.

## Check modifiers and jewels

1. Use [modifier sources](modifiers.md) to identify the relevant native modifiers, applicability and remaining headroom. Check individual global probes in each skill and configuration. Verify actual gear separately.
2. Use [jewel optimization](jewels.md) to compare free rearrangements and priced jewels across the allocated sockets. Check locked nodes, search coverage, goals and verified placements.
3. Use `pob_optimize_trade` with the optional `rotation` argument to replay eligible packages. This preserves static constraints and tests complete equipment on the same frozen build. Read the [trade rotation example](trade.md#trade-rotation-replay) before using its scores.

## Make a spending decision

1. Compare complete activations, prorated damage and modeled strikes in `pob_simulate_rotation`. Inspect the strike sources and the moments where the choice changes.
2. Compare a new socket plus its jewel against ordinary passives with `pob_optimize_socket_paths`. Confirm the points available in game before using a projection.
3. Give `pob_optimize_budget` completed gear searches and priced alternatives. Check the best free option, achievable upgrades and the next savings threshold. This screen uses static metrics. Replay gear finalists with `pob_optimize_trade` and the same rotation before relying on short bursts.
4. After confirming the player's search request and budget, use `pob_trade_recheck` to reprice the shortlist. Missing listings remain unconfirmed. Verify availability and the full cost again before buying. No tool makes purchases.

Review the [socket path examples](socket_paths.md), [shortlist checks](recheck.md) and [player answer](../skills/pob2-gear/references/player-answer.md) before reporting a recommendation.
