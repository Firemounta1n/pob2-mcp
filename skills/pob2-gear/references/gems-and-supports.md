# Active gems, support groups and item effects

- Inspect each gem first. A meta skill can have other active skills in positions 2 and later. Preserve them when searching supports. Use `pob_support_gems` only for an actual support position. Check exclusions, cost, cooldown, area, trigger conditions and other groups. Omit the index only for a confirmed free socket. Use `pob_full_dps` to check included effects and counts. Separate single hits, bursts, sustained output and actual overlap.
- In `pob_optimize_budget` use the existing group and gem position for any active gem, including a nested one. Pass level or quality without a name. Only support replacements take a name. Compare the parent and each payload independently. A zero delta for the parent says nothing about a payload's level.
- Use `pob_optimize_links` for complete groups. Lock supports required for activation, trigger generation and sustain by listing only replaceable `sockets`. Screen automatically, then include known interactions in an explicit candidate search. Check `exhaustive`, `truncated`, `improved`, cost and flags. Compare the correct skill part in every setup and replay the whole winning row. A high score alone does not establish a playable rotation.

For a level or quality upgrade verify the actual item or gem level, support count, attributes, available Spirit, per-use costs, and the affected weapon sets. Check for granted skills from equipment. Keep mandatory generation, sustain and activation supports locked. A disabled support, a missing grant, or an illegal duplicate can invalidate a high score.

Test gem level and quality independently, then together. Use `pob_optimize_budget` for individually priced changes and `pob_test_changes` for complete permitted changes. Check replacements using the exact item's text where applicable. If a candidate cannot be expressed as a valid change, label it a hypothesis.

- Use `pob_runes` for the actual item and socket, and `pob_uniques` to shortlist default templates. Check skipped candidates and constraints. Verify exact rolls and prices on trade when appropriate.
- Verify the final packages in `pob_test_changes`. Include removals, replacement gems and required travel in the same variant. Verify actual node changes, warnings, free points, attributes, resources and defenses. Never count an unavailable metric as zero.
