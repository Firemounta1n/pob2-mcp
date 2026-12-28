# New passive sockets and ordinary branches

`pob_optimize_socket_paths` compares keeping the current tree, taking an ordinary branch, and opening one common passive socket with one jewel. It uses a detached copy of one build revision. Existing jewels stay in place. To move them between already allocated sockets, use [joint jewel assignments](jewels.md).

## Example

This illustrative character has one free common point, can refund up to two points, and already owns an unused jewel with inventory ID 2. The second jewel is a hypothetical two-divine purchase. Replace the build, skills, socket choices and prices with your own inputs.

<!-- example pob_optimize_socket_paths -->
```json
{
  "goals": [
    {"build":{"source":"saved","name":"Example","group":1,"config":2},"metric":"AverageDamage"},
    {"build":{"source":"saved","name":"Example","group":1,"config":1},"metric":"TotalDPS","weight":0.5}
  ],
  "points": 1,
  "max_refund": 2,
  "attribute": "Strength",
  "budget": 2,
  "currency": "div",
  "candidates": [
    {"key":"owned","id":2},
    {"key":"priced","cost":2,"text":"Rarity: RARE\nTest Jewel\nRuby\nItem Level: 35\nImplicits: 0\n30% increased Spell Damage"}
  ],
  "final_limit": 6
}
```

## Inputs and search limits

- Supply up to three goals on the same build revision, passive tree, point pools and sockets. Use the same confirmed combat conditions as the other optimizers. Goal weights apply to percentage changes. Each goal defaults to zero permitted loss.
- `points` allows 0–6 free common points. `max_refund` allows 0–3 refunded common points. At least one of these must be positive. Specify both from the actual character. Check `native`, `projected` and the build warnings. A projection uses the current level and gear, with the requested number of points available. It does not simulate other benefits of leveling.
- `protect` lists indispensable node IDs. `target_nodes` optionally narrows new sockets. Ordinary branches remain available for comparison. Leave `attribute` unset to skip socket routes that require choosing an attribute. Setting Strength, Dexterity or Intelligence applies that choice to each new attribute connector on the socket route.
- Supply unused inventory IDs, priced English jewel text, or `run_ids` of completed trade receipts. A receipt requires an authorized live or cached character, one currency and a positive budget. The report never submits a trade search. `replay_only` means the results are historical. Always recheck availability and prices.
- A node allocation follows a shortest common path from [PoB PassiveSpec](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/dev/src/Classes/PassiveSpec.lua). The search skips special connectors and removes only eligible ordinary branches. Protected nodes, weapon-specific allocations and existing sockets cannot be silently removed or reassigned.
- The search samples up to three eligible low-loss refund combinations per socket. It screens at most eight path and refund combinations against the supplied jewels, up to 900 placement tests per goal. `final_limit` selects 2–16 finalist slots including ordinary branches. Each finalist is rebuilt from the same original XML for every goal. The search is bounded and may miss longer alternatives or interactions between multiple new sockets.

## Reading the result

- Compare `bestByKind.keep`, `bestByKind.branch` and `bestByKind.socket`. A missing kind means no verified finalist of that kind. `rows` contains the highest scoring results up to `limit`. `frontier` lists the costs at which a verified package improves the score.
- Check `coverage.reachable`, `nearMissing`, `excluded`, `rejected`, `coverage.screenFlags` and `checked`. The point deficit in `nearMissing` assumes the configured refund ceiling. Actual eligible refunds can be fewer.
- Inspect `fromNode`, `allocated`, `refunded`, `pointsUsed` and the full `changes` list. A refund action on a branch root can also remove its dependents. Native validation checks the complete before and after node sets, socket inventory, grants, skill selection, point costs and configured stat constraints.
- To compare the plan with other purchases, pass the row's entire `changes` list and `cost` together as a single budget option with a unique option key. For a cached listing, pass its physical listing key from `row.key` as `listing_key` and include the same receipt. An inventory jewel has zero purchase cost. No sale credit is assumed.
