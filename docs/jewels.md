# Passive-jewel assignments

`pob_optimize_jewels` is a read-only report. It freezes one saved build, live trade export or authorized character cache. All goals must use the same source revision. Current passive jewels cost zero to reuse. The report never edits the tree, starts a trade request or assumes proceeds from selling a replaced jewel.

## Free moves

Pass the usual `goals` without other options to examine the existing jewels. Each position in `editableNodes` is an allocated passive socket. Rows contain an ordered assignment including previous and proposed keys, socket IDs, total currency cost, remainder, relative gains by goal and changes to other outputs. The unchanged build is the zero-cost reference. A zero-cost permutation may beat every purchase. An already allocated empty socket can receive a jewel. The number of filled sockets cannot decrease.

## Compare purchases

This illustrative call uses one hypothetical jewel and one unused inventory item. Set the build name, active groups, prices and IDs from the actual source.

<!-- example pob_optimize_jewels -->
```json
{
  "goals": [
    {"build":{"source":"saved","name":"Example","group":1,"config":2},"metric":"AverageDamage","weight":2},
    {"build":{"source":"saved","name":"Example","group":2,"config":2},"metric":"TotalDPS","weight":1}
  ],
  "budget": 3,
  "currency": "div",
  "candidates": [
    {"key":"owned","id":2},
    {"key":"example","cost":3,"text":"Rarity: RARE\nTest Jewel\nRuby\nItem Level: 35\nImplicits: 0\n10% increased Spell Damage"}
  ],
  "max_plans":240,
  "final_limit":6
}
```

- Specify one unique key per physical jewel. Give a candidate its total setup cost. Inventory entries require a positive unused item ID and zero cost. Include only sanitized English PoB item text for hypothetical or supplied items. Use distinct inventory IDs or cached listings for identical copies.
- With a live token or character digest, optional `run_ids` identify up to six completed trade receipts. Add a positive budget and currency. The cache reader checks the league, prices, slot caps, listing IDs and freshness. A cached search may contain up to 100 results per slot, depending on pages. Review `cache.partial` and individual capped or missing slots. Non-jewel slots are counted in `cache.skippedNonJewelSlots`. A listing returned for several sockets is a single candidate valid in any compatible socket. `allow_stale:true` permits historical comparison only. Filtered links require an availability and roll check before buying.
- `locked_nodes` keeps specified node IDs untouched. Unsupported originals are automatically locked. `review_unparsed_originals:true` allows hypothetical removal of old jewels with unknown modifiers. They cannot be moved to another socket. Any affected assignment is isolated in `manualReview` and excluded from automatic decisions and the price frontier. New unsupported candidates remain excluded.
- Defaults preserve each objective and Total EHP, utility metrics such as cooldown, radius and duration, and native resource, resistance and attribute limits. Use `max_loss_percent` per goal, `max_ehp_loss_percent`, `allow_tradeoffs` and `rules` to express intentional tradeoffs. Check status and build warnings for every weapon set. A positive PoB result cannot establish an unmodeled mechanic.
- [PoB item validation](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/dev/src/Classes/ItemsTab.lua) controls slot eligibility, including restricted sockets. [Native calculations](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/dev/src/Modules/CalcSetup.lua) recompute the full assignment and radius interactions. The optimizer enforces physical identity, native limits and one copy by title for uniques whose limit is unknown. A configuration that disables jewel limits is rejected. Charm and item sockets are outside this report.
- Up to 16 editable sockets, 150 distinct candidates and three weighted scenarios are supported. Small spaces are enumerated directly. A large search uses placement probes (up to 900) and a bounded beam, then screens entire assignments in PoB (up to 1,000). Up to 16 finalists per setup are equipped from fresh XML. Only these full replays contribute to ranking. Check `coverage`, `truncated`, `excluded`, `rejected` and `exhaustive` before using results. A timeout returns no partial ranking. Exhaustiveness is relative to supplied choices, current sockets and limits.
