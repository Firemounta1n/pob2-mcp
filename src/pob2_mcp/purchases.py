"""Reprice vetted gear and complete support alternatives on one frozen build."""

import asyncio
import math
import time
from collections import Counter
from decimal import Decimal
from itertools import combinations
from typing import Annotated, Any, Literal

from pydantic import Field, model_validator

from .checks import Rules, violations
from .models import Equip, Name, Operation, Skill
from .optimization import SOURCE_FIELDS, Goal, is_number, pin_snapshot, preserve_caps

Price = Annotated[float, Field(ge=0, le=1e9, allow_inf_nan=False)]
Action = Annotated[Equip | Skill, Field(discriminator="op")]
GUARDS = ("Cooldown", "Duration", "AreaOfEffectRadiusMetres")
CONTEXT = (
    *GUARDS,
    "TotalEHP",
    "PhysicalMaximumHitTaken",
    "ManaCost",
    "LifeCost",
    "LifePerSecondCost",
    "SpiritUnreserved",
    "MaximumRage",
    "Speed",
)


class Scenario(Goal):
    """Select a separate map, boss or other configuration. Higher metric values are better."""

    max_loss_percent: Annotated[float, Field(ge=0, le=100, allow_inf_nan=False)] = 0


class Option(Operation):
    """One indivisible purchase or free alternative. Use the same listing key for the same item."""

    key: Name
    cost: Price
    changes: Annotated[list[Action], Field(min_length=1, max_length=5)]

    @model_validator(mode="after")
    def check_package(self):
        for change in self.changes:
            if isinstance(change, Equip):
                if not change.slot.strip() or change.id == 0 or len(self.changes) != 1:
                    raise ValueError("An item option must equip one item.")
            elif (
                not change.gem
                or change.gem < 2
                or not change.name
                or change.remove
                or change.main
                or change.enabled is not None
                or change.group_enabled is not None
            ):
                raise ValueError("Provide existing support replacements from pob_optimize_links.")
        if isinstance(self.changes[0], Skill) and (
            len({c.group for c in self.changes}) != 1
            or len({c.gem for c in self.changes}) != len(self.changes)
        ):
            raise ValueError("Use one replacement per socket in a single group.")
        return self

    def destination(self):
        first = self.changes[0]
        return ("item", first.slot) if isinstance(first, Equip) else ("group", first.group)


def packages(options, budget, max_picks):
    if len({o.key for o in options}) != len(options):
        raise ValueError("Use one unique key per listing or support package.")
    choices = []
    limit = Decimal(str(budget))
    for n in range(1, max_picks + 1):
        for combo in combinations(options, n):
            if len({o.destination() for o in combo}) < n:
                continue
            cost = sum(Decimal(str(o.cost)) for o in combo)
            if cost <= limit:
                choices.append((combo, cost))
                if len(choices) > 16:
                    raise ValueError(
                        "Over 16 affordable combinations. Narrow options or reduce max_picks."
                    )
    return choices


def compare(goal, base, trial, rules, allow_tradeoffs):
    if trial.get("error"):
        return trial["error"]
    if trial["selection"] != base["selection"]:
        return "selection_changed"
    if trial["issues"]:
        return trial["issues"][0]
    if set(base["applied"]) - set(trial["applied"]):
        return "lost_support"
    before, after = base["stats"], trial["stats"]
    flags = violations(after, rules if rules is not None else preserve_caps(before), before)
    if flags:
        return "constraint:" + flags[0]
    if not is_number(after.get(goal.metric)):
        return "missing_metric"
    loss = []
    if after.get("Cooldown", 0) > before.get("Cooldown", 0):
        loss.append("longer_cooldown")
    for stat in GUARDS[1:]:
        if after.get(stat, 0) < before.get(stat, 0):
            loss.append("reduced_" + stat)
    if loss and not allow_tradeoffs:
        return loss[0]
    gain = (after[goal.metric] / before[goal.metric] - 1) * 100
    if not math.isfinite(gain) or gain < -goal.max_loss_percent - 1e-8:
        return "goal_floor"
    delta = {
        k: after[k] - before[k]
        for k in (goal.metric, *CONTEXT)
        if is_number(before.get(k)) and is_number(after.get(k))
    }
    return {
        "gainPercent": gain,
        "delta": delta,
        "flags": loss,
        "buildWarnings": trial.get("buildWarnings", []),
    }


def plan(
    runtime, goals, options, budget, currency, max_picks, rules, allow_tradeoffs, character, live_export
):
    source = goals[0].build.model_dump(include=SOURCE_FIELDS)
    if any(g.build.model_dump(include=SOURCE_FIELDS) != source for g in goals):
        raise ValueError("All scenarios must use the same build and revision.")
    choices = packages(options, budget, max_picks)
    snapshot, info = pin_snapshot(runtime, goals[0].build, character, live_export)
    return replay(
        runtime, snapshot, info, goals, choices, budget, currency, max_picks, rules, allow_tradeoffs
    )


def replay(
    runtime,
    snapshot,
    info,
    goals,
    choices,
    budget,
    currency,
    max_picks,
    rules,
    allow_tradeoffs,
    *,
    deadline=None,
    trade=False,
):
    """Rebuild each shortlisted option set on the same source as its preliminary evaluation."""
    info.update(
        currency=currency,
        budget=budget,
        maxPicks=max_picks,
        checked=0,
        rows=[],
        goals=[],
        rejected=[],
        priceSource="supplied",
        truncated=False,
        decision="keep",
        warnings=[
            "Only supplied options and prices. Verify listings, trigger conditions, costs and uptime independently.",
            "Weights express priorities. The score is a weighted percent change across setups.",
        ],
    )
    if not choices:
        info["warnings"].append("No affordable options.")
        return info
    bundles = [
        [c.model_dump(exclude_none=True) for o in combo for c in o.changes] for combo, _ in choices
    ]
    if deadline is None:
        deadline = time.monotonic() + 85
    checks = []
    for goal in goals:
        setup = goal.build.model_dump(exclude=SOURCE_FIELDS, exclude_none=True)
        try:
            left = deadline - time.monotonic()
            if left <= 0:
                raise TimeoutError
            out = runtime.worker(
                dict(
                    snapshot,
                    analysis=dict(setup, modeName="purchases"),
                    bundles=bundles,
                    **({"tradeFinal": True} if trade else {}),
                ),
                timeout=left,
            )
        except TimeoutError:
            info.update(truncated=True, decision="incomplete")
            info["warnings"].append("Timeout before all scenarios were checked. No ranking returned.")
            return info
        rows = out.get("rows", [])
        if len(rows) != len(choices) + 1 or rows[0].get("error") or rows[0].get("issues"):
            raise ValueError("Cannot verify the active setup and every package.")
        base = rows[0]
        stats = base["stats"]
        if not is_number(stats.get(goal.metric)) or stats[goal.metric] <= 0:
            raise ValueError("Choose a metric with a positive baseline.")
        info["goals"].append(
            {
                "selection": base["selection"],
                "selectionRequest": setup,
                "metric": goal.metric,
                "weight": goal.weight,
                "maxLossPercent": goal.max_loss_percent,
                "baseline": {
                    key: stats[key] for key in (goal.metric, *CONTEXT) if is_number(stats.get(key))
                },
                "buildWarnings": base.get("buildWarnings", []),
            }
        )
        checks.append((goal, base, rows[1:]))
    covered = {b["selection"]["group"] for _, b, _ in checks}
    for i, (combo, cost) in enumerate(choices):
        keys = [o.key for o in combo]
        if any(c["op"] == "skill" and c["group"] not in covered for c in bundles[i]):
            raise ValueError("Include a scenario for every changed support group.")
        impacts = []
        for j, (goal, base, rows) in enumerate(checks):
            result = compare(goal, base, rows[i], rules, allow_tradeoffs)
            if isinstance(result, str):
                info["rejected"].append({"keys": keys, "goal": j + 1, "reason": result})
                break
            if trade:
                lost = Counter(base.get("grantedSkills", [])) - Counter(
                    rows[i].get("grantedSkills", [])
                )
                result["lostGrantedSkills"] = sorted(lost.elements())
                if "resolvedGroup" in rows[i]:
                    result["resolvedGroup"] = rows[i]["resolvedGroup"]
            impacts.append(result)
        else:
            score = sum(r["gainPercent"] * g.weight for r, g in zip(impacts, goals)) / sum(
                g.weight for g in goals
            )
            info["rows"].append(
                {
                    "keys": keys,
                    "cost": float(cost),
                    "left": float(Decimal(str(budget)) - cost),
                    "scorePercent": score,
                    "goals": impacts,
                }
            )
    info["checked"] = len(choices)
    info["rows"].sort(key=lambda row: (-row["scorePercent"], row["cost"], len(row["keys"])))
    update_frontier(info)
    return info


def update_frontier(info):
    # An option belongs on the frontier only when paying more improves on keeping the build.
    best = 0
    frontier = []
    for row in sorted(info["rows"], key=lambda row: (row["cost"], -row["scorePercent"])):
        if math.isfinite(row["scorePercent"]) and row["scorePercent"] > best + 1e-8:
            best = row["scorePercent"]
            frontier.append({k: row[k] for k in ("keys", "cost", "scorePercent")})
    info["frontier"] = frontier
    info["decision"] = "upgrade" if frontier else "keep"


def register_purchases(server, runtime, read, *, character, live_export):
    @server.tool(annotations=read)
    async def pob_plan_upgrades(
        goals: Annotated[list[Scenario], Field(min_length=1, max_length=3)],
        options: Annotated[list[Option], Field(min_length=1, max_length=10)],
        budget: Price,
        currency: Literal["div", "ex", "c"],
        max_picks: Annotated[int, Field(ge=1, le=3)] = 2,
        rules: Rules | None = None,
        allow_tradeoffs: bool = False,
    ) -> dict[str, Any]:
        """Test up to 16 affordable packages on one snapshot across up to three weighted setups.
        Supply a distinct key, total cost and changes per item or complete support alternative.
        Use validated English item text or inventory id and one goal for each support group.
        Source prices separately in the same currency. No market request. Check frontier and rejected.
        Default protects every objective, cooldown, duration and radius. Verify actual uptime separately.
        """
        return await asyncio.to_thread(
            plan,
            runtime,
            goals,
            options,
            budget,
            currency,
            max_picks,
            rules,
            allow_tradeoffs,
            character,
            live_export,
        )
