# One upgrade question, one decision

With MCP 0.18 or later keep the initial `pob_status.audit.cursor`. Use the [recorded evidence workflow](audit.md). For a named reference call `pob_audit(scope="compare", reference=…)` on the appropriate pinned goal. For a character import inspect `importCoverage`. With a saved or live copy, pass `character_sha256` to the audit only after matching the cached hero, gear and time. Missing allocations are not spare points.

“I play [hero], have 20 div, what gear, gems or passives should I change?” Treat the amount as a ceiling for everything. Start the analysis now. Answer in the player's language. Ask only for a missing decision that changes the result. For a narrow question use just the relevant checks. No external skill files are required.

For a broad review, confirm the hero and league, then follow the [ascendancy comparison](build-analysis.md). Use `pob_guide(topic="build-analysis")` if you are reading this via MCP. Check the same league on poe.ninja before filtering for the player's skill. Separate popular alternatives, DPS leaders and realistic peers. Include the date, filters, counts and links. Offline, report the missing comparison and proceed with the player's build. Verify the reference's costs and model a transition on the player's actual gear. Treat an explicit per-slot range separately from a total budget.

## Establish two comparable baselines

1. Read `pob_status`. Match the named character and revision. Saved XML works offline via `pob_builds` → `pob_snapshot` for skills, equipment, configs and passives → `pob_context` with name and sha256. For the editor use the current token. For the matching cache use `pob_character` and its digest. Never replace the requested hero with another source. If identity is ambiguous, ask which one.
2. Check `pob_weapon_sets`. Resolve `pob_context` separately for boss and mapping using the actual groups, parts, configs and sets. Prefer verified player scenarios. Otherwise state assumptions, give both goals equal weight and preserve each, with `rules={}` plus required floors. Carry each returned build and rules forward. Restore the same token only for live.
3. Inspect mechanics, costs, missing stats and warnings. Resolve indirect damage via `pob_full_dps`. Compare startup from empty, the normal loop and prepared burst via `pob_simulate_rotation` if relevant. Explain the generator and what blocks the next use. Never call burst damage sustained DPS.

## Find candidates before pricing

Use `pob_guide(tool="pob_optimize_tree")` or another exact tool name for exact example arguments and result fields. Choose the real metric and replace sample values. Keep a shortlist for both goals. For a complete review cover every applicable row, even if an early result looks good.

| Category | Test | Keep or stop |
|---|---|---|
| Passives | `pob_power_report`, `pob_optimize_tree` with refunds and protected nodes, then `pob_optimize_weapon_tree` for all unlocked sets | Start with zero extra points unless confirmed. Verify exact routes. Negative pointBudget.free, projected or point_budget requires in-game reconciliation before advice. |
| Gems | Test active level, quality and both with `pob_test_changes`. Use `pob_support_gems` then `pob_optimize_links` on replaceable supports only. | Protect enablers, nested actives and sustain. If checked=0, expand trials or specify candidates. Preserve the whole winning changes list. |
| Passive jewels | `pob_optimize_jewels` with owned placements first, then priced candidates. `pob_optimize_socket_paths` for a new socket. | Compare the best branch and socket including travel at equal net points. Check locks, requirements, assignment and manualReview. |
| Gear | Use [pob_analyze_gear](equipment.md) across all slots. Check owned permutations, controlled affix trials and multiple draft filters. Verify runes, anoints, uniques and alternative positions. | Compare single and joint purchases against the same free placement. Read slot coverage and identify missing searches, unsupported effects and limits. |

## Decide what to spend

- A request to find purchases within a stated budget authorizes the relevant **trade** searches via PoB for the matching live or cached hero. Use the same approval for pages and finalist rechecks within scope. A general build review alone does not authorize trade submissions. If trade is unavailable, give requirements, leave unknown costs unknown and withhold unverified purchases. Never invent listing prices.
- Feed verified costs and free changes into `pob_optimize_budget` as options or completed receipts. It ranks the supplied pool. Read **decision** before current.best. Compare bestFree and decisionBasis. Default 5 score points above free. Even review_upgrade needs checks. Give the saving target if nothing is worth buying.
- For a gear finalist rerun sets, tree, supports, jewels and timing with the same nonempty `current.replay.after_equipping`. Use the **second-pass** chapter. These are incremental gains on that equipment. Return to the original for final costs and joint verification.
- Replay A, B and A+B as separate `pob_test_changes` variants on each original goal. Include all prerequisites. Recheck resource costs, actual nodes and warnings. Replay specialized plans via `plans`. Never sum deltas. Only claim the best among checked alternatives. Inspect partialSearch and exhaustive even when truncated is false.
- Before answering, call `pob_audit` for the same pinned goals and original cursor. Include the exact changes, reference and hypothetical loadout when applicable. Check the returned gaps and alerts. Follow **player-answer**. Lead with one concrete action, its gain, cost, remaining funds and biggest downside. Include the exact slot or route, a fallback and a way to test it in game.
