# Inspect and compare builds

[Documentation](README.md) · [Tools](tools.md) · [Combat conditions](combat.md) · [Upgrade planning](optimization.md)

## Saved XML

The server reads XML metadata directly and runs the installed Lua engine in a child process for calculations. It stubs rendering and input. No changes to the installation are needed for Standalone. Supply names from `pob_builds` without extensions. Only XML files directly in the selected directory are listed.

For example, pass these arguments to `pob_compare` after replacing the example name. Read `stats` first to choose a metric available for the selected skill.

<!-- example pob_compare -->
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

## Detached reports

Check `pob_status.reports` first. All calculation reports use the same `build` selector. The default installation can read saved builds. A character cache requires `--character`, a matching `sha256` and a group or skill. A live build requires `--live --trade` and the latest token. This uses the existing export bridge without a market request. Calculations run in a separate worker, even for an open build. Reports never save, patch PoB or select a GUI tab.

Start with `pob_compare_builds` and check both selections and the active configurations. A target takes a saved name or the complete PoB2 clipboard code in `code`. The latter is decoded locally with a 16 MiB XML limit. A target may also specify `sha256`, `skill` or `group`. No URL, archive or game planner file is fetched or interpreted as a complete PoB build.

<!-- example pob_compare_builds -->
```json
{
  "build": {"source":"saved", "name":"Current"},
  "target": {"name":"Reference"},
  "section":"nodes",
  "metric":"TotalDPS"
}
```

- `overview` reports raw differences between independent setups. Check `config`, custom modifier warnings and skill parts before drawing conclusions. Numeric gaps have different units.
- `items` and `jewels` try same-slot replacements. Missing slots and inactive weapon sets can prevent an estimate. A replacement still needs a requirements check.
- `nodes`, `skills`, `supports` and `config` use [CompareTab](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/dev/src/Classes/CompareTab.lua) for independent estimates. Nodes exclude travel. A new group is considered alongside existing groups. A support may be appended without removing another one. Missing deltas are unscored. Never add independent effects together.

Use `pob_power_report` to recheck a whole route with the [Tree calculator](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/dev/src/Classes/CalcsTab.lua).

<!-- example pob_power_report -->
```json
{
  "build": {"source":"saved", "name":"Current", "group":1},
  "metrics":["TotalDPS","AverageDamage","TotalEHP","PhysicalMaximumHitTaken"],
  "distance":3, "scope":"common", "mode":"unallocated", "sort":"per_point"
}
```

Choose numeric metrics from the selected skill. `single` is the effect of the node alone and `delta` includes the path. Positive values are gains after the action, including in `allocated` refund mode. Scope `active` also admits specialized paths for the active weapon. Refund estimates exclude mixed point pools and socket dependencies. Check choice nodes separately. Use an English name fragment or numeric ID in `query` to narrow the scan. Pagination applies after ranking. Check `truncated`, `skipped`, selection and warnings before recommending a result.

Run `pob_test_changes` with that same build, a `metrics` list and a `variants` array of action arrays. Each starts from the original build. Check `allocated`, `refunded`, their set numbers, `missing`, attribute and resource flags, and point budgets. This is especially important when PoB automatically adds travel or removes dependent nodes. Use separate calls for mapping and boss conditions.

The optional build overrides `config`, `weapon_set`, `stat_set` and `part` use one-based selections. Inspect `pob_weapon_sets` before selecting a weapon. An explicit `weapon_set` fails if PoB switches away from it. For a hypothetical shared loadout only, `"weapon_set":2, "assume_weapons_from":1, "group_sets":{"8":[2]}` simulates the first set in the empty second set and assigns group 8 to II only. Results echo these assumptions. Nothing is inferred about the player's actual hotkeys. Inspect `pob_breakdown` with no key first, then pass an exact key such as `Life`. The Calcs tab can have a different buff mode from MAIN.

For `pob_anoints`, the baseline includes the current enchant. The preview replaces the first anoint. Check skipped names, recipes, crafting restrictions and prices separately. Some older PoB releases lack individual report APIs. In that case the server returns an explicit unavailable error.

## Single-slot reports and planner comparisons

For `pob_support_gems` choose a group and the one-based gem index to replace. The example below assumes the second gem is a support. Check the effect first. Meta skills can contain other active gems in later positions. In `pob_optimize_budget`, pass only the existing active gem position plus level or quality for those effects. A named replacement requires a real support position. Omitting `socket` in the support search assumes an unlocked free socket. A full group requires an explicit replacement.

<!-- example pob_support_gems -->
```json
{"build":{"source":"saved","name":"Example","group":1},"socket":2,"metrics":["TotalDPS","TotalEHP"],"limit":10}
```

Inspect the old gem, exclusions, resource costs and flags for side effects like a longer cooldown. Repeat for other skill parts and check the final combination with `pob_test_changes`. The first metric controls ordering. Check `truncated` before treating any scan as complete.

For `pob_runes`, use the exact equipped slot name from PoB and the one-based socket number. The default `kind="runes"` includes both runes and soul cores. To restrict to cores, use the following arguments.

<!-- example pob_runes -->
```json
{"build":{"source":"saved","name":"Example"},"slot":"Weapon 1","socket":1,"kind":"SoulCore","metrics":["TotalDPS","Life"]}
```

For `pob_uniques`, omit `socket` and `kind`. Inspect the default variant and verify actual item rolls, sockets, requirements, availability and price separately. These tools run locally without contacting trade.

For `pob_full_dps`, omit both group lists to read the current selections. Use `build.full_dps_groups` such as `[1,3]` to carry an explicit list into a report and subsequent optimization. The single-call `groups` argument still works alone. Inspect the returned effects and counts. Check overlap, cooldowns and trigger rates before using the total. Full DoT and burst are separate measures.

For a game plan, start with `pob_planners`. Pass a returned `filename` and `sha256` with `build` to `pob_compare_planner`. Inspect `overview`, then request `section="nodes"` and `section="skills"`. The optional directory accepts direct UTF-8 `.build` files up to 2 MiB. A changed file requires a fresh digest. A PoB engine without native ImportTree and ImportSkills reports `planner_import_unavailable`. Review duplicates, unresolved attributes, disconnected paths and any manual set III hints. A game plan alone cannot supply the author's equipment, DPS or configuration.

Some local exports use the note `Только III · вручную` on a shared node or a plain Russian attribute hint such as `Сила +5`. The report keeps the encoded assignment, shows the hint separately and counts matches with the base in `tree.manualSetMatches` and `tree.manualAttributeMatches`. A structural difference can reflect this encoding even when the player's allocation matches the hint.

## Character cache and build constraints

With `--character`, call `pob_character` without arguments to inspect skills and the cache timestamp. It reads `poe_api_response.json` from the PoB directory. A character list or incomplete response cannot be simulated. The worker imports passives, recalculates equipment permissions, imports gear and checks the primary slots. It runs in a separate process and leaves the editor and saved files alone.

For stats, supply a unique enabled gem name in `skill` or a one-based `group` from the response. For example, use `{"section":"stats","group":2,"rules":{}}` if the intended skill is in group 2. Pass a saved name in `compare_saved` to check the saved level, league and differences in equipped item text. This comparison does not check the tree or combat configuration. To test changes separately, pass the returned `sha256` and a [change batch](#change-batches). Reinspect after a cache change. The local export may be older than the character in game and does not include unsaved editor changes.

With Live, Trade and Character enabled, `pob_character_refresh` takes the current live token and asks PoB to refresh its usual cache. It requires a matching character and league in the cache or character list and the open build's last import. This replaces the local API response, even with build edits disabled. Only request a refresh explicitly. Inspect `pob_status.live.characterRefresh` until the matching request completes. If it fails or remains unconfirmed, check the cache before deciding what to do. Never automatically resubmit.

On 0.27.0 and 0.28.1 the worker uses the native quest nodes. It resolves choices by API ID, including the two identically named Goddess of Justice options, and checks the chosen variants after reloading the XML. `questRewards.source` is `passive_tree` and the keys in `mapped` use the tree's reward names. Check `unresolved` before relying on totals. Unknown choices stay unresolved. The worker never adds legacy configuration bonuses to native nodes.

On 0.26.0 the worker maps known 1.0 quest passives to equivalent configuration controls when `quest_stats` lacks campaign lines. Both paths affect detached imports and trade plans built from them. They leave the open editor and saved XML unchanged. See [the import issue](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/issues/2835) and the [RePoE data export](https://github.com/repoe-fork/dat-export).

Use `rules` with `pob_character`, `pob_calculate` or `pob_context`. Pass the same rules to a trade planner. `pob_trade_review` inherits them from the plan. An empty object checks elemental caps, attributes and resources. A chaos shortfall is reported on the baseline. A replacement must keep chaos capped if it was capped, otherwise it must preserve or improve the current total. Use `{"resists":{"Chaos":"cap"}}` to always require the cap.

- `resists` maps Fire, Cold, Lightning and Chaos to `"cap"`, `"ignore"` or a minimum uncapped value. Chaos Inoculation exempts chaos resistance. Losing it during a simulation is flagged. One life alone never implies immunity.
- `mana` and `spirit` accept `"auto"`, `"required"` or `"ignore"`. Zero pools are valid in auto mode. Negative unreserved values need investigation. Use `"life":"one"` to require one life.
- `minimums` sets final numerical thresholds such as `{"EnergyShield":5000}`. Trade planner `minimums` outside `rules` are individual item filters instead. Review returns `baselineFlags` and `excludedByReason`. A rule override applies only to that review.

## Change batches

Pass up to 64 operations. Use the tool schema for the supported config keys and exact types.

- `tree` takes a numeric node ID and `allocate`, `remove` or `attribute`. PoB can add a path or remove dependent nodes.
- `equip` takes a slot and either an inventory ID, zero to unequip, or English item text.
- `skill` takes a one-based group and optional gem position. Set `main`, change levels or quality, replace a gem by exact name or remove a support.
- `config` takes a `values` object for boss tier, shock, charges and other supported conditions.
- `sets` switches active set IDs in a separate batch. Preview always creates its own sets.
