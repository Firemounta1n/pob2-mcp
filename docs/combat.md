# Combat assumptions, rotations and encounters

[Documentation](README.md) · [Build comparisons](analysis.md) · [Damage mechanics](../skills/pob2-gear/references/damage-mechanics.md)

Start with `pob_context` for the selected effect. Use combat inputs for one scenario, `pob_simulate_rotation` for event order and `pob_encounter` for phases with known counts. Check sustained costs and trigger conditions separately.

## Combat windows

Detached reports accept a `combat` object inside each `build`. This includes the selectors in link search, tree search, priced upgrades and encounters. It is separate from configuration profile assumptions and trade overrides. The worker selects the config, weapon set and skill first, then checks the inputs against PoB. Each variant keeps the same conditions. Removing a support removes its modifiers even when its condition stays true. Neither the saved XML nor the open editor is updated.

Use native boolean combat checks or bounded integer counters, up to 24 inputs. `enemyDistance` uses PoB units (10 per metre). The worker accepts `momentumDamage` for a skill with Momentum even when its checkbox is hidden. Only include conditions established for the chosen setup. Inspect `selection.combat` and avoid manually multiplying the resulting damage.

## Combat configurations

With `--profiles`, use the same `build` object across these tools. Choose a saved name, a character digest and skill with `--character`, or a fresh editor token with `--live --trade`. Live inspection uses the bridge's local export without sending a trade request. The active group is the default for saved and live builds. Select another enabled group by its one-based number or unambiguous skill name.

1. `pob_config_analyze` reports visible PoB options, the selected skill, groups, effective conditions and modifier thresholds. Inspect `mechanics.skills` for `produces`, `requires`, `consumes`, `blocked` and weapon set availability. The selected action has `selected:true`. A dependent passive or gem shows what benefits from a condition. It does not establish uptime.
2. `pob_config_suggest` measures independent changes against baseline, including supported counter limits and breakpoints. Only probes with a measurable change in the tracked stats are listed. Never add their deltas together.
3. `pob_config_compare` evaluates all four scenarios with optional per-profile assumptions and build rules. For example, when the indicated switch is adjustable, try this request.

<!-- example pob_config_compare -->
```json
{
  "build": {"source": "saved", "name": "Example", "group": 1},
  "assumptions": {"burst": {"conditionEnemyShocked": true}},
  "rules": {}
}
```

4. `pob_config_apply` requires `--profile-copies` or `--access all` alongside `--profiles`. Supply the same inputs, a current `build.sha256` and an unused `new_name`. It keeps the original config selected in the new build and reopens the serialized XML in a second worker to check the selected skill, sets and calculations before publishing. Live exports are for inspection only.

| Profile | Assumptions |
| --- | --- |
| `baseline` | Original target with managed temporary overrides cleared. Native effects, manual quest choices and custom modifiers remain in force. |
| `mapping` | Normal target, a recent kill when available, a single setup for charges and applicable counter or projectile breakpoints. |
| `boss` | Pinnacle target with the minimum supported charge count for one use and applicable resource thresholds. No forced kills. |
| `burst` | Pinnacle target with one charge setup capped by PoB, conditional peak counters and compatible short effects. |

### Reading mechanic dependencies

The worker reads active skill types, selected stat sets, applicable supports, modifier thresholds and calculated outputs. It inspects neutral inputs for each target so a checked box cannot supply its own evidence. The resolver follows supported conversions backwards from the selected skill. A producer must be available on the selected weapon set. When an earlier action spends a debuff to produce a resource, the debuff stays off for the next action. A hit from the selected skill cannot fund its own upfront cost.

Read each profile's `setup` in order within a resource, then review `settings`, `reasons`, `warnings` and `unmet`. A missing removable charge makes the calculation a reference only, even when PoB displays damage. Check the target level and pre-existing custom inputs. These are conditional snapshots before a use. They do not predict charge regeneration, weapon swaps, exact timing, target susceptibility or sustained DPS. Some builds will have identical scenarios.

The resolver recognizes structured charge grants, selected hit conversions, resource breakpoints, typed producers and consumers, certain repeated-hit conditions, triggers, compatible warcries and bounded counters. It leaves unsupported dependencies for review. A chance to shock cannot determine shock magnitude. Effects on another weapon set require a separate assumption. Player, minion and proxy effects are kept separate.

Overrides accept visible `adjustable` switches and bounded integer counts. For a charge count, use the field reported by `mechanics.charges[resource].override` within its limits. A positive count enables its parent switch. Explicit charge inputs assume an independent source. Quest choices, custom text and unknown limits cannot be set this way.

Resolve `build.profile` and a flat `build.overrides` with `pob_context` before either trade planner. A review keeps the bound profile and rules. To evaluate cached listings under different conditions, make a separate goal for the same source revision in `pob_optimize_trade` or `pob_optimize_budget`.

## Rotation simulator

Use `pob_simulate_rotation` when you know the intended buttons and want to compute the number of activations that fit. Use `pob_encounter` for pre-counted events. Both use a frozen PoB snapshot. The simulator never sends inputs to the game or changes the build.

The following illustrative setup assumes a successful setup hit grants three removable Frenzy Charges and that the second group has a native three-charge burst. Replace group numbers and conditions with those of the selected build. All actions require one source revision and encounter configuration.

<!-- example pob_simulate_rotation -->
```json
{
  "seconds": 8, "checkpoints": [3,5,8], "swap_seconds": 0.1,
  "actions": {
    "setup": {
      "build":{"source":"saved","name":"Example","group":1,"weapon_set":2},
      "mode":"utility", "gain":{"FrenzyCharges":3}
    },
    "strike": {
      "build":{"source":"saved","name":"Example","group":2,"weapon_set":1,
               "combat":{"useFrenzyCharges":true,"overrideFrenzyCharges":3}},
      "mode":"burst"
    }
  },
  "rotations":[
    {"name":"Empty start","loop":["setup","strike"]},
    {"name":"Prepared","initial":{"FrenzyCharges":3},"opening":["strike"],"loop":["setup","strike"]}
  ]
}
```

### Clock and activation rules

- An optional `opening` plays once, followed by `loop` until the window ends. Use a key, `{"wait":0.2}` or `{"action":"strike","on_block":"skip"}` in either. The default `wait` policy waits for cooldown or pool recovery and stops at an unsatisfied counter. `stop` stops immediately and `skip` moves on. An all-skipped loop stalls. No first-use swap. Later set changes take the supplied `swap_seconds`, default zero. No animation cancels or stored cooldown uses.
- A skill pays flat Life and Mana upfront. Recovery uses a single signed PoB rate throughout the action and until the next starts. Starting pools default to the first setup's unreserved caps. Scripts can set `life` and `mana`. Cap changes may discard excess resources. Incoming damage, leech and automatic on-hit recovery are outside this model. Supply measured `life_gain` or `mana_gain` per completed action if appropriate. Review additional costs in warnings.
- Timing uses the [PoB offence output](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/dev/src/Modules/CalcOffence.lua). Review `timeSource`. The duration of a complete burst is estimated from AverageBurstDamage divided by TotalDPS. WarcryCastTime takes precedence over a cooldown-limited Time. Supply measured `use_time` or `cooldown` where needed. Each `hit` counts one AverageDamage, `burst` one complete AverageBurstDamage and `utility` no damage. All pay once, even if cut short. The separate `linearBurstEstimate` prorates unfinished bursts as a sensitivity check only.
- `strikeDamage` credits the modeled strikes that have landed by each checkpoint. The [native skill model](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/dev/src/Data/Skills/act_str.lua#L24753-L24760) can supply a windup, attack speed and damage ramp. Simultaneous hits share one timestamp. Their combined damage is already included. Review `strikeSource` and `strikeWeightSource`. Equal spacing is an approximation. Unknown counts credit complete bursts only. Use `strike_times` as increasing fractions of an activation and optional `strike_weights` to test measured schedules.
- `dps` starts a persistent effect on completion using TotalDPS, native Duration or a supplied `duration`, and `contact` between 0 and 1 (default 1). The effect keeps its activation snapshot. Recasting the same socket group replaces the effect. Separate groups can overlap. Do not mix in Full DPS or count the same damage twice.

### Resources and buffs

- Counters start empty unless supplied in `initial`. `requires` checks a minimum, `spend` consumes upfront and `gain` grants on completion. Declare custom `pools` such as `{"Empowered":{"cap":3,"duration":8}}`. The entire stack expires together and refreshes on gain. Explicit gains assume a successful event. PoB's `facts.produces` alone never credits a resource.
- Required consuming charge skills pay the selected snapshot's removable count. A different actual count blocks that snapshot. For different charge counts precompute conditional cases with matching `useFrenzyCharges` and `overrideFrenzyCharges` (or Power or Endurance). Use higher thresholds first. The cap excludes minimum charges. A varying removable cap requires separate runs.
- Native [Glory](https://poe2db.tw/us/Glory) gates use the base skill even for a secondary damage stat set. For example group 8 uses `Glory8`. Gains must be supplied separately for each skill. One gain per completion, at least 0.5 seconds apart per pool. Decay begins 15 seconds after the last gain at two points per second. A non-banner active interval blocks further gains for that skill when duration is known.
- Each ability can have ordered `conditions` such as `[{"when":{"Empowered":1},"combat":{"conditionEmpowered":true},"spend":{"Empowered":1}}]`. Set the base combat input to false. The first matching threshold selects a recalculated setup and can spend additional counters. `disabled_groups` suppresses other skill groups on the detached copy. A matching case can replace this list with `[]`. PoB flags outside these rules stay fixed. A timer or named counter by itself grants no damage.

### Comparisons and diagnostics

Pass `alternatives` such as `[{"name":"Tree","tree_plan":<plan>},{"name":"Links","supports":[{"group":2,"gem":3,"name":"Rapid Casting II"}]}]`, replacing the placeholder with a verified plan from `pob_optimize_weapon_tree`. Use supported socket names for the actual skill. Each alternative independently replays the original schedules. Check tree point warnings, setup changes, `status`, `blocked`, `started`, `completed`, `firstCompletion`, `resources`, `checkpoints` and `timeline` before using damage deltas. A blocked or life-depleted run can still contain damage. Damage per second uses the entire requested window.

Limits are 12 actions, four scripts, two alternatives, 30 distinct native calculations including alternatives, 600 seconds and 1,500 steps per script. Timeline truncation only limits displayed events. A missing calculation or timeout fails the comparison. Treat results as conditional until event timing and availability have been checked in play.

## Secondary effects

`pob_simulate_rotation` accepts optional `triggers` alongside the original actions and rotations. All builds use the same event clock. PoB supplies the selected skill's stats and costs. The caller supplies event timing and conditions. Do not infer a heavy stun per hit, an actual kill rate, or an impact on the chosen enemy from a visible trigger.

The native regression fixture links Despair and [Imminent Doom](https://poe2db.tw/us/Imminent_Doom) in group 1. This example **assumes** the curse gets removed 0.25 seconds after casting. A cast alone cannot establish removal. Both skills share the group. Select the actual effect by its exact name.

<!-- example pob_simulate_rotation -->
```json
{
  "seconds": 2,
  "actions": {
    "cast": {"mode":"utility","build":{"name":"Example","source":"saved","config":2,"group":1,"skill":"Despair"}},
    "blast": {"mode":"hit","secondary":true,"free":true,
              "build":{"name":"Example","source":"saved","config":2,"group":1,"skill":"Doom Blast"}}
  },
  "rotations": [{"name":"One removal","opening":["cast"]}],
  "triggers": {"doom":{"event":"finish","source":"cast","delay":0.25,"effect":"blast"}}
}
```

| Event | Required input | Timing |
| --- | --- | --- |
| `finish` | `source` | Once after a completed manual action and its grants |
| `during` | `source`, `attempts` | Equally spaced opportunities during a paid manual use. Last one at its completion, before completion grants. A partial use can trigger. |
| `tick` | `source`, `interval` | One stream per active persistent instance, starting one interval after creation and strictly before expiry |
| `expire` | `source` | Once on natural expiry, including any extension. Refresh and eviction cancel pending ticks and expiry. |
| `at` | `times` | Chronological seconds from the beginning, independent of the player's animation. Use for measured or hypothetical encounter events. |

Rules target an `effect` declared with `secondary:true`. A rule can also grant counters via `gain`, grant flat `life_gain` or `mana_gain`, or extend a running primary. Example fragments for a build with three such actions follow. The fraction and limits here are illustrative.

<!-- fragment -->
```json
{
  "spawn":{"event":"at","times":[3,3.8,5.5],"effect":"satellite",
           "extend":{"target":"aura","fraction":0.2,"max_extra":1}},
  "ground":{"event":"expire","source":"satellite","effect":"pool"},
  "pulse":{"event":"tick","source":"aura","interval":0.15,
           "requires":{"buff":1},"chance":0.5,"cooldown":0.1,"effect":"bolt"}
}
```

- Each opportunity checks `while_active` and counter thresholds in `requires`, rule cooldown, then `every` and `chance`. Winning the roll starts the rule cooldown. At `delay` seconds later the effect selects its own condition, checks its own cooldown and pays once. A failed payment blocks the proc and all grants. No automatic retries. Source cooldowns, action time and recovery continue. A secondary never switches the active weapon. Its selected build is an explicit snapshot.
- Secondary player skills must be triggered or triggerable in PoB. A triggerable flag alone requires external evidence. Missing cost fields require an explicit `free:true` assumption. A reported positive cost cannot be waived. Unsupported proxies and recursive chains are rejected. See [PoB trigger handling](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/dev/src/Modules/CalcTriggers.lua).
- A secondary `hit` adds AverageDamage once. Secondary `dps` requires a single independently ticking instance with TotalDPS consistent with AverageDamage × HitSpeed. Secondary `dot` uses TotalDotInstance. Never multiply a proc by the native trigger rate as well. Use `max_active` for overlapping instances (1–16, default 1, oldest replaced). `contact` scales continuous damage only. Set tick eligibility separately. `extend.fraction` and `max_extra` are fractions of the original duration. A missing or expired target cannot be revived.
- Supply `seed` and `trials` for reproducible time and damage comparisons. The first seeded timeline is returned alongside `distribution` for repeated trials, including mean per-action contributions, status counts and empirical percentiles. Use `deltaMeanDamage` across alternatives. Inspect `procs`, `triggered`, `peakActive`, `instanceSeconds`, `remainingEffects` and `extendedSeconds`. The latter includes extension beyond the window. Trials represent supplied chances only. Stun thresholds, real event frequency, movement, stored uses, target overlap and leech are not inferred.
- Limits per call are 12 trigger rules, 128 trials, 512 total script executions across comparisons and 120,000 queued events, with at most 12,000 per execution. Overflow fails explicitly. Only timeline display can be truncated.

## Encounter phases

Suppose a skill delivers one complete series in the opening two seconds. A second skill stays on the target for three of the next five seconds. The following example assumes that group 1 has Momentum and a multi-hit burst. Substitute the actual groups and configurations.

<!-- example pob_encounter -->
```json
{
  "evidence": "assumed",
  "phases": [
    {"name": "Opening", "seconds": 2, "actions": [
      {"build": {"source": "saved", "name": "Example", "group": 1, "combat": {"momentumDamage": true}},
       "mode": "burst", "events": 1, "paid_uses": 1}
    ]},
    {"name": "Sustain", "seconds": 5, "actions": [
      {"build": {"source": "saved", "name": "Example", "group": 2},
       "mode": "dps", "active_seconds": 3, "paid_uses": 1}
    ]}
  ]
}
```

Phases are consecutive and include downtime. Use separate phases when buffs change. Actions in the same phase share an enemy configuration and can overlap. Use each socket group once per phase. All actions require the same build and revision. The worker reloads its snapshot for each distinct setup. Limits are eight phases, six actions per phase, sixteen total actions and one hour.

| Mode | User-supplied quantity | Native basis |
| --- | --- | --- |
| `hit` | `events` counts hit attempts | `AverageDamage` already accounts for hit chance |
| `burst` | `events` counts completed series | `AverageBurstDamage` includes the average repeated hits |
| `dps` | `active_seconds` counts time on target | `TotalDPS` for one selected effect |
| `utility` | Only `paid_uses` | No damage contribution |

Use `paid_uses` for the number of upfront payments in each phase, including zero for an effect already running. The report applies flat Life and Mana costs once per payment. It takes the phase recovery rate from `recovery_from` (one-based, default 1), preferring NetRegen to RegenRecovery. Missing values remain unknown. `extraRecoveryPerSecond` describes the average uncovered cost under these assumptions. Review costs and timings separately for channelled, percentage and other resources. The estimate omits pool caps, incoming hits, additional on-hit and leech recovery, and charge generation. It cannot certify sustain or cooldown feasibility. Use `observed` only for counts and timing obtained from play.
