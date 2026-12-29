# Give the player a plan they can use in game

Write in the player's language. Lead with one next move and the reason. Keep technical evidence separate from the instructions. For an answer to a narrow follow-up, give only the requested change. For a broad question cover all goals and budgets in one usable guide.

## One screen first

- **Now.** Name the hero, what to keep, the first free test or purchase, when to stop, and the total remaining from the stated budget. If prices are unavailable, say what you can test now. Do not assign arbitrary spending caps to fill the budget.
- **Evidence.** Give the baseline and verified result for boss and clear in comparable conditions. Identify units, activation assumptions, duration, costs and the main downside. State the best checked alternative, why it loses and what would change that decision.
- **Before spending.** Show the exact dependency, required rolls, equipment slots, skill group, weapon set, passive route, locked sockets and replacement order. Give a clear in-game check and a reversible first step. Warn before irreversible steps.

## Shopping and progression

1. Give each requested budget and goal a path from the same starting character. Put shared steps once. In each later tier name what carries over, what is new, which consumables recur, extra spend, incremental benefit and loss versus the previous tier. Include the full total, leftover and next saving target. When a higher tier adds nothing to the stated goal, keep the cheaper package.
2. For each item give the exact slot, base, identifying rolls, price, quantity, time and verified listing link next to it. Keep the original English link alongside localized links when available. Separate a broad search from a verified replacement. If a listing disappears, give a tested fallback under the remaining cap or recommend waiting. Do not rely on resale.
3. For gems name the parent skill, actual position, old and new names, level, quality and socket requirements. For passives give names, orientation and refund order including travel. A node ID alone cannot guide a player. For jewels describe the socket and the item it replaces. Explain what happens to removed gear.
4. Distinguish owned, verified, hypothetical, archived and unavailable. Without live prices provide minimum requirements and a conditional ranking. A missing cost prevents a certified total. An old price does not establish a current floor. Never buy, reserve or contact sellers.

## Evidence before the final answer

On MCP 0.18 or later use [the observed audit](audit.md) in the same stdio process. Give the player the measured result, the main trade-off and only material gaps. Report failed comparisons, untreated gear, unexplained imported passives, partial pools, unverified listing prices and missing rotation conditions when they affect the decision. Avoid claiming a global optimum.

## Optional planning checklist

Supply only observations you actually made. Omit untried steps. Use `limited` for bounded checks, `blocked` for unavailable work and `not_applicable` only with a reason. Set `gear_changed` for an equipment finalist and `paid_recommendation` if you intend to suggest spending. The result checks your declared coverage. It does not read call history or certify an upgrade. Do not print the checklist mechanically.

```json
[
  {"tool":"pob_guide","arguments":{"topic":"optimize","progress":{"steps":{"identity":"checked","boss":"checked","mapping":"checked","tree":"limited","supports":"limited","market":"blocked"},"links_checked":0,"free_points":-1,"gear_changed":true,"paid_recommendation":false}}}
]
```
