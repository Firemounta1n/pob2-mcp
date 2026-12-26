# Opening, repetition and secondary damage

- Use `pob_encounter` for timed comparisons. Model phases on one target. Separate complete burst counts, hit attempts and contact seconds from the number of cost payments. Use one recovery context per phase. State the assumed cadence and coverage, distinguish observed timings, and check trigger, charge and resource feasibility separately. Do not mix mapping and boss numbers into one fight.
- For sequences use `pob_simulate_rotation`. Compare empty and prepared starts on one pinned encounter config. Inspect the assigned skill groups, native requirements, conditional inputs and timings. Declare gains, contact, swap time and measured recovery explicitly. Each Glory pool uses its own group. Recheck status, blocked uses, payments, unfinished bursts and checkpoints for the original and each alternative. Replay a verified tree plan or replacement supports on the same sequences. Keep linear burst extrapolation separate and label unobserved timing, borrowed weapons, static buffs and missing triggers.
- For secondary effects use `pob_simulate_rotation` with `secondary:true` actions and explicit `triggers`. Compare a control first. Verify exact effect name, group, weapon, cost and trigger conditions. A triggerable flag alone cannot establish uptime. Mark `free:true` as an assumption for missing costs. Supply measured or hypothetical times, periodic opportunities, completion or expiry events. Use one hit, one independent rate, or one damage-over-time instance. Avoid double counting. Check `procs`, `extendedSeconds`, overlap, payment, blocked events and `byAction`. For chance, compare the same seed across repeated trials and use `distribution` separately from the first timeline. State assumptions about stuns, contact, leech and recovery.
- Compare completed damage, `strikeDamage` and the linear estimate in multiple windows. Check simultaneous hits and strike sources. Inspect `rows[].checkpoints` in a single simulation and `alternatives[].rows[].timing.flags` when comparing rotations. In `pob_optimize_trade` with rotation inspect `rows[].timingFlags` and `rotation.belowFloor`. Treat `review_timing` as conditional. Modeled timings need in-game confirmation.

Plan at least one control for the question. For a setup-dependent action compare the empty start, prepared start and the repeat after resources are spent. Keep environmental gains, incoming hits, actual kills, recovery, contact and attribution explicit. Use a constant seed when comparing a random sequence. State which activation times are measured. Inspect resource minimums, blocked actions and missing effects.

- For timed trade comparisons supply `rotation` to `pob_optimize_trade` with the same revision and tested combat inputs. Compare static scores, the control and the replayed score, including activations, costs, incomplete bursts and untested finalists. Never promote stale receipts or manual review to purchase recommendations.

## Example

One button paying per hit. Do not copy this mode to a burst, trap or persistent effect. Replace action names, setup and recovery with verified values.

Replace all example identifiers, groups, names, conditions and costs. These arguments never authorize a request. Each entry pairs a tool name with its arguments.

```json
[
  {"tool":"pob_simulate_rotation","arguments":{"seconds":5,"checkpoints":[1,3,5],"actions":{"attack":{"build":{"source":"live","token":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","group":2,"config":1,"weapon_set":1,"profile":"boss"},"mode":"hit"}},"rotations":[{"name":"Opening","opening":["attack"],"loop":["attack"]}]}}
]
```
