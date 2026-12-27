"""Pin one hero and measure worn equipment in detached PoB calculators only."""

import asyncio
import math
import time
from collections import Counter
from typing import Annotated, Any, Literal

from pydantic import Field

from .checks import EXTRA_STATS, Rules, violations
from .equipment import AfterEquipping, stage_equipment
from .gear_coverage import audit_coverage
from .gear_inventory import audit_inventory
from .gear_positions import move_group, placements, worn
from .market import METRICS
from .models import Name
from .optimization import SOURCE_FIELDS, is_number, pin_snapshot, preserve_caps
from .purchases import GUARDS, Price, Scenario
from .trade_optimizer import calculate


def _measure(runtime, snapshot, goals, groups, rules, deadline):
    """Maintain order even for failed trials, to keep paired controls aligned."""
    rows = [[] for _ in groups]
    bases = []
    replaced = {}
    metrics = sorted(
        {
            *METRICS,
            *EXTRA_STATS,
            *GUARDS,
            "ManaCost",
            "LifeCost",
            *(g.metric for g in goals),
            *(rules.minimums if rules else {}),
        }
    )
    for goal in goals:
        setup = goal.build.model_dump(exclude=SOURCE_FIELDS, exclude_none=True)
        reference = None
        for start in range(0, len(groups), 200):
            batch = groups[start : start + 200]
            trials, report = calculate(
                runtime,
                snapshot,
                len(batch),
                deadline,
                analysis=dict(setup, modeName="trade_screen", metrics=metrics, swaps=batch),
            )
            base = report["base"]
            if not is_number(base.get(goal.metric)) or base[goal.metric] <= 0:
                raise ValueError(f"{goal.metric} must have a positive baseline. Refresh pob_context.")
            current = (report["selection"], {k: base[k] for k in metrics if k in base})
            if reference is None:
                reference = current
                bases.append(current)
            elif reference != current:
                raise ValueError("PoB selection or baseline changed between batches.")
            replaced.update(report.get("replacedWarnings") or {})
            for i, trial in enumerate(trials, start):
                rows[i].append(trial)
    return bases, rows, replaced


def _evaluate(goals, bases, trials, rules, max_ehp_loss_percent):
    flags, gains, stats = [], [], []
    for j, (goal, (_, base), trial) in enumerate(zip(goals, bases, trials, strict=True), 1):
        after = trial.get("stats", {})
        failure = trial.get("error") or ("unparsed_mods" if trial.get("unparsed") else None)
        if failure or not is_number(after.get(goal.metric)):
            return {"error": failure or "missing_metric", "goal": j}
        guards = violations(after, rules or preserve_caps(base), base)
        if after.get("Cooldown", 0) > base.get("Cooldown", 0) or any(
            after.get(m, 0) < base.get(m, 0) for m in GUARDS[1:]
        ):
            guards.append("utility_loss")
        if base.get("TotalEHP", 0) > 0 and (
            after.get("TotalEHP", 0) + 1e-8 < base["TotalEHP"] * (1 - max_ehp_loss_percent / 100)
        ):
            guards.append("ehp_floor")
        gain = 100 * (after[goal.metric] / base[goal.metric] - 1)
        if not math.isfinite(gain):
            raise ValueError("Non-finite gear result.")
        if gain < -goal.max_loss_percent - 1e-8:
            guards.append("goal_floor")
        flags.extend(f"{j}:{flag}" for flag in guards)
        gains.append(gain)
        stats.append(after)
    return {"gains": gains, "scorePercent": weighted(goals, gains), "flags": flags, "stats": stats}


def weighted(goals, gains):
    return sum(g.weight * v for g, v in zip(goals, gains, strict=True)) / sum(g.weight for g in goals)


def check_positions(runtime, snapshot, texts, goals, slots, rules, ehp, deadline):
    moves, capped = placements(texts, slots)
    groups = [[]] + [move_group(texts, move) for move in moves]
    bases, rows, replaced = _measure(runtime, snapshot, goals, groups, rules, deadline)
    trials = []
    for move, trials_by_goal in zip([{}] + moves, rows, strict=True):
        result = _evaluate(goals, bases, trials_by_goal, rules, ehp)
        result.pop("stats", [])
        if any(s in replaced for s in move):
            result.setdefault("flags", []).append("unparsed_original")
        trials.append({"move": move, **result})
    if trials[0].get("error") or any(abs(v) > 1e-6 for v in trials[0]["gains"]):
        raise ValueError("The unchanged control does not reproduce the original PoB baseline.")
    valid = [r for r in trials if not r.get("error") and not r.get("flags")]
    best = max(valid, key=lambda x: (x["scorePercent"], -len(x["move"])), default=None)
    return {
        "checked": len(trials),
        "capped": capped,
        "rows": trials,
        "bestFree": best,
        "replacedWarnings": replaced,
        "scope": "Occupied ring positions and both hands within each selected weapon set. "
        "Move destinations point to original source slots. Detached screen, confirm in budget replay.",
    }, bases


def analyze_gear(
    runtime,
    goals,
    *,
    budget,
    currency,
    stage,
    slots,
    rules,
    after_equipping,
    max_ehp_loss_percent,
    effect_limit,
    character,
    live_export,
):
    first = goals[0].build
    source = first.model_dump(include=SOURCE_FIELDS)
    if any(g.build.model_dump(include=SOURCE_FIELDS) != source for g in goals):
        raise ValueError("Every gear scenario must use the same source revision.")
    snapshot, out = pin_snapshot(runtime, first, character, live_export)
    out.update(stage_equipment(snapshot, [g.build for g in goals], after_equipping))
    texts = worn(snapshot["xml"], after_equipping)
    inventory = audit_inventory(
        snapshot["xml"], runtime.home, staged={c.slot: texts[c.slot] for c in after_equipping or []}
    )
    if slots and (len(slots) != len(set(slots)) or not set(slots).issubset(texts)):
        raise ValueError("Select distinct equipped slot names from inventory.")
    selected = slots or list(texts)
    out.update(
        stage=stage,
        inventory=inventory,
        submitted=False,
        availabilityVerified=False,
        budget=budget,
        currency=currency,
        truncated=False,
    )
    if stage == "inventory":
        audit_coverage(out, selected)
        return out
    deadline = time.monotonic() + 170
    owned, bases = check_positions(
        runtime, snapshot, texts, goals, selected, rules, max_ehp_loss_percent, deadline
    )
    out.update(
        owned=owned,
        bestFree=owned["bestFree"],
        truncated=owned["capped"],
        goals=[
            {"selection": s, "metric": g.metric, "weight": g.weight, "baseline": v}
            for (s, v), g in zip(bases, goals, strict=True)
        ],
    )
    if stage != "owned":
        add_effects(
            out,
            runtime,
            snapshot,
            texts,
            selected,
            goals,
            rules,
            max_ehp_loss_percent,
            effect_limit,
            deadline,
        )
    audit_coverage(out, selected)
    return out


def _same_reference(stats, target):
    return all(
        is_number(actual.get(key)) and math.isclose(actual[key], val, rel_tol=1e-7, abs_tol=0.005)
        for actual, expected in zip(stats, target, strict=True)
        for key, val in expected.items()
        if is_number(val)
    )


def add_effects(out, runtime, snapshot, texts, slots, goals, rules, ehp, limit, deadline):
    from .gear_affixes import affix_trials
    from .gear_queries import gear_queries

    move = (out["bestFree"] or {}).get("move", {})
    arranged = {slot: texts[move.get(slot, slot)] for slot in texts}
    original = {x["slot"]: x for x in out["inventory"]["slots"]}
    recipes = {"slots": [dict(original[move.get(s, s)], slot=s) for s in slots]}
    probes, report = affix_trials(arranged, slots, limit, inventory=recipes)
    changes = {slot: arranged[slot] for slot in move}

    def group(overrides):
        return [{"slot": s, "raw": raw} for s, raw in (changes | overrides).items()]

    controls = {p["slot"]: p["controlRaw"] for p in probes}
    groups = [group({})] + [group({s: raw}) for s, raw in controls.items()]
    groups.extend(group({p["slot"]: p["raw"]}) for p in probes)
    bases, rows, replaced = _measure(runtime, snapshot, goals, groups, rules, deadline)
    base = _evaluate(goals, bases, rows[0], rules, ehp)
    if base.get("error"):
        raise ValueError(f"Unable to reproduce the affix reference: {base['error']}")
    if out["bestFree"] and any(
        not math.isclose(a, b, abs_tol=1e-5)
        for a, b in zip(base["gains"], out["bestFree"]["gains"], strict=True)
    ):
        raise ValueError("Owned assignment changed during affix measurement.")
    invalid = {}
    for i, slot in enumerate(controls, 1):
        control = _evaluate(goals, bases, rows[i], rules, ehp)
        if slot in replaced or control.get("error"):
            invalid[slot] = control.get("error", "unparsed_original")
        elif not _same_reference(control["stats"], base["stats"]):
            invalid[slot] = "control_mismatch"

    effects = []
    for p, trials in zip(probes, rows[len(controls) + 1 :], strict=True):
        slot = p["slot"]
        meta = {k: v for k, v in p.items() if k not in ("raw", "controlRaw")}
        meta["sourceSlot"] = move.get(slot, slot)
        trial = _evaluate(goals, bases, trials, rules, ehp)
        failure = invalid.get(slot) or trial.get("error")
        if failure:
            effects.append(dict(meta, error=failure, valuePercent=None))
            continue
        sign = -1 if p["variant"] == "without" else 1
        values, changes_by_goal = [], []
        for g, before, after in zip(goals, base["stats"], trial["stats"], strict=True):
            delta = sign * (after[g.metric] - before[g.metric])
            values.append(100 * delta / before[g.metric] if before[g.metric] > 0 else None)
            changes_by_goal.append(
                {
                    m: round(sign * (after[m] - before[m]), 5)
                    for m in dict.fromkeys(
                        (
                            g.metric,
                            "TotalEHP",
                            "Life",
                            "ManaUnreserved",
                            "SpiritUnreserved",
                            "PhysicalMaximumHitTaken",
                        )
                    )
                    if is_number(before.get(m)) and is_number(after.get(m)) and before[m] != after[m]
                }
            )
        effects.append(
            dict(
                meta,
                perGoalPercent=values,
                perGoalDelta=changes_by_goal,
                valuePercent=weighted(goals, values) if None not in values else None,
                constraintFlags=trial["flags"],
            )
        )
    report.update(
        controlErrors=invalid,
        referenceMove=move,
        measured=sum(v["valuePercent"] is not None for v in effects),
        referenceStats=[v[g.metric] for v, g in zip(base["stats"], goals, strict=True)],
    )
    out.update(affixCoverage=report, effects=effects)
    out["truncated"] |= report["truncated"]
    if out["stage"] == "searches":
        weights = Counter()
        for g in goals:
            weights[g.metric] += g.weight
        peak = max(weights.values())
        out["searches"] = gear_queries(
            runtime.home,
            arranged,
            slots,
            effects,
            out["budget"],
            out["currency"],
            weights={k: v / peak for k, v in weights.items()},
        )


def compact_report(out):
    """Keep the per-slot evidence and next call small enough for chat transports."""
    for row in out["inventory"]["slots"]:
        row.pop("modifiers", None)
        if "affixes" in row:
            row["affixes"] = [{k: a.get(k) for k in ("kind", "id", "tier")} for a in row["affixes"]]
    for goal in out.get("goals", []):
        baseline = goal["baseline"]
        keys = (goal["metric"], "TotalEHP", "ManaUnreserved", "SpiritUnreserved")
        goal["baseline"] = {k: baseline[k] for k in keys if k in baseline}
    if "effects" in out:
        rows = out["effects"]
        highlights = []
        for s in out["coverage"]["slots"]:
            for variant in ("without", "max_roll"):
                best = max(
                    (
                        v
                        for v in rows
                        if v["slot"] == s["slot"]
                        and v["variant"] == variant
                        and is_number(v["valuePercent"])
                    ),
                    key=lambda v: abs(v["valuePercent"]),
                    default=None,
                )
                if best:
                    highlights.append(
                        {
                            k: best[k]
                            for k in (
                                "slot",
                                "sourceSlot",
                                "label",
                                "variant",
                                "valuePercent",
                                "perGoalPercent",
                                "upperLabel",
                            )
                            if k in best
                        }
                    )
        out["effects"] = highlights
        out["affixCoverage"]["skippedCount"] = len(out["affixCoverage"].pop("skipped"))
    for row in out.get("searches", {}).get("slots", []):
        row["directions"] = [d["purpose"] for d in row["directions"]]
    out["summaryOnly"] = True
    out["next"] = (
        "Only the strongest measured line by absolute effect for each slot and variant is shown. "
        "Repeat with summary_only=false and the relevant slots for all lines and draft arguments. "
        "Keep the original slot scope for the same free comparison. Recheck bestFree if narrowing it."
    )
    return out


def register_gear_analysis(server, runtime, read, *, character, live_export):
    @server.tool(annotations=read)
    async def pob_analyze_gear(
        goals: Annotated[list[Scenario], Field(min_length=1, max_length=3)],
        budget: Price = 0,
        currency: Literal["div", "ex", "c"] = "div",
        stage: Literal["inventory", "owned", "affixes", "searches"] = "searches",
        slots: Annotated[list[Name], Field(min_length=1, max_length=32)] | None = None,
        rules: Rules | None = None,
        after_equipping: AfterEquipping | None = None,
        max_ehp_loss_percent: Annotated[float, Field(ge=0, le=100, allow_inf_nan=False)] = 0,
        effect_limit: Annotated[int, Field(ge=1, le=300)] = 200,
        summary_only: bool = False,
    ) -> dict[str, Any]:
        """Audit equipment, free placements and marginal affix effects before shopping.
        Use pob_context goals. Inspect coverage, bestFree and unmodeled effects. Optional
        after_equipping simulates confirmed purchases absent from the source. Search directions
        are local suggestions only. Use summary_only=true for a compact first pass.
        Use pob_optimize_budget to compare packages against free.
        """
        result = await asyncio.to_thread(
            analyze_gear,
            runtime,
            goals,
            budget=budget,
            currency=currency,
            stage=stage,
            slots=slots,
            rules=rules,
            after_equipping=after_equipping,
            max_ehp_loss_percent=max_ehp_loss_percent,
            effect_limit=effect_limit,
            character=character,
            live_export=live_export,
        )
        return compact_report(result) if summary_only else result
