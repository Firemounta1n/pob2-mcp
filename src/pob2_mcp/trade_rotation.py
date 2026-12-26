"""Re-equip cached finalists for every rotation state on the trade optimizer's pinned XML."""

import math
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .checks import violations
from .models import Operation
from .optimization import SOURCE_FIELDS, Weight, preserve_caps
from .purchases import GUARDS, update_frontier
from .rotation import MAX_CALCS, _compile, _setups, validate_scripts
from .rotation_inputs import Ability, Key, Pool, Script, Seconds, Trigger
from .rotation_strikes import compare_windows, scoring_windows, windows
from .rotation_timeline import simulate


class WeightedScript(Script):
    weight: Weight = 1
    max_loss_percent: Annotated[float, Field(ge=0, le=100, allow_inf_nan=False)] = 0


class TradeRotation(Operation):
    """Reuse a rotation request. Weight its scripts independently of static screening goals."""

    seconds: Seconds
    actions: Annotated[dict[Key, Ability], Field(min_length=1, max_length=12)]
    rotations: Annotated[list[WeightedScript], Field(min_length=1, max_length=4)]
    pools: Annotated[dict[Key, Pool], Field(max_length=12)] = Field(default_factory=dict)
    swap_seconds: Annotated[float, Field(ge=0, le=10, allow_inf_nan=False)] = 0
    checkpoints: Annotated[list[Seconds], Field(max_length=10)] = Field(default_factory=list)
    triggers: Annotated[dict[Key, Trigger], Field(max_length=12)] = Field(default_factory=dict)
    seed: Annotated[int, Field(ge=0, le=2147483647)] = 0
    trials: Annotated[int, Field(ge=1, le=128)] = 1
    evidence: Literal["assumed", "observed"] = "assumed"
    limit: Annotated[int, Field(ge=1, le=5)] = 3

    @model_validator(mode="after")
    def check_schedule(self):
        validate_scripts(
            self.actions, self.rotations, self.seconds, self.checkpoints, self.triggers, self.trials, []
        )
        if len(_setups(self.actions)[0]) > MAX_CALCS:
            raise ValueError("Too many distinct rotation states.")
        return self

    def check_source(self, identity):
        if next(iter(self.actions.values())).build.model_dump(include=SOURCE_FIELDS) != identity:
            raise ValueError("Use the same source revision for trade goals and rotation.")


class Unusable(Exception):
    """One package failed a native identity, condition or resource check."""


def _check(base, trial, rules, allow_tradeoffs):
    if trial["selection"] != base["selection"]:
        raise Unusable("rotation_selection_changed")
    if trial["issues"]:
        raise Unusable(trial["issues"][0])
    if set(base["applied"]) - set(trial["applied"]):
        raise Unusable("rotation_lost_support")
    if Counter(base["grantedSkills"]) - Counter(trial["grantedSkills"]):
        raise Unusable("rotation_lost_grant")
    if base["nodes"] != trial["nodes"]:
        raise Unusable("rotation_tree_changed")
    before, after = base["stats"], trial["stats"]
    flags = violations(after, rules if rules is not None else preserve_caps(before), before)
    if flags:
        raise Unusable("constraint:" + flags[0])
    losses = []
    if after.get("Cooldown", 0) > before.get("Cooldown", 0):
        losses.append("longer_cooldown")
    for key in (*GUARDS[1:], "AreaOfEffectRadius"):
        if after.get(key, 0) < before.get(key, 0):
            losses.append("reduced_" + key)
    if losses and not allow_tradeoffs:
        raise Unusable(losses[0])
    return losses


def _run(spec, indices, batch, event_budget):
    values, _, pools = _compile(spec.actions, indices, batch, spec.rotations, spec.pools, spec.triggers)
    rows = []
    for script in spec.rotations:
        result = simulate(
            script,
            spec.actions,
            values,
            pools,
            spec.seconds,
            spec.swap_seconds,
            windows(spec.actions, spec.seconds, spec.checkpoints),
            8,
            triggers=spec.triggers,
            seed=spec.seed,
            trials=spec.trials,
            budget=event_budget,
        )
        dist = result.get("distribution")
        status = dist["status"] if dist else {result["status"]: 1}
        if set(status) != {"complete"}:
            reasons = ", ".join(sorted(set(status) - {"complete"}))
            if result["blocked"]:
                reasons += "/" + result["blocked"][0]["reason"]
            raise Unusable(f"{script.name}: {reasons}")
        damage = dist["meanDamage"] if dist else result["damage"]
        rows.append(
            dict(
                name=script.name,
                damage=damage,
                strikeDamage=dist["meanStrikeDamage"] if dist else result["strikeDamage"],
                linearBurstEstimate=dist["meanLinearBurstEstimate"]
                if dist
                else result["linearBurstEstimate"],
                unknownStrikeTiming=result["unknownStrikeTiming"],
                averageDps=damage / spec.seconds,
                byAction=dist["meanByAction"] if dist else result["byAction"],
                **{
                    k: result[k]
                    for k in (
                        "completed",
                        "started",
                        "firstCompletion",
                        "resources",
                        "blocked",
                        "waitSeconds",
                        "swapSeconds",
                        "checkpoints",
                        "distribution",
                        "strikes",
                        "unfinishedStrikeDamage",
                        "procs",
                        "extendedSeconds",
                    )
                    if k in result
                },
            )
        )
    warnings = sorted(
        {
            w
            for v in values.values()
            for version in v
            for w in version["warnings"] + version["buildWarnings"]
        }
    )
    return rows, warnings


def _score(spec, baseline, rows):
    weighted = []
    failed = []
    for script, base, row in zip(spec.rotations, baseline, rows, strict=True):
        timing = compare_windows(base, row, spec.seconds, spec.actions)
        gain = timing["scores"]["strikeDamage"]
        if gain is None:
            raise Unusable("rotation_no_reference:" + script.name)
        row["timing"] = timing
        row["completedGainPercent"] = (
            100 * (row["damage"] / base["damage"] - 1) if base["damage"] else None
        )
        if not math.isfinite(gain) or gain < -script.max_loss_percent - 1e-8:
            failed.append(script.name)
        row.update(
            gainPercent=gain,
            deltaDamage=row["damage"] - base["damage"],
            deltaStrikeDamage=row["strikeDamage"] - base["strikeDamage"],
        )
        weighted.append(gain * script.weight)
    if failed:
        raise Unusable("rotation_floor:" + failed[0])
    return sum(weighted) / sum(r.weight for r in spec.rotations)


def rerank(runtime, snapshot, report, pool, spec, rules, allow_tradeoffs, deadline):
    setups, indices = _setups(spec.actions)
    # Bound total native work and seeded replays, including the control.
    limit = min(
        spec.limit, (2 * MAX_CALCS) // len(setups) - 1, 1024 // (len(spec.rotations) * spec.trials) - 1
    )
    original = report["rows"]
    selected = original[:limit]
    report["rotation"] = detail = {
        "seconds": spec.seconds,
        "scoreWindows": scoring_windows(spec.actions, spec.seconds),
        "seed": spec.seed,
        "trials": spec.trials,
        "evidence": spec.evidence,
        "requested": spec.limit,
        "eligible": len(original),
        "checked": 0,
        "statesPerPackage": len(setups),
        "untested": [row["keys"] for row in original[limit:]],
        "scenarios": [r.model_dump(exclude_none=True) for r in spec.rotations],
        "swapSeconds": spec.swap_seconds,
        "triggers": {key: r.model_dump(exclude_none=True) for key, r in spec.triggers.items()},
        "actions": {
            key: a.model_dump(exclude={"build": SOURCE_FIELDS}, exclude_none=True)
            for key, a in spec.actions.items()
        },
        "pools": {key: p.model_dump(exclude_none=True) for key, p in spec.pools.items()},
    }
    # Never present the old static ranking as a rotation result after a timeout.
    report.update(rows=[], frontier=[], decision="incomplete", scoreBasis="rotation")
    report["warnings"].append(
        "For bursts use the ratio of summed strike damage across fixed windows with positive control, then weight scripts. Completed and linear damage are controls. Trial scores use means; checkpoints and costs describe the first seed."
    )
    if detail["untested"]:
        report["truncated"] = True
        report["warnings"].append(
            "Only the top eligible static packages were replayed. See rotation.untested."
        )

    def native(changes=None):
        left = deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError
        request = dict(snapshot, tradeFinal=True, encounter=setups)
        if changes:
            request["rotationBundle"] = changes
        result = runtime.worker(request, timeout=left)
        if result.get("error"):
            raise Unusable(result["error"])
        rows = result.get("rows", [])
        if len(rows) != len(setups) or any(row.get("error") for row in rows):
            raise ValueError("Incomplete native rotation results. No partial ranking.")
        return rows

    event_budget = [120000]
    try:
        base = native()
        if any(row["issues"] for row in base):
            raise Unusable("invalid base selection")
        # A skill name may have resolved to a non-default group. Pin its original number.
        setups = [dict(q, group=r["selection"]["group"]) for q, r in zip(setups, base, strict=True)]
        baseline, warnings = _run(spec, indices, base, event_budget)
    except Unusable as exc:
        raise ValueError(f"Cannot replay unmodified rotation: {exc}") from exc
    if any(row["strikeDamage"] <= 0 for row in baseline):
        raise ValueError("Every rotation needs positive baseline damage. Increase the window.")
    detail.update(baseline=baseline, warnings=warnings, selection=[r["selection"] for r in base])

    def equip(row):
        # The cache can contain longer text than the public 2 KiB item previews.
        # Always reuse the prepared, rune-adjusted originals in exact replay order.
        changes = [
            {"op": "equip", "slot": pool[int(k)]["slot"], "text": pool[int(k)]["raw"]}
            for k in row["keys"]
        ]
        try:
            return native(changes)
        except Unusable as exc:
            return str(exc)

    ranked = []
    with ThreadPoolExecutor(max_workers=3) as executor:
        for row, batch in zip(selected, executor.map(equip, selected), strict=True):
            detail["checked"] += 1
            if time.monotonic() > deadline:
                raise TimeoutError
            try:
                if isinstance(batch, str):
                    raise Unusable(batch)
                losses = set()
                for before, after in zip(base, batch, strict=True):
                    losses.update(_check(before, after, rules, allow_tradeoffs))
                try:
                    outputs, notes = _run(spec, indices, batch, event_budget)
                except ValueError as exc:
                    if event_budget[0] < 0 or "limit" in str(exc).lower():
                        raise
                    raise Unusable(str(exc)) from exc
                try:
                    score = _score(spec, baseline, outputs)
                except Unusable as exc:
                    if str(exc).startswith("rotation_floor:"):
                        detail.setdefault("belowFloor", []).append(
                            {"keys": row["keys"], "cost": row["cost"], "rotation": outputs}
                        )
                    raise
                ranked.append(
                    dict(
                        row,
                        staticScorePercent=row["scorePercent"],
                        scorePercent=score,
                        timingFlags=sorted(
                            {flag for entry in outputs for flag in entry["timing"]["flags"]}
                        ),
                        rotation=outputs,
                        rotationWarnings=sorted(set(notes) - set(warnings)),
                        rotationTradeoffs=sorted(losses),
                    )
                )
            except Unusable as exc:
                report["rejected"].append(
                    {"keys": row["keys"], "stage": "rotation", "reason": str(exc)}
                )
    if time.monotonic() > deadline:
        raise TimeoutError
    report["rows"] = sorted(ranked, key=lambda r: (-r["scorePercent"], r["cost"], len(r["keys"])))
    update_frontier(report)
    if ranked and any(a.mode == "burst" for a in spec.actions.values()):
        leaders = {}
        for i, scenario in enumerate(spec.rotations):
            leaders[scenario.name] = []
            for idx, at in enumerate(report["rows"][0]["rotation"][i]["timing"]["windows"]):
                choices = [
                    (row["rotation"][i]["timing"]["windows"][idx]["strikeDamage"], j + 1)
                    for j, row in enumerate(report["rows"])
                ]
                if at["scored"] and choices[0][0] is not None:
                    value, rank = max(choices, key=lambda p: (p[0], -p[1]))
                    leaders[scenario.name].append({"at": at["at"], "rank": rank if value > 1e-8 else 0})
        detail["windowLeaders"] = leaders
        first = report["rows"][0]
        if any(len({s["rank"] for s in seq}) > 1 for seq in leaders.values()):
            first["timingFlags"].append("leader_changes")
        if first["timingFlags"] and report["decision"] == "upgrade":
            report.update(decision="review_timing")
            report["warnings"].append(
                "Timing-sensitive result. Check per-window strike gains and actual hit timing before spending."
            )
    if not ranked:
        report["decision"] = "no_verified_package"
