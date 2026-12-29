# Recorded evidence and follow-up checks

Use this route for any class. Use a single relevant calculation for a narrow question. For a broad review the final answer needs an observed audit. Work in the same stdio connection. Never send a character export, account information or private receipt to an external site.

## Pin the review

1. Save `pob_status.audit.cursor` **before** the review. Read `pob_guide(topic="optimize")`. A process restart creates a new log. Re-establish the contexts if you reconnect. Keep the saved SHA, cached character digest or live token. Never interchange them.
2. Resolve `pob_context` per goal with the actual group, skill part, sets, configs, combat conditions, objective metrics and `rules={}` or the player's floors. Use its returned build verbatim, restoring the live token only to that same context. Prefer one boss and one mapping goal. Preserve goal order, weights, maximum losses and rules.
3. For each reference get the complete saved XML or PoB clipboard code. Pass `scope="compare"`, `reference` and the relevant pinned goal to `pob_audit`. This calls `pob_compare_builds` with `section="all"` on the first goal. Repeat for a different main skill when needed. This is mandatory for comparing two PoB builds. A game planner, link, rank or guide lookup cannot establish the differences.
4. Inspect the base and target selections, configuration and custom modifiers before the tree, items, jewels, skills and supports. All seven native categories are counted before paging. The preview is short. Use individual sections, offsets and limits for details. Inspect unscored mechanics separately. The raw DPS gap includes different conditions. Never add individual impacts.

For a confirmed matching character cache, pass its digest as `character_sha256` to `pob_audit` with `--character`. Check the cache, exported active spec and allocations kept by the native loader. Reserve any missing points until reconciled. A matching item name is insufficient to identify a character.

## Check the player's actual options

- Run `pob_reoptimize` with `goals` and `rules` to repeat the selected checks on the current loadout. If the client has a short timeout request a few steps at a time with `options.max_steps`. Continue from `nextOffset` as `options.offset` and set `options.expected_plan_id` to the first `planId`. Check the equipment fingerprint across pages. A page is not the final audit.
- Automatic gem controls vary stored level, quality and both together, sometimes downward. Interpret `sensitivityOnly` as a measurement. It cannot prove the existence of an upgrade or that a corrupted gem can be modified. The engine can keep a separate corruption bonus. Confirm actual level, ownership and quality on the imported gem.
- If native link analysis returns `activeGrant` (tree, item or other), the active skill has no independently editable base gem. Check the granting source and its level scaling. The audit marks level and quality inapplicable only on that confirmed group. It still requires actual support results and a replay when changing the source.
- To test a verified weapon plan with gems, put `{"op":"weapon_plan","refund":[...],"add":[{"id":123,"set":1}]}` first in a `pob_test_changes` variant. Use the actual plan from the weapon optimizer. Each pool must break even. Include attribute changes separately in the same variant. Keep the same list in `final_changes`. This operation is unavailable in editor tools. Test different ranges whenever damage or defence depends on proximity.
- Use `options.weapon_goals` for all unlocked sets in order. Include point limits and protected nodes. A deficit, missing grants or an assumed weapon assignment needs explicit reconciliation. Compare full paths and refunds at equal net cost, including a branch without a socket.
- When two objectives use one weapon set, the planner keeps the other sets fixed and repeats the native search with each selected group. Check the report for separate passes. Replay the same final point distribution on every goal before recommending a respec.
- Check link ownership, not just compatibility. Use `options.links` keyed by group for explicit additional candidates and replaceable sockets. A zero count, no valid rows, a truncated screen or no jewel probes cannot justify “nothing better”. Expand the pool, rerun directly or name the limitation. Test levels and quality separately and together with `pob_test_changes`. Check corruption separately. Test moving a support and its loss from the donor skill in the same package.
- Inspect every equipped slot, free ring and weapon layouts, current jewels, sockets, rune slots and anoint. For an unparsed item, replay the whole replacement and record what the engine misses. Rune, gem and anoint rankings do not establish ownership, affordability or availability. For a zero-purchase request use only confirmed owned copies, list respec costs separately and never initiate market calls.
- Supply `options.rotation` with actions, timings, resources and trigger assumptions where relevant. Check a single burst, sustained windows and costs. Run `pob_encounter` separately for explicit target windows. A Full DPS selection alone cannot establish simultaneous uptime.

## Mapping and Delirium

For an attack deliberately launched after a warcry, compare the same `build.combat.warcryMode="MAX"` on both loadouts. Also run `"AVERAGE"` and check activation without the buff. A cooldown support can inflate the apparent gain by changing PoB's average share of empowered hits. Inspect `InfernalCryUptimeRatio` and the real order of actions. The native MAX option applies a prepared-hit calculation even when the displayed average ratio remains lower. Treat sustained uptime and snapshotting as separate questions.

Select the actual damage part, target level, distance, charges and weapon set. Check the main effect, secondary effects, trigger conditions, stun and survivability separately. Use `build.combat.deliriousPercentage` for the installed PoB presets (0, 20, 40, 60, 80 and 100). A preset is a PoB stress test. Never extrapolate it to 200% in game or equate Deliriousness with monster Toughness without verified evidence. Compare time to kill against the same rare baseline, then isolate the incremental map modifiers. Identify assumptions about contact time and trigger uptime. Calibrate with observations on matched maps before claiming a clear speed.

## Recheck a changed loadout

For a priced review, follow [the trade route](trade.md) within permission and budget. Include `second_pass` in `pob_optimize_budget` to run a follow-up for an actionable gear finalist. An empty object requests defaults. Enter the original decision and any failures in the report. When the proposal is already staged or a client needs smaller batches, call `pob_reoptimize` directly with the exact `after_equipping` operations. It never submits market queries. Verify that every result uses the same loadout. No automatic purchase or saving occurs.

For each goal use `pob_test_changes` to replay the equipment alone and the final combined variant on the **original** build. Use the same ordered operations for each goal and include each objective metric. Reprice the final bundle once. Verify the exact market package just before recommending it, including changed prices. An offline calculation cannot prove availability.

Only wearable equipment can go in `after_equipping`. Include passive jewels in the jewel check and in the combined final replay. Treat any row with `issues` or `unparsed` locations as diagnostic. Report the affected slot and verify the actual modifier. Never turn an incomplete listing into a verified purchase by deleting a line. A separate hypothetical control without an unsupported effect can bound its impact. Label it clearly and retain the original result.

## Finish the review

When `unresolvedAugments` or `unverified_limited_augment` appears, check the exact socket contents against every active item. Some exports flatten a limited rune into a regular-looking modifier. Check the original identity, limit, binding and socket count before calling `pob_runes`. Replay an alternative without duplicate effects. A different rune is an additional expense unless owned. Never present an assumed socket layout as a verified listing.

Run `pob_audit` with `since` from the start, the pinned goals and the same rules. Use `free` for a broad owned review, `equipment` for a narrow gear audit or `upgrade` with the actual budget and currency. Include the reference for a combined comparison, `after_equipping` for staged gear, `final_changes` for the whole replay and `rotation_required=true` when timing affects the decision. Set `include_log=true` for the last 64 matching events. Inspect earlier counts and omissions.

The server keeps the last 512 relevant events in memory. It retains fingerprints and bounded coverage facts. It cannot observe direct scripts, other processes, external research, player inputs or prices verified elsewhere. Check `unbound`, `dropped`, `collectionErrors`, `gaps` and `alerts`. Missing or limited evidence calls for a targeted rerun or a conditional conclusion. An exact native replay and manual review of unmodeled dependencies remain necessary. The older `pob_guide(progress=…)` checks declarations only.

Report the best tested feasible option and an alternative, the baseline and final numbers per goal, activation conditions, uncertainty and opportunity costs. Keep a safe “do nothing” option. A complete audit describes the declared scope, never a global optimum.
