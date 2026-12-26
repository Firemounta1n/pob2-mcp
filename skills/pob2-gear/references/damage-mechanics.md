# Select a useful metric

Inspect `pob_context.mechanics` for traits, effects, damage, timing, resource costs and a suggested measurement. Verify these against the actual links. They describe the selected PoB effect. An absent value, a disabled effect and a numeric zero need different diagnoses.

| Evidence | First test | Common mistake |
|---|---|---|
| Hit or attack | AverageDamage plus actual speed, hit chance and costs | Scaling sheet DPS a second time |
| Multiple sequential strikes | AverageBurstDamage and strike windows | Counting simultaneous rolls as successive attacks |
| Persistent effect | TotalDPS, duration, contact, overlaps and renewal | Multiplying DPS by hit rate again |
| Triggered or secondary | Identify actual parent, event, cost and cooldown | Inferring triggers from a triggerable flag |
| Trap, proxy or minion | Inspect contributing effects, owner and count | Multiplying every effect by the displayed deployable limit |
| Damage over time | Check component, application rate, duration and stack rules | Adding DoT to a total already containing it |
| Utility or indirect skill | Trace requirements, resource supply or effect on the damage group | Ranking utility by direct DPS |

## When a selected skill shows zero

1. Check enabled gems, actual assignment, set validity, selected effect, skill part and stat set. Check the target. An unset Full DPS list is inconclusive.
2. Run `pob_full_dps` with an explicit inclusion list, initially one group at a time. Inspect each contribution and its count. A support can grant another damaging effect. Inspect the owner's costs and the time it can actually attack.
3. Carry the confirmed inclusion list in `build.full_dps_groups` into a fresh `pob_context`, then all related goals. Choose the metric `FullDPS` only if it represents that objective and the baseline agrees. The per-call `groups` option on `pob_full_dps` does not persist. Do not provide both lists.
4. Compare with the control, inspect warnings and check overlapping effects. If the model still cannot represent the mechanism, test a separately justified proxy and mark it conditional. Never promote an unrelated skill because it has a positive number.

- Trace native keys with `pob_modifier_sources` using the relevant hand, skill, player or enemy scope. Check evaluated conditions, caps and whole-passive estimates. Typed probes are independent global player bonuses. Replay full items for local affixes.

## Example

Indirect damage control on a saved build. Inspect the effects and reuse the exact resolved build including its saved digest. The quality control on gem 1 checks baseline propagation even when the change does nothing. The second option assumes gem 2 is a nested active skill that can gain a level. Verify the actual socket and use level without name. These are independent hypothetical tests with zero cost. Price any real changes separately.

Replace all example identifiers, groups, names, conditions and costs. These arguments never authorize a request. Each entry pairs a tool name with its arguments.

```json
[
  {"tool":"pob_full_dps","arguments":{"build":{"source":"saved","name":"Example","group":6},"groups":[6]}},
  {"tool":"pob_context","arguments":{"build":{"source":"saved","name":"Example","group":6,"full_dps_groups":[6]},"metrics":["TotalDPS","FullDPS"],"rules":{}}},
  {"tool":"pob_optimize_budget","arguments":{"budget":0,"goals":[{"build":{"source":"saved","name":"Example","group":6,"full_dps_groups":[6]},"metric":"FullDPS"}],"options":[{"key":"quality-control","cost":0,"changes":[{"op":"skill","group":6,"gem":1,"quality":19}]},{"key":"payload-level","cost":0,"changes":[{"op":"skill","group":6,"gem":2,"level":21}]}],"max_picks":1}}
]
```
