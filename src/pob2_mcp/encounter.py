"""Model an explicit sequence on an immutable PoB snapshot."""

import asyncio
import json
from typing import Annotated, Any, Literal

from pydantic import Field, model_validator

from .analysis import ReportBuild
from .models import Name, Operation
from .optimization import SOURCE_FIELDS, is_number, pin_snapshot

Seconds = Annotated[float, Field(ge=0.01, le=3600, allow_inf_nan=False)]
Count = Annotated[int, Field(ge=0, le=1_000_000)]
METRICS = {"burst": "AverageBurstDamage", "hit": "AverageDamage", "dps": "TotalDPS"}
RESOURCES = ("Life", "Mana")
CONTEXT = (
    "AverageBurstHits",
    "Duration",
    "Cooldown",
    "EffectiveCooldown",
    "TrapCooldown",
    "SkillTriggerRate",
    "TriggerRateCap",
    "Speed",
    "HitSpeed",
    "LifeCost",
    "ManaCost",
    "ESCost",
    "RageCost",
    "LifeUnreserved",
    "ManaUnreserved",
    "LifeRegenRecovery",
    "ManaRegenRecovery",
    "NetLifeRegen",
    "NetManaRegen",
)


class Action(Operation):
    """Use one damage basis per socket group in each phase. Pay for activations independently."""

    build: ReportBuild
    mode: Literal["burst", "hit", "dps", "utility"]
    paid_uses: Count = Field(description="How many times the upfront cost is paid in this phase.")
    events: Count | None = Field(
        default=None, description="Complete bursts or hit attempts, including triggers."
    )
    active_seconds: Seconds | None = Field(
        default=None, description="Seconds of single-target DPS contact."
    )

    @model_validator(mode="after")
    def check_basis(self):
        if (self.mode in {"hit", "burst"}) != (self.events is not None):
            raise ValueError("Provide events only for hit or burst.")
        if (self.mode == "dps") != (self.active_seconds is not None):
            raise ValueError("Provide active_seconds only for dps.")
        if self.build.group is None and not self.build.skill:
            raise ValueError("Choose the skill or socket group for each action.")
        return self


class Phase(Operation):
    """A non-overlapping interval. Skills in the same interval may overlap on one target."""

    name: Name
    seconds: Seconds
    actions: Annotated[list[Action], Field(min_length=1, max_length=6)]
    recovery_from: Annotated[int, Field(ge=1, le=6)] = Field(
        default=1,
        description="One-based action whose Life and Mana recovery apply throughout this phase.",
    )

    @model_validator(mode="after")
    def check_window(self):
        if self.recovery_from > len(self.actions):
            raise ValueError("Select an existing action for recovery.")
        if any((action.active_seconds or 0) > self.seconds for action in self.actions):
            raise ValueError("DPS contact cannot exceed the phase duration.")
        return self


def finite(value):
    if not is_number(value):
        raise ValueError("Non-finite encounter total.")
    return value


def payment(stats, resource, uses):
    if not uses:
        return 0
    cost = stats.get(resource + "Cost")
    if is_number(cost) and cost >= 0:
        return finite(uses * cost)
    if cost is None and stats.get(resource + "HasCost") is False:
        return 0
    return None


def contribution(action, row, seconds):
    stats = row["stats"]
    metric = METRICS.get(action.mode)
    warnings = []
    damage = 0
    if metric:
        unit = stats.get(metric)
        if not is_number(unit) or unit < 0:
            raise ValueError(f"Missing valid {metric} for the selected action.")
        if action.mode == "burst" and not stats.get("ShowBurst"):
            raise ValueError("This selection has no multi-hit burst. Use hit or dps.")
        damage = finite(unit * (action.active_seconds if action.mode == "dps" else action.events))
    if action.events and stats.get("SkillTriggerRate") == 0:
        warnings.append("PoB shows zero trigger rate. Verify the assumed event count.")
    cd = stats.get("EffectiveCooldown") or stats.get("Cooldown")
    if action.paid_uses > 1 and is_number(cd) and (action.paid_uses - 1) * cd >= seconds:
        warnings.append("Repeated uses may need stored uses or a cooldown reset.")
    if any(
        stats.get(key)
        for key in ("ESCost", "RageCost", "LifePercentCost", "ManaPercentCost", "SoulCost", "WardCost")
    ):
        warnings.append("Additional costs outside flat Life and Mana were detected.")
    costs = {key: payment(stats, key, action.paid_uses) for key in RESOURCES}
    for key in RESOURCES:
        if costs[key] is None:
            warnings.append(f"Missing {key} cost. Total payments are unknown.")
        if stats.get(key + "PerSecondCost") and not stats.get(key + "Cost"):
            warnings.append(f"Check continuous {key} costs separately.")
    out = {
        "selection": row["selection"],
        "request": action.build.model_dump(exclude=SOURCE_FIELDS, exclude_none=True),
        "mode": action.mode,
        "paidUses": action.paid_uses,
        "upfront": costs,
        "damage": damage,
        "context": {k: stats[k] for k in CONTEXT if is_number(stats.get(k))},
        "warnings": warnings,
        "buildWarnings": row.get("buildWarnings", []),
    }
    if metric:
        out.update(metric=metric, perUnit=unit)
    if action.mode == "dps":
        out.update(
            activeSeconds=action.active_seconds, contactPercent=100 * action.active_seconds / seconds
        )
    if action.events is not None:
        out.update(events=action.events, eventsPerSecond=action.events / seconds)
    return out


def known_sum(values):
    values = list(values)
    return finite(sum(values)) if all(is_number(v) for v in values) else None


def check_target(rows):
    targets = {
        (row["selection"].get("enemyIsBoss"), row["selection"].get("enemyLevel")) for row in rows
    }
    if len(targets) > 1:
        raise ValueError("Use one enemy type and level throughout the encounter or rotation.")


def summarize_phase(phase, rows):
    groups = [row["selection"]["group"] for row in rows]
    if len(set(groups)) != len(groups):
        raise ValueError("Count each socket group once per phase. Split successive uses into phases.")
    if len({row["selection"]["config"] for row in rows}) != 1:
        raise ValueError("Use the same encounter configuration in one phase.")
    actions = [contribution(a, row, phase.seconds) for a, row in zip(phase.actions, rows, strict=True)]
    selected = rows[phase.recovery_from - 1]["stats"]
    resources = {}
    for key in RESOURCES:
        # Net* already includes the corresponding recovery and applicable degeneration.
        source = next(
            (k for k in ("Net" + key + "Regen", key + "RegenRecovery") if is_number(selected.get(k))),
            None,
        )
        rate = selected.get(source)
        spent = known_sum(a["upfront"][key] for a in actions)
        recovered = finite(rate * phase.seconds) if source else None
        balance = finite(recovered - spent) if spent is not None and recovered is not None else None
        resources[key] = {
            "upfront": spent,
            "recoveryField": source,
            "recoveryPerSecond": rate,
            "recovery": recovered,
            "balance": balance,
        }
    damage = finite(sum(a["damage"] for a in actions))
    return {
        "name": phase.name,
        "seconds": phase.seconds,
        "actions": actions,
        "damage": damage,
        "averageDps": finite(damage / phase.seconds),
        "recoveryFrom": phase.recovery_from,
        "resources": resources,
    }


def encounter(runtime, phases, evidence, character, live_export):
    builds = [action.build for phase in phases for action in phase.actions]
    if len(builds) > 16 or sum(phase.seconds for phase in phases) > 3600:
        raise ValueError("At most 16 actions and 3600 seconds per encounter.")
    identity = builds[0].model_dump(include=SOURCE_FIELDS)
    if any(b.model_dump(include=SOURCE_FIELDS) != identity for b in builds):
        raise ValueError("All actions must use the same source and revision.")
    # Do not export the character again when switching a condition, group or weapon set.
    setups = []
    seen = {}
    indexes = []
    for build in builds:
        setup = dict(build.model_dump(exclude=SOURCE_FIELDS, exclude_none=True), modeName="encounter")
        # bool and int compare equal in Python. Never alias true with an invalid counter of 1.
        key = json.dumps(setup, sort_keys=True)
        if key not in seen:
            seen[key] = len(setups)
            setups.append(setup)
        indexes.append(seen[key])
    snapshot, info = pin_snapshot(runtime, builds[0], character, live_export)
    result = runtime.worker(dict(snapshot, encounter=setups))
    if "error" in result:
        raise ValueError(result["error"])
    rows = result.get("rows", [])
    if len(rows) != len(setups) or any("stats" not in row or "selection" not in row for row in rows):
        raise ValueError("Incomplete encounter. No partial totals are available.")
    check_target(rows)
    by_action = iter(rows[i] for i in indexes)
    windows = [summarize_phase(p, [next(by_action) for _ in p.actions]) for p in phases]
    duration = sum(p.seconds for p in phases)
    damage = finite(sum(w["damage"] for w in windows))
    resources = {}
    for key in RESOURCES:
        totals = {
            k: known_sum(w["resources"][key][k] for w in windows)
            for k in ("upfront", "recovery", "balance")
        }
        balance = totals["balance"]
        totals["extraRecoveryPerSecond"] = max(0, -balance / duration) if balance is not None else None
        resources[key] = totals
    return dict(
        info,
        evidence=evidence,
        seconds=duration,
        phases=windows,
        distinctCalculations=len(rows),
        damage=damage,
        averageDps=finite(damage / duration),
        resources=resources,
        warnings=[
            "Counts and contact come from the caller. No automatic buff, overlap, hit or trigger simulation.",
            "One target. Each skill uses one PoB metric. No additional damage over time or Full DPS added.",
            (
                "Only flat upfront Life and Mana plus one recovery context per phase. No extra leech, flasks, "
                "on-hit recovery, charge generation, incoming hits, pool caps or payment timing are simulated."
            ),
            "A positive average balance does not prove that the rotation is sustainable.",
        ],
    )


def register_encounter(server, runtime, read, *, character, live_export):
    @server.tool(annotations=read)
    async def pob_encounter(
        phases: Annotated[list[Phase], Field(min_length=1, max_length=8)],
        evidence: Literal["assumed", "observed"] = "assumed",
    ) -> dict[str, Any]:
        """Estimate one target over sequential windows. All actions share one source and revision.
        Provide paid_uses and either complete burst events, hit attempts, DPS contact seconds or utility.
        Split changes in buffs into separate phases with build.combat. Include downtime in seconds.
        No automatic event detection. Recovery is counted once per phase. Check warnings and gaps.
        """
        return await asyncio.to_thread(encounter, runtime, phases, evidence, character, live_export)
