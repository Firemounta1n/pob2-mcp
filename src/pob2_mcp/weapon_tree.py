"""Search one shared tree and two or three specialized trees on a single snapshot."""

import asyncio
import math
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from typing import Annotated, Any, Literal

from pydantic import Field

from .analysis import Metrics
from .checks import Rules, violations
from .equipment import AfterEquipping, stage_equipment
from .models import Index, Operation
from .optimization import SOURCE_FIELDS, Goal, is_number, pin_snapshot, preserve_caps
from .purchases import GUARDS
from .tree_search import _POINT_STATS, _SAFETY, Points
from .weapon_routes import shortlist

Loss = Annotated[float, Field(ge=0, le=100, allow_inf_nan=False)]


class WeaponGoal(Goal):
    """One explicit weapon_set, positive metric and optional per-set limits."""

    max_loss_percent: Loss = 0
    rules: Rules | None = None


class Step(Operation):
    id: Index
    set: Literal[0, 1, 2, 3]


class Plan(Operation):
    """Detached only. List dependents too. Add each connector before its children."""

    refund: Annotated[list[Index], Field(max_length=12)]
    add: Annotated[list[Step], Field(max_length=12)]


def _check_path(before, after, plan, protected, ceiling, refunds, distance, lock):
    old, new = before["points"], after["points"]
    if any(
        old[key] != new[key]
        for key in ("limit", "cap", "unlockedSets", "level", "ascendancy", "secondaryAscendancy")
    ):
        return "point_source_changed"
    if any(before["stats"].get(k) != after["stats"].get(k) for k in _POINT_STATS):
        return "point_source_changed"
    expected = before["nodes"].copy()
    counts = [old["common"], *old["bySet"]]
    removed, added = Counter(), Counter()
    for node in plan["refund"]:
        if node in protected:
            return "protected_node"
        mode = expected.pop(str(node), None)
        if mode is None:
            return "unexpected_refund"
        removed[mode] += 1
        counts[mode] -= 1
    for step in plan["add"]:
        node, mode = step["id"], step["set"]
        if node in protected:
            return "protected_node"
        if mode > old["unlockedSets"] or str(node) in expected:
            return "invalid_destination"
        added[mode] += 1
        counts[mode] += 1
        expected[str(node)] = mode
    if lock and (added[0] or removed[0]):
        return "common_locked"
    if max(removed.values(), default=0) > refunds or max(added.values(), default=0) > distance:
        return "change_limit"
    if after["nodes"] != expected:
        return "path_changed"
    if counts != [new["common"], *new["bySet"]] or new["used"] != counts[0] + max(counts[1:]):
        return "point_mismatch"
    if max(new["bySet"]) > new["cap"] or new["used"] > ceiling:
        return "point_budget"


def _measure(before, after, goal, fields, loss):
    if before["selection"] != after["selection"]:
        return "selection_changed"
    if before["gear"] != after["gear"]:
        return "equipment_changed"
    b, t = before["stats"], after["stats"]
    if any(not is_number(t.get(k)) for k in fields):
        return "missing_metric"
    flags = violations(t, goal.rules or preserve_caps(b), b)
    if flags:
        return "constraint:" + flags[0]
    delta = {k: t[k] - b[k] for k in fields}
    gain = 100 * delta[goal.metric] / b[goal.metric]
    if not math.isfinite(gain) or any(not is_number(v) for v in delta.values()):
        return "nonfinite"
    reasons = []
    if gain < -goal.max_loss_percent - 1e-7:
        reasons.append("metric_loss")
    if "TotalEHP" in fields and t["TotalEHP"] + 1e-7 < b["TotalEHP"] * (1 - loss / 100):
        reasons.append("ehp_loss")
    if t.get("Cooldown", 0) > b.get("Cooldown", 0) + 1e-7:
        reasons.append("longer_cooldown")
    for key in GUARDS[1:] + ("FrenzyChargesMax", "EnduranceChargesMax", "PowerChargesMax"):
        if t.get(key, 0) + 1e-7 < b.get(key, 0):
            reasons.append("reduced_" + key)
    return {
        "weaponSet": goal.build.weapon_set,
        "gainPercent": gain,
        "delta": delta,
        "buildWarnings": after.get("buildWarnings", []),
        "review": reasons,
    }


def _identity(goals):
    source = goals[0].build.model_dump(include=SOURCE_FIELDS)
    if any(g.build.model_dump(include=SOURCE_FIELDS) != source for g in goals):
        raise ValueError("Use the same pinned source, name, token and digest for all weapon sets.")
    if [g.build.weapon_set for g in goals] != list(range(1, len(goals) + 1)):
        raise ValueError("Provide one goal per unlocked weapon_set in order, starting at I.")


def _describe(plan, before, after):
    def detail(row, node):
        key = str(node)
        return {
            "id": node,
            "set": row["nodes"][key],
            "name": row["names"].get(key),
            "stats": row.get("descriptions", {}).get(key, []),
            "from": row.get("anchors", {}).get(key) if row is after else None,
        }

    return {
        "refunded": [detail(before, n) for n in plan["refund"]],
        "allocated": [detail(after, step["id"]) for step in plan["add"]],
    }


def optimize_weapon_tree(
    runtime,
    goals,
    *,
    character=False,
    live_export=False,
    after_equipping=None,
    points=0,
    bonus_points=0,
    distance=3,
    max_refund=2,
    metrics=None,
    protect=None,
    max_ehp_loss_percent=0,
    lock_common=False,
    candidates=8,
    limit=3,
    plans=None,
):
    _identity(goals)
    snapshot, info = pin_snapshot(runtime, goals[0].build, character, live_export)
    info.update(stage_equipment(snapshot, [g.build for g in goals], after_equipping))
    deadline = time.monotonic() + 85
    protected = set(protect or [])
    warnings = [
        "Each result is one whole plan. Pool 0 is shared. The cost is common plus the largest paid weapon pool.",
        "Check conditional mechanics, charge generation and respec order in game. Lock essential passives explicitly.",
    ]
    info.update(
        goals=[],
        warnings=warnings,
        protected=sorted(protected),
        partialSearch=not plans,
        truncated=False,
        verified=0,
        rejected={},
        rows=[],
        review=[],
        lockCommon=lock_common,
        maxRefundPerPool=max_refund,
        maxAddPerPool=distance,
        maxEhpLossPercent=max_ehp_loss_percent,
    )
    if not plans:
        warnings.append(
            "Bounded local paths, fork pairs and refund combinations. No guarantee of global optimality."
        )

    def run(goal, batch=None):
        left = deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError
        setup = goal.build.model_dump(exclude=SOURCE_FIELDS, exclude_none=True)
        args = dict(snapshot, analysis=setup)
        if batch is None:
            setup.update(
                modeName="weapon_scan",
                distance=distance,
                refunds=max_refund,
                lockCommon=lock_common,
                metrics=list(dict.fromkeys([goal.metric, "TotalEHP"])),
            )
        else:
            setup.update(modeName="weapon_check")
            args["bundles"] = batch
        data = runtime.worker(args, timeout=left)
        if data.get("error"):
            raise ValueError(data["error"])
        return data

    def all_sets(batch=None):
        # Pin the live XML once above. Only the CPU-bound detached workers run
        # in parallel. Each process owns its Lua state, cache and time limit.
        with ThreadPoolExecutor(max_workers=len(goals)) as pool:
            return list(pool.map(lambda goal: run(goal, batch), goals))

    scans, tests = [], []
    selected = [p.model_dump() for p in plans] if plans else []
    try:
        initial = all_sets(selected if plans else None)
        for i, goal in enumerate(goals):
            if plans:
                trial = initial[i]["rows"]
                if len(trial) != len(selected) + 1:
                    raise ValueError("Incomplete verification batch.")
                tests.append(trial)
                scan = trial[0]
            else:
                scan = initial[i]
            if scan.get("error"):
                raise ValueError(scan["error"])
            budget = scan["points"]
            if budget["unlockedSets"] != len(goals) or budget["sets"] != len(goals):
                raise ValueError(
                    "Supply all unlocked sets. Check pob_weapon_sets and the third-set grant."
                )
            if scan["selection"].get("weaponSet") != i + 1:
                raise ValueError("Wrong baseline weapon set.")
            if scans and (scan["nodes"] != scans[0]["nodes"] or budget != scans[0]["points"]):
                raise ValueError("Tree allocation or passive budget differs between sets.")
            if not scans:
                # A level-derived estimate may omit campaign/league grants. Never
                # grant extra points automatically when a loaded tree exceeds it.
                confirmed = budget["limit"] + bonus_points
                ceiling = min(
                    budget["used"] + points,
                    max(budget["used"], confirmed),
                    budget["maxLimit"] + bonus_points,
                )
                info.update(
                    budget=budget,
                    ceiling=ceiling,
                    bonusPoints=bonus_points,
                    adjustedLimit=confirmed,
                    requestedPoints=points,
                    roomAtCurrentCost=[
                        max(0, min(max(budget["bySet"]), budget["cap"]) - n)
                        for n in budget["bySet"][: len(goals)]
                    ],
                )
                if budget.get("native", {}).get("bySet") != budget["bySet"]:
                    warnings.append(
                        "PoB raw counters include non-paying nodes. Paid pools exclude them."
                    )
                if bonus_points:
                    warnings.append(
                        "Caller supplied extra earned points outside PoB. Verify they are not counted twice."
                    )
                if budget["used"] + points > confirmed:
                    warnings.append(
                        "Level and quest estimate cannot confirm the full budget. No extra assumed points. Check in game."
                    )
            base = scan["stats"]
            fields = list(
                dict.fromkeys(
                    [
                        goal.metric,
                        *(metrics or []),
                        *[
                            k
                            for k in _SAFETY + GUARDS + ("Speed", "HitChance")
                            if is_number(base.get(k))
                        ],
                    ]
                )
            )
            if any(not is_number(base.get(k)) for k in fields) or base[goal.metric] <= 0:
                raise ValueError(
                    "Each goal needs a positive baseline metric and numeric report fields."
                )
            summary = {
                "metric": goal.metric,
                "weight": goal.weight,
                "maxLossPercent": goal.max_loss_percent,
                "selection": scan["selection"],
                "selectionRequest": goal.build.model_dump(exclude=SOURCE_FIELDS, exclude_none=True),
                "baseline": {k: base[k] for k in fields},
                "baselineFlags": violations(base, goal.rules),
                "buildWarnings": scan.get("buildWarnings", []),
                "coverage": {},
            }
            for scope in ("common", "weapon"):
                for action, report in scan.get(scope, {}).items():
                    if not math.isclose(
                        report["baseline"][goal.metric], base[goal.metric], rel_tol=1e-6
                    ):
                        raise ValueError("Power and exact baselines disagree.")
                    summary["coverage"][scope + "_" + action] = {
                        k: report[k] for k in ("matched", "evaluated", "skipped", "truncated")
                    }
                    info["truncated"] |= report["truncated"]
            info["goals"].append(summary)
            scans.append(scan)
        if not plans:
            selected, count = shortlist(
                scans,
                goals,
                ceiling,
                protected,
                distance,
                max_refund,
                candidates,
                lock_common,
                max_ehp_loss_percent,
            )
            info["beamSurvivors"] = count
            if not selected:
                warnings.append("No compatible routes within the local bounds.")
                return info
            tests = [result["rows"] for result in all_sets(selected)]
        for scan, batch, summary in zip(scans, tests, info["goals"]):
            if len(batch) != len(selected) + 1 or batch[0].get("error"):
                raise ValueError("Incomplete verification batch.")
            exact = batch[0]
            if any(exact[k] != scan[k] for k in ("nodes", "selection", "points", "gear")) or any(
                not math.isclose(exact["stats"][key], v, rel_tol=1e-6)
                for key, v in summary["baseline"].items()
            ):
                raise ValueError("Snapshot changed between screening and verification.")
    except TimeoutError:
        info["truncated"] = True
        warnings.append("Timed out before all sets were checked. No ranking returned.")
        return info

    rejected = Counter()
    for index, plan in enumerate(selected, 1):
        results = []
        for goal, batch, summary in zip(goals, tests, info["goals"]):
            base, after = batch[0], batch[index]
            error = after.get("error") or _check_path(
                base, after, plan, protected, ceiling, max_refund, distance, lock_common
            )
            if not error:
                outcome = _measure(base, after, goal, summary["baseline"], max_ehp_loss_percent)
                if isinstance(outcome, str):
                    error = outcome
            if error:
                rejected[f"{goal.build.weapon_set}:{error}"] += 1
                break
            results.append(outcome)
        else:
            score = sum(r["gainPercent"] * g.weight for r, g in zip(results, goals)) / sum(
                g.weight for g in goals
            )
            if not math.isfinite(score) or (score <= 1e-7 and not plans):
                rejected["no_gain"] += 1
                continue
            new = after["points"]
            reasons = [f"{r['weaponSet']}:{reason}" for r in results for reason in r["review"]]
            if new["used"] > confirmed:
                reasons.append("confirm_total_points")
            row = dict(
                plan=plan,
                scorePercent=score,
                goals=results,
                points=new,
                pointsUsed=new["used"] - budget["used"],
                reviewReasons=reasons,
                **_describe(plan, base, after),
            )
            if plans:
                row["inputIndex"] = index
            info["review" if reasons else "rows"].append(row)
    info.update(
        verified=len(selected),
        rejected=dict(rejected),
        valid=len(info["rows"]),
        needsReview=len(info["review"]),
    )
    for key in ("rows", "review"):
        info[key].sort(
            key=lambda row: (len(row["reviewReasons"]), -row["scorePercent"], len(row["refunded"]))
        )
        if not plans and "noRefund" not in info:
            for idx, row in enumerate(info[key]):
                if not row["refunded"]:
                    info["noRefund"] = {
                        "section": key,
                        "rank": idx + 1,
                        "plan": row["plan"],
                        "reviewReasons": row["reviewReasons"],
                        "gains": [result["gainPercent"] for result in row["goals"]],
                    }
                    break
        info[key] = info[key][:limit]
    return info


def register_weapon_tree(server, runtime, read, *, character, live_export):
    @server.tool(annotations=read)
    async def pob_optimize_weapon_tree(
        goals: Annotated[list[WeaponGoal], Field(min_length=2, max_length=3)],
        points: Points = 0,
        bonus_points: Points = 0,
        distance: Annotated[int, Field(ge=1, le=3)] = 3,
        max_refund: Points = 2,
        max_ehp_loss_percent: Loss = 0,
        lock_common: bool = False,
        metrics: Metrics | None = None,
        protect: Annotated[list[Index], Field(max_length=256)] | None = None,
        candidates: Annotated[int, Field(ge=1, le=12)] = 8,
        limit: Annotated[int, Field(ge=1, le=12)] = 3,
        plans: Annotated[list[Plan], Field(min_length=1, max_length=12)] | None = None,
        after_equipping: AfterEquipping | None = None,
    ) -> dict[str, Any]:
        """Jointly optimize shared and specialized passives. No edits. One goal per unlocked
        build.weapon_set in order I, II, III, with identical source identity. Higher is better.
        points limits additional spend. bonus_points adjusts the level estimate ONLY for
        verified earned points missing from PoB. distance and max_refund apply per pool.
        Protect mechanic-critical node IDs. Read review separately for unconfirmed points or
        losses. To replay pass returned plan objects in plans with the same limits and goals.
        """
        return await asyncio.to_thread(
            optimize_weapon_tree,
            runtime,
            goals,
            character=character,
            live_export=live_export,
            after_equipping=after_equipping,
            points=points,
            bonus_points=bonus_points,
            distance=distance,
            max_refund=max_refund,
            max_ehp_loss_percent=max_ehp_loss_percent,
            lock_common=lock_common,
            metrics=metrics,
            protect=protect,
            candidates=candidates,
            limit=limit,
            plans=plans,
        )
