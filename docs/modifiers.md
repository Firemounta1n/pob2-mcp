# Modifier sources and marginal gains

Use `pob_modifier_sources` to investigate one modifier in the selected PoB MAIN context. All calculations run on a detached snapshot. The tool shares the build selectors of `pob_breakdown`, including skill, group, stat set, skill part, combat inputs, configuration and weapon set. When borrowing weapons or assigning groups, inspect the returned `assumptions`.

## Discover modifier names

<!-- example pob_modifier_sources -->
```json
{
  "build": {"source":"saved", "name":"Example", "group":1},
  "scope":"skill",
  "stat":null,
  "query":"Stun"
}
```

Discovery lists candidate scalar modifier names before evaluating conditions. For example, `EnemyHeavyStunBuildup` is a modifier key. `HeavyStunBuildupAvg` is a calculated output. To investigate a final output, inspect its breakdown, then query the keys behind that formula. One key rarely explains the entire output. For example, check both FireResist and ElementalResist for a player's fire resistance. Check FireResistMax and ElementalResistMax for related cap bonuses.

## Explain a specific bonus

<!-- example pob_modifier_sources -->
```json
{
  "build":{"source":"saved","name":"Example","config":2,"group":1},
  "stat":"Damage", "scope":"skill", "query":"Momentum",
  "metrics":["AverageDamage","TotalDPS","Life"],
  "probes":[
    {"stat":"Damage","kind":"INC","value":10,"flags":["Spell"]},
    {"stat":"Damage","kind":"INC","value":10,"flags":["Attack"]}
  ]
}
```

With a specific stat, `query` filters source labels, slots, effects and IDs. `rows` includes the source, modifier kind, raw value, flags, condition tags and applicability in this calculation. A matched value comes from [PoB's native modifier store](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/dev/src/Classes/ModStore.lua). For simple conditions, `conditions[].value` shows the condition before negation. Reasons for exclusion distinguish flags, keywords and unresolved conditions, limits or a value of zero. A disabled skill or another effect missing from the selected store may leave no row.

- Choose `skill` for the common skill flags, `weapon1` or `weapon2` for a specific hand, `player` for the global player store, or `enemy` for the enemy store. A requested weapon context must exist. A hand and a numbered weapon set are separate selectors.
- `matched`, `candidates` and `combined` cover the entire key. The filter determines `total` and pagination limits `rows`. Combined MORE is a multiplier. INC is an additive percentage. Check OVERRIDE separately. Scalar modifiers only, without nested LIST payloads.
- `limits` reports available native player resistances, block, rage and charges. Look for overcap, missing resistance and removable charges. Inspect `missing` if an output could not be calculated.
- `probes` adds each typed player modifier independently on a fresh copy. This uses the [configuration modifier input](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/dev/src/Modules/CalcSetup.lua) and rebuilds MAIN. Scope and source filters do not restrict the added modifier. Use flags to scope it. Compare each result with the original. Check the precise native unit, kind and flag combination before drawing conclusions. A zero delta may come from rounding, a cap, flags or an unused modifier. A global probe cannot reproduce a local weapon affix. Test an actual item or support as a whole before recommending it.
- `measure_nodes:true` runs the [native passive calculator](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/dev/src/Modules/Calcs.lua) for matched ordinary passives on this page. The removal delta includes the entire node. Negative values indicate a loss from removing it. No path, dependency, point or refund validation is implied. Use the tree optimizer to confirm a legal change.

Requests accept up to eight output metrics, eight independent probes and 50 source rows per page, or 20 with passive measurement enabled. Treat measured effects as conditional on the selected configuration and check a second context before generalizing.
