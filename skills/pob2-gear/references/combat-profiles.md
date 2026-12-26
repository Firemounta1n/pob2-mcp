# Hold conditions constant

Keep the source identity separate from selection. Profile analysis takes a small source object with source, name and sha256 for saved XML, token for live, or sha256 for cache. Select a group and optionally a named effect. Inspect the returned hero. Use advanced set, part and stat selection in `pob_context` and downstream reports.

- When `pob_status.profilesEnabled` is true, use `pob_config_analyze` with a `build` object. Use `source=saved` with a name, `source=live` with a fresh token, or `source=character` with SHA-256 and skill or group. Check the returned hero, group, weapon set and active part. Repeat after changing skill, equipment, passives or sets.
- Read `effective` separately from the input checkbox. Distinguish providers, dependent modifiers and skill thresholds. Use `pob_config_suggest` to identify meaningful single-field changes. A visible field, a passive bonus or a large delta cannot prove uptime. Keep charge spending, debuff consumption and mutually exclusive states separate.
- Find the selected action in `mechanics.skills`. Trace `requires` and `consumes` back to available `produces` entries. Check the weapon set, blocked gains, conditional events and competing drains. Check each profile's `setup` for preparation order. A consumed effect needs a fresh application before it can count again. Separate player, proxy and minion effects.
- Run `pob_config_compare` with `rules={}`. Report the current setup, reference baseline, mapping, one prepared boss use and conditional burst. Compare like targets. Explain `warnings`. Treat a profile with `unmet` as a reference only. Never present peak or single-use damage as sustained rotation DPS.
- Pass confirmed `assumptions` by profile using `adjustable` keys or the bounded override from `mechanics.charges`. A manual charge count assumes its own source. Compare variants when a swap, hit sequence or debuff magnitude materially changes the recommendation. Check minion metrics and costs where relevant.
- Only on request, if `profileCopies` is enabled, call `pob_config_apply` with the same assumptions, a saved or character digest and an unused `new_name`. Verify the new sets. Keep the current editor untouched. Never guess quest rewards from skills or level.

## Pass conditions to optimizers

1. Use `assumptions` keyed by profile in `pob_config_compare`.
2. Select `build.profile`. Copy the original request's flat `assumptions[profile]` into `build.overrides`. The output settings can contain derived effects and internal fields like `enemyIsBoss` that cannot be passed as overrides. Use `build.combat` for explicitly confirmed additional settings. Never repeat a field in both. The explicit layer runs last. A profile can change automatic effects when providers change.
3. Resolve one `pob_context` per scenario. Verify the effect, enemy, configuration, selected set, and baseline. Keep a supplied skill name when a group has several effects. Use the same `build` for every comparison under those conditions. Restore the current token on a live build. Keep `contextId` for market planning. Do not rank conflicting baselines.
4. Re-run the context after changing equipment or scenario. If the target, part or active group differs, resolve that difference before comparing numbers. The profile helper may use different active selections from a detached override. Never assume a profile switch changes the skill group.

- Carry confirmed conditions into each detached report and goal using `build.combat`. Keep them identical for the baseline and replacements. If the player has established Momentum, use `momentumDamage: true` for supported groups. Never add its multiplier again. Show the difference between editor inputs and the simulated scenario.

## Example

If the recent-crit switch was verified adjustable, compare the boss profile against the same detached scenario. Keep overrides in subsequent calls under these conditions.

Replace all example identifiers, groups, names, conditions and costs. These arguments never authorize a request. Each entry pairs a tool name with its arguments.

```json
[
  {"tool":"pob_config_compare","arguments":{"build":{"source":"live","token":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","group":2},"assumptions":{"boss":{"conditionCritRecently":true}},"rules":{}}},
  {"tool":"pob_context","arguments":{"build":{"source":"live","token":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","group":2,"config":1,"weapon_set":1,"profile":"boss","overrides":{"conditionCritRecently":true}},"metrics":["TotalDPS","TotalEHP","SpiritUnreserved"],"rules":{}}}
]
```
