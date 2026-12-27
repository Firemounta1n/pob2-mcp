"""Compile reusable native skill snapshots into bounded rotation comparisons."""

import asyncio
import json
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Annotated, Any, Literal

from pydantic import Field

from .checks import violations
from .encounter import check_target
from .equipment import AfterEquipping, stage_equipment
from .optimization import SOURCE_FIELDS, pin_snapshot, preserve_caps
from .rotation_events import validate_events
from .rotation_inputs import Ability, Alternative, Key, Pause, Pool, Script, Seconds, Trigger, Use
from .rotation_strikes import compare_windows, prepare_strikes, windows
from .rotation_timeline import simulate
from .rotation_values import read_values
from .weapon_tree import _check_path

CHARGES = ("FrenzyCharges", "PowerCharges", "EnduranceCharges")
MAX_CALCS = 30


def _setups(actions):
    configs, indices = {}, {}
    for name, action in actions.items():
        setup = action.build.model_dump(exclude=SOURCE_FIELDS, exclude_none=True)
        setup["modeName"] = "rotation"
        indices[name] = []
        for case in [None, *action.conditions]:
            q = setup.copy()
            if case and case.combat:
                if set(case.combat).intersection(setup.get("overrides", {})):
                    raise ValueError("Do not repeat profile overrides in conditional combat inputs.")
                q["combat"] = {**setup.get("combat", {}), **case.combat}
            groups = (
                case.disabled_groups
                if case and case.disabled_groups is not None
                else action.disabled_groups
            )
            if groups:
                q["disabledGroups"] = sorted(set(groups))
            key = json.dumps(q, sort_keys=True)
            indices[name].append(configs.setdefault(key, len(configs)))
    return [json.loads(k) for k in configs], indices


def _native(runtime, snapshot, setups, alternatives):
    """Deduplicate identical assumptions. Protect the live source from all writes."""
    requests = [setups]
    for alt in alternatives:
        if alt.tree_plan:
            extra = {"treePlan": alt.tree_plan.model_dump()}
        else:
            extra = {"supports": [dict(s.model_dump(), op="skill") for s in alt.supports]}
        requests.append([dict(q, **extra) for q in setups])
    if len(setups) * len(requests) > MAX_CALCS:
        raise ValueError(f"Too many setup and upgrade combinations. Maximum {MAX_CALCS}.")
    deadline = time.monotonic() + 85

    def run(batch):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Rotation deadline exceeded.")
        data = runtime.worker(dict(snapshot, encounter=batch), timeout=remaining)
        if data.get("error"):
            raise ValueError(data["error"])
        rows = data.get("rows", [])
        if len(rows) != len(batch) or any(row.get("error") for row in rows):
            raise ValueError("Incomplete native rotation results.")
        return rows

    with ThreadPoolExecutor(max_workers=3) as pool:
        return list(pool.map(run, requests))


def _validate_trial(alt, rows, baseline):
    groups = {row["selection"]["group"] for row in rows}
    if any(change.group not in groups for change in alt.supports or []):
        raise ValueError("Each replaced support needs a simulated action in that group.")
    warnings = []
    for before, after in zip(baseline, rows, strict=True):
        if before["selection"] != after["selection"] or before["gear"] != after["gear"]:
            raise ValueError("Skill selection or equipment changed during rotation replay.")
        if alt.tree_plan:
            error = _check_path(
                before,
                after,
                alt.tree_plan.model_dump(),
                set(),
                before["points"]["used"] + 3,
                3,
                3,
                False,
            )
            if error:
                raise ValueError(error)
            if after["points"]["used"] > after["points"]["limit"]:
                warnings.append("Tree exceeds the level estimate. Check earned points and bonuses.")
        elif before["nodes"] != after["nodes"]:
            raise ValueError("A support alternative changed the passive tree.")
        flags = violations(after["stats"], preserve_caps(before["stats"]), before["stats"])
        if flags:
            raise ValueError("Alternative violates " + ", ".join(flags))
    return list(dict.fromkeys(warnings))


def _action(action, case, row):
    stats, facts = row["stats"], row["facts"]
    if row["proxy"] or not facts["available"]:
        raise ValueError("Select an available player skill, without a proxy or minion.")
    if action.secondary:
        if not (row["triggered"] or row.get("triggerable")):
            raise ValueError("The secondary must be a triggered or triggerable effect.")
        if action.build.skill and action.build.skill != row["selection"]["skill"]:
            raise ValueError("Name the exact secondary skill, not the granting gem.")
    elif row["triggered"]:
        raise ValueError("Select an available, manually activated player skill.")
    values = read_values(
        row,
        action.mode,
        use_time=action.use_time,
        cooldown=action.cooldown,
        duration=action.duration,
        secondary=action.secondary,
        free=action.free,
    )
    if action.mode == "burst":
        prepare_strikes(action, values, row)
    cost = action.spend.copy()
    for k, n in (case.spend if case else {}).items():
        cost[k] = cost.get(k, 0) + n
    required = action.requires.copy()
    blocked = set(facts.get("blocked", {}))
    if blocked.intersection(action.gain):
        raise ValueError("A skill cannot grant a charge blocked during that activation.")
    for key, n in (facts.get("requires") or {}).items():
        required[key] = max(required.get(key, 0), n)
        if key in CHARGES and key in facts.get("consumes", {}):
            amount = stats.get("Removable" + key, 0)
            if facts.get("cannotConsumeCharges") or amount < n:
                raise ValueError("PoB cannot consume enough " + key + " in the selected setup.")
            if key in cost and cost[key] != amount:
                raise ValueError("Spend must match the removable charges used in PoB.")
            cost[key] = amount
            values.setdefault("exactCharges", []).append(key)
    if facts.get("glory"):
        key = "Glory" + str(row["selection"]["group"])
        if cost.get(key, facts["glory"]) != facts["glory"]:
            raise ValueError("Use the native Glory cost for this skill.")
        cost[key] = facts["glory"]
        if not facts.get("banner"):
            values["gloryLock"] = values["duration"] or stats.get("Duration", 0)
    for k in facts.get("consumes", {}):
        if k not in cost:
            values["warnings"].append("Check conditional consumption of " + k + " separately.")
    if action.gain or action.life_gain or action.mana_gain:
        values["warnings"].append("Post-use grants assume the required hit or other event succeeded.")
    return dict(
        values,
        selection=row["selection"],
        requires=required,
        spend=cost,
        gain=action.gain,
        buildWarnings=row.get("buildWarnings", []),
        facts=facts,
        conditions={
            k: stats[k]
            for k in (
                "Rage",
                "MaximumRage",
                "RemovableFrenzyCharges",
                "AverageBurstHits",
                "Duration",
                "HitChance",
                "HitSpeed",
                "AreaOfEffectRadius",
                "SkillTriggerRate",
                "DpsMultiplier",
            )
            if k in stats
        },
    )


def _pools(values, rows, actions, scripts, custom, triggers):
    pools = custom.copy()
    if any(k in CHARGES or k.startswith("Glory") or k.lower() in ("life", "mana") for k in pools):
        raise ValueError("Charge counters, Glory*, Life and Mana are reserved.")
    keys = set()
    for name, versions in values.items():
        for v in versions:
            for field in ("gain", "requires", "spend"):
                keys.update(v[field])
            if v["facts"].get("glory"):
                key = "Glory" + str(v["selection"]["group"])
                pools[key] = Pool(cap=v["facts"]["glory"])
        for case in actions[name].conditions:
            keys.update(case.when)
    for script in scripts:
        keys.update(script.initial)
    for rule in triggers.values():
        keys.update(rule.gain)
        keys.update(rule.requires)
    for k in keys.intersection(CHARGES):
        # Only removable stacks can pay a cost. Never grant the charges
        # shown on a PoB profile as the initial encounter state.
        caps = [row["stats"].get(k + "Max", 0) - row["stats"].get(k + "Min", 0) for row in rows]
        durations = [row["stats"].get(k + "Duration") for row in rows]
        if min(caps) < 1 or len(set(caps)) != 1 or not all(durations):
            raise ValueError("Need a positive, stable removable cap and duration for " + k)
        pools[k] = Pool(cap=int(caps[0]), duration=min(durations))
    missing = keys - pools.keys()
    if missing:
        raise ValueError("Declare pools for custom counters: " + ", ".join(sorted(missing)))
    return pools


def _compile(actions, indices, rows, scripts, custom, triggers):
    check_target(rows)
    values, summary = {}, {}
    for name, action in actions.items():
        versions = [
            _action(action, case, rows[idx])
            for case, idx in zip([None, *action.conditions], indices[name], strict=True)
        ]
        selected = versions[0]["selection"]
        for version in versions[1:]:
            if any(
                version["selection"].get(k) != selected.get(k)
                for k in ("weaponSet", "group", "statSet", "part", "skill", "level", "config")
            ):
                raise ValueError("Conditional setup changed the selected action.")
        values[name] = versions
        summary[name] = dict(
            versions[0],
            cases=versions[1:],
            request=action.model_dump(exclude={"build": SOURCE_FIELDS}, exclude_none=True),
        )
    if len({r["selection"]["config"] for r in rows}) != 1:
        raise ValueError(
            "Use a single encounter config. Change conditional inputs through build.combat."
        )
    owners = {}
    for key, versions in values.items():
        selected = versions[0]["selection"]
        effect = tuple(selected.get(k) for k in ("group", "skill", "statSet", "part"))
        if effect in owners and (actions[key].secondary or actions[owners[effect]].secondary):
            raise ValueError("Give each secondary effect a single identity across all rules.")
        owners[effect] = key
    for r in triggers.values():
        if r.source and r.event in ("during", "finish", "tick", "strike"):
            for v in values[r.source]:
                if r.event == "strike" and not v.get("strikeOffsets"):
                    raise ValueError("Supply strike_times for a burst without a known strike count.")
                if set(v["facts"].get("blocked", ())).intersection(r.gain):
                    raise ValueError("A rule cannot grant charges blocked by its source.")
        if r.effect:
            for v in values[r.effect]:
                if set(v["facts"].get("blocked", ())).intersection(r.gain):
                    raise ValueError("A rule cannot grant charges blocked by its secondary.")
                if set(v["gain"]).intersection(r.gain):
                    raise ValueError("Specify a counter gain on the rule or the secondary, not both.")
    pools = _pools(values, rows, actions, scripts, custom, triggers)
    return values, summary, pools


def validate_scripts(actions, rotations, seconds, checkpoints, triggers, trials, alternatives):
    first = next(iter(actions.values())).build
    identity = first.model_dump(include=SOURCE_FIELDS)
    if any(a.build.model_dump(include=SOURCE_FIELDS) != identity for a in actions.values()):
        raise ValueError("All rotation actions must use the same source and revision.")
    if any(t > seconds for t in checkpoints or []):
        raise ValueError("Checkpoints must fall within the window.")
    validate_events(actions, triggers, seconds, trials, len(rotations) * (1 + len(alternatives)))
    for group in (rotations, alternatives):
        if len({r.name for r in group}) != len(group):
            raise ValueError("Use unique rotation and alternative names.")
    for script in rotations:
        for step in script.opening + script.loop:
            if isinstance(step, Pause):
                continue
            name = step.action if isinstance(step, Use) else step
            if name not in actions:
                raise ValueError("Unknown action in rotation.")
            if actions[name].secondary:
                raise ValueError("Secondary effects cannot be pressed manually.")
    return first


def rotation(
    runtime,
    actions,
    rotations,
    seconds,
    *,
    pools=None,
    swap_seconds=0,
    checkpoints=None,
    alternatives=None,
    evidence="assumed",
    triggers=None,
    seed=0,
    trials=1,
    timeline_limit=40,
    character=False,
    live_export=False,
    after_equipping=None,
):
    alternatives = alternatives or []
    triggers = triggers or {}
    first = validate_scripts(actions, rotations, seconds, checkpoints, triggers, trials, alternatives)
    setups, indices = _setups(actions)
    snapshot, info = pin_snapshot(runtime, first, character, live_export)
    info.update(stage_equipment(snapshot, [a.build for a in actions.values()], after_equipping))
    batches = _native(runtime, snapshot, setups, alternatives)
    info.update(
        seconds=seconds,
        evidence=evidence,
        swapSeconds=swap_seconds,
        distinctCalculations=len(setups) * len(batches),
        alternatives=[],
        scripts=[r.model_dump(exclude_none=True) for r in rotations],
        warnings=[
            "Single target. No observation of inputs, movement, incoming hits, leech or missed attacks.",
            "Only explicit post-use gains. Glory is separate per skill. One gain per completed action at most every 0.5 s, with decay after 15 s.",
            "PoB conditions and recovery are snapshots at activation. Declare changing conditions explicitly. Charges use the shortest duration across setups.",
            "damage counts completed actions. strikeDamage adds the timed hits of unfinished bursts. Neither changes the timing of completion grants. See strikeSource for assumptions.",
            "linearBurstEstimate separately prorates unfinished bursts by elapsed time. Opening animations and ramping hits can invalidate that estimate.",
            "Cooldown starts at activation. No stored uses. Waits and switches use the previous recovery context until the next action.",
        ],
    )
    if triggers:
        info.update(
            triggers={k: r.model_dump(exclude_none=True) for k, r in triggers.items()},
            seed=seed,
            trials=trials,
        )
        info["warnings"].extend(
            [
                "Only supplied events can trigger effects. Hit opportunities, stuns, contact, gains and probabilities are assumptions unless measured.",
                "Trigger delays and costs are simulated. No auto-discovery, stored uses, target movement, or extra damage from Full DPS. Each secondary uses its selected weapon snapshot.",
                "Rows show the first seeded run. Use distribution for repeated trials. Additional instances replace the oldest at the cap without a natural expiry.",
            ]
        )
    budget = [120000]
    for i, batch in enumerate(batches):
        if i:
            alt = alternatives[i - 1]
            warnings = _validate_trial(alt, batch, batches[0])
        values, summary, resolved = _compile(actions, indices, batch, rotations, pools or {}, triggers)
        rows = [
            simulate(
                script,
                actions,
                values,
                resolved,
                seconds,
                swap_seconds,
                windows(actions, seconds, checkpoints),
                timeline_limit,
                triggers=triggers,
                seed=seed,
                trials=trials,
                budget=budget,
            )
            for script in rotations
        ]
        report = {
            "actions": summary,
            "pools": {k: p.model_dump(exclude_none=True) for k, p in resolved.items()},
            "rows": rows,
        }
        if i:
            for row, base in zip(rows, info["rows"], strict=True):
                row["timing"] = compare_windows(base, row, seconds, actions)
                row.update(
                    deltaDamage=row["damage"] - base["damage"],
                    gainPercent=100 * (row["damage"] / base["damage"] - 1) if base["damage"] else None,
                )
                if trials > 1:
                    row["deltaMeanDamage"] = (
                        row["distribution"]["meanDamage"] - base["distribution"]["meanDamage"]
                    )
            info["alternatives"].append(
                dict(report, **alt.model_dump(exclude_none=True), warnings=warnings)
            )
        else:
            info.update(report)
    return info


def register_rotation(server, runtime, read, *, character, live_export):
    @server.tool(annotations=read)
    async def pob_simulate_rotation(
        seconds: Seconds,
        actions: Annotated[dict[Key, Ability], Field(min_length=1, max_length=12)],
        rotations: Annotated[list[Script], Field(min_length=1, max_length=4)],
        pools: Annotated[dict[Key, Pool], Field(max_length=12)] | None = None,
        swap_seconds: Annotated[float, Field(ge=0, le=10, allow_inf_nan=False)] = 0,
        checkpoints: Annotated[list[Seconds], Field(max_length=10)] | None = None,
        alternatives: Annotated[list[Alternative], Field(max_length=2)] | None = None,
        evidence: Literal["assumed", "observed"] = "assumed",
        timeline_limit: Annotated[int, Field(ge=1, le=120)] = 40,
        triggers: Annotated[dict[Key, Trigger], Field(max_length=12)] | None = None,
        seed: Annotated[int, Field(ge=0, le=2147483647)] = 0,
        trials: Annotated[int, Field(ge=1, le=128)] = 1,
        after_equipping: AfterEquipping | None = None,
    ) -> dict[str, Any]:
        """Simulate one target over a fixed window on one frozen build. No edits.
        Each script has an opening and optional repeating loop of action keys, wait steps
        or actions with on_block. Use one config across weapon sets. Declare gains,
        swap delay and conditional combat inputs explicitly. Charge pools and Glory<group>
        start empty unless supplied in initial. Compare verified tree plans or support swaps.
        Read warnings, blocked steps, incomplete actions, resource minima and per-action damage.
        For triggered player effects declare secondary actions and explicit finish, during,
        tick, expire or at rules. Use trials for seeded per-event chance distributions.
        """
        return await asyncio.to_thread(
            rotation,
            runtime,
            actions,
            rotations,
            seconds,
            pools=pools,
            swap_seconds=swap_seconds,
            checkpoints=checkpoints,
            alternatives=alternatives,
            evidence=evidence,
            triggers=triggers,
            seed=seed,
            trials=trials,
            timeline_limit=timeline_limit,
            character=character,
            live_export=live_export,
            after_equipping=after_equipping,
        )
