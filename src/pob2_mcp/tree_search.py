"""Shortlist local passive changes and verify every recommendation on a pinned PoB snapshot."""

import asyncio
import math
import time
from collections import Counter
from itertools import combinations
from typing import Annotated, Any

from pydantic import Field

from .analysis import Metric, Metrics, ReportBuild
from .checks import Rules, violations
from .equipment import AfterEquipping, stage_equipment
from .models import Index
from .optimization import SOURCE_FIELDS, Goal, Weight, is_number, pin_snapshot, preserve_caps

Points = Annotated[int, Field(ge=0, le=3)]
_SAFETY = (
    "TotalEHP",
    "PhysicalMaximumHitTaken",
    "Life",
    "MaximumRage",
    "FrenzyChargesMax",
    "EnduranceChargesMax",
    "PowerChargesMax",
)
_POINT_STATS = ("ExtraPoints", "PassivePointsToWeaponSetPoints", "WeaponSetPassivePoints")


def _paths(report, protected, distance):
    out = {}
    for row in report["rows"]:
        path = tuple(row["path"])
        if (
            row["set"] != 0
            or row["kind"] not in ("Normal", "Notable")
            or row.get("hasChoice")
            or row.get("protectedPath")
            or not 1 <= len(path) <= distance
            or len(set(path)) != len(path)
            or not protected.isdisjoint(path)
        ):
            continue
        out[row["id"], path] = row
    return out


def _estimate(scans, goals, mode):
    # Only use a route if every selected setup agrees on its exact path.
    shared = set.intersection(*(set(scan[mode]) for scan in scans))
    routes = []
    for key in shared:
        score = 0.0
        safety = 0.0
        for scan, goal in zip(scans, goals):
            row = scan[mode][key]
            score += goal.weight * row["delta"][goal.metric] / scan["base"][goal.metric]
            ehp = scan["base"].get("TotalEHP")
            if ehp:
                safety += goal.weight * row["delta"].get("TotalEHP", 0) / ehp
        routes.append((score, safety, key[0], key[1]))
    return sorted(routes, key=lambda a: (-a[0], -a[1], a[2]))


def _shortlist(scans, goals, points, max_refund, candidates):
    adds = _estimate(scans, goals, "add")
    refunds = _estimate(scans, goals, "remove")
    # Keep a small pool per length, so cheap single refunds can also fund longer
    # paths. Overlap, mixed pools and changes in actual path cost are rejected.
    pool = []
    for size in range(1, max_refund + 1):
        pool.extend([r for r in refunds if len(r[3]) == size][:10])
    by_cost = {0: [(0, 0, (), ())]}
    for size in range(1, max_refund + 1):
        for group in combinations(pool, size):
            path = tuple(node for r in group for node in r[3])
            if len(path) > max_refund or len(set(path)) != len(path):
                continue
            by_cost.setdefault(len(path), []).append(
                (sum(r[0] for r in group), sum(r[1] for r in group), tuple(r[2] for r in group), path)
            )
    for options in by_cost.values():
        options.sort(key=lambda r: (-r[0], -r[1], r[2]))

    choices = []
    for score, safety, end, path in adds:
        needed = max(0, len(path) - points)
        for turn, (refund_score, defence, roots, removed) in enumerate(by_cost.get(needed, [])[:4]):
            rank = (-score - refund_score, -safety - defence, len(removed), turn, end, roots)
            choices.append((rank, end, path, roots, removed))
    # Include the best no-refund option, then diversify across destinations
    # and refund roots. Otherwise one invalid donor can exhaust the shortlist.
    choices.sort()
    shortlist = []
    seen = set()
    for choice in choices:
        _, end, path, roots, removed = choice
        if not removed:
            shortlist.append(choice)
            seen.add((end, roots))
            break
    for index, budget in ((1, (candidates + 1) // 2), (3, candidates)):
        used = {c[index] for c in shortlist}
        for choice in choices:
            if len(shortlist) >= budget:
                break
            if choice[index] not in used:
                used.add(choice[index])
                shortlist.append(choice)
                seen.add((choice[1], choice[3]))
    shortlist.extend(c for c in choices if (c[1], c[3]) not in seen)
    names = {node: row["name"] for (node, _), row in scans[0]["remove"].items()}
    selected = []
    for _, end, path, roots, removed in shortlist[:candidates]:
        actions = [{"op": "tree", "action": "remove", "node": n} for n in roots]
        actions.append({"op": "tree", "action": "allocate", "node": end})
        selected.append(
            {
                "name": scans[0]["add"][end, path]["name"],
                "changes": actions,
                "allocated": list(path),
                "refunded": sorted(removed),
                "refundNames": [names.get(node) for node in sorted(removed)],
                "pointsUsed": len(path) - len(removed),
            }
        )
    return selected, len(choices)


def _check(base, trial, candidate, goal, metrics, rules, points, protected):
    if trial.get("error"):
        return "invalid_change"
    if trial["selection"] != base["selection"]:
        return "selection_changed"
    before, after = base["nodes"], trial["nodes"]
    if any(before[k] != after[k] for k in before.keys() & after.keys()):
        return "weapon_set_changed"
    added, removed = after.keys() - before.keys(), before.keys() - after.keys()
    if any(after[k] for k in added) or any(before[k] for k in removed):
        return "specialized_points"
    if not protected.isdisjoint(map(int, removed)):
        return "protected_node"
    if not 0 <= len(added) - len(removed) <= points:
        return "point_budget"
    if set(map(int, added)) != set(candidate["allocated"]) or set(map(int, removed)) != set(
        candidate["refunded"]
    ):
        return "path_changed"
    b, t = base["stats"], trial["stats"]
    if any(b.get(key) != t.get(key) for key in _POINT_STATS):
        return "passive_budget_changed"
    if any(not is_number(t.get(key)) for key in metrics):
        return "missing_metric"
    flags = violations(t, rules if rules is not None else preserve_caps(b), b)
    if flags:
        return "constraint:" + flags[0]
    delta = {key: t[key] - b[key] for key in metrics}
    gain = 100 * delta[goal.metric] / b[goal.metric]
    if not math.isfinite(gain) or not all(math.isfinite(v) for v in delta.values()):
        return "nonfinite"
    return {"gainPercent": gain, "delta": delta, "buildWarnings": trial.get("buildWarnings", [])}


def optimize_tree(
    runtime,
    goals,
    *,
    character=False,
    live_export=False,
    after_equipping=None,
    points=0,
    max_refund=2,
    metrics=None,
    rules=None,
    protect=None,
    candidates=8,
    limit=3,
):
    identity = goals[0].build.model_dump(include=SOURCE_FIELDS)
    if any(g.build.model_dump(include=SOURCE_FIELDS) != identity for g in goals):
        raise ValueError("All goals must use the same source, name, digest and live token.")
    if not points and not max_refund:
        raise ValueError("Allow at least one free point or refund.")
    snapshot, info = pin_snapshot(runtime, goals[0].build, character, live_export)
    info.update(stage_equipment(snapshot, [g.build for g in goals], after_equipping))
    deadline = time.monotonic() + 85
    protected = set(protect or [])
    distance = min(3, points + max_refund)
    warnings = [
        "Local shortlist only. One common path per trial. No global optimum or level-up simulation.",
        "Free points are caller-supplied. Check conditional effects, point availability and build warnings.",
        "Excludes specializations, choices, keystones and socket routes. Protect mandatory nodes explicitly.",
    ]
    info.update(
        points=points,
        maxRefund=max_refund,
        protected=sorted(protected),
        goals=[],
        warnings=warnings,
        scope="common",
        rows=[],
        truncated=False,
        verified=0,
        rejected={},
        partialSearch=True,
    )

    def run(goal, kind, **kwargs):
        left = deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError()
        opts = goal.build.model_dump(exclude=SOURCE_FIELDS, exclude_none=True)
        args = {"analysis": dict(opts, modeName=kind)}
        if kind == "bundles":
            args["bundles"] = kwargs["bundles"]
        else:
            args["analysis"].update(kwargs)
        result = runtime.worker(dict(snapshot, **args), timeout=left)
        if "error" in result:
            raise ValueError(result["error"])
        return result

    scans = []
    try:
        for goal in goals:
            scan = {"remove": {}}
            summary = {
                "metric": goal.metric,
                "weight": goal.weight,
                "selectionRequest": goal.build.model_dump(exclude=SOURCE_FIELDS, exclude_none=True),
            }
            for code, mode, cap in (
                ("add", "unallocated", distance),
                ("remove", "allocated", max_refund),
            ):
                if not cap:
                    continue
                report = run(
                    goal,
                    "power",
                    mode=mode,
                    distance=cap,
                    scope="common",
                    sort="gain",
                    limit=1200,
                    offset=0,
                    metrics=list(dict.fromkeys([goal.metric, "TotalEHP"])),
                )
                base = report["baseline"]
                if budget := report.get("pointBudget"):
                    if "pointBudget" in info and info["pointBudget"] != budget:
                        raise ValueError("Passive point budget differs between setups.")
                    if "pointBudget" not in info:
                        info["pointBudget"] = budget
                        info["projected"] = points > budget["free"]
                        if info["projected"]:
                            warnings.append(
                                "Requested points exceed the level estimate. Treat results as projections. "
                                "Verify points in game and replay across every unlocked weapon set."
                            )
                if not is_number(base.get(goal.metric)) or base[goal.metric] <= 0:
                    raise ValueError(
                        "A weighted percentage requires a positive baseline metric for every goal."
                    )
                if code == "add":
                    scan.update(base=base, selection=report["selection"])
                    summary.update(
                        selection=report["selection"],
                        baseline=base,
                        buildWarnings=report.get("buildWarnings", []),
                    )
                elif scan["selection"] != report["selection"] or scan["base"] != base:
                    raise ValueError("PoB selection or baseline changed between scans.")
                scan[code] = _paths(report, protected, cap)
                summary[code] = {
                    "evaluated": report["evaluated"],
                    "eligible": len(scan[code]),
                    "truncated": report["truncated"],
                    "skipped": report["skipped"],
                }
                info["truncated"] |= report["truncated"]
            info["goals"].append(summary)
            scans.append(scan)

        selected, count = _shortlist(scans, goals, points, max_refund, candidates)
        info.update(shortlisted=len(selected), localCandidates=count)
        if not selected:
            warnings.append("No eligible path within the budget and protected nodes.")
            return info
        tests = []
        for goal, summary in zip(goals, info["goals"]):
            batch = run(goal, "bundles", bundles=[choice["changes"] for choice in selected])["rows"]
            base = batch[0]
            if base.get("error") or len(batch) != len(selected) + 1:
                raise ValueError("Could not verify the baseline and complete candidate list.")
            if base["selection"] != summary["selection"] or not math.isclose(
                base["stats"][goal.metric], summary["baseline"][goal.metric], rel_tol=1e-6
            ):
                raise ValueError("The exact calculation differs from the Power Report baseline.")
            fields = list(
                dict.fromkeys(
                    [
                        goal.metric,
                        *(metrics or []),
                        *[k for k in _SAFETY if is_number(base["stats"].get(k))],
                    ]
                )
            )
            if any(not is_number(base["stats"].get(k)) for k in fields):
                raise ValueError("Requested metric missing from the exact baseline.")
            summary["baseline"] = {k: base["stats"][k] for k in fields}
            summary["baselineFlags"] = violations(base["stats"], rules)
            tests.append((goal, base, fields, batch[1:]))
    except TimeoutError:
        info["truncated"] = True
        warnings.append(
            "Time budget exhausted before all objectives were validated. No recommendations returned."
        )
        return info
    rejected = Counter()
    for i, choice in enumerate(selected):
        results = []
        for goal, base, fields, rows in tests:
            outcome = _check(base, rows[i], choice, goal, fields, rules, points, protected)
            if isinstance(outcome, str):
                rejected[outcome] += 1
                break
            results.append(outcome)
        else:
            score = sum(g.weight * r["gainPercent"] for g, r in zip(goals, results)) / sum(
                g.weight for g in goals
            )
            if score > 0 and math.isfinite(score):
                info["rows"].append(dict(choice, scorePercent=score, goals=results))
            else:
                rejected["no_gain"] += 1
    info["rejected"] = dict(rejected)
    info["verified"] = len(selected)
    info["valid"] = len(info["rows"])
    info["rows"].sort(key=lambda row: (-row["scorePercent"], len(row["refunded"]), row["allocated"]))
    info["rows"] = info["rows"][:limit]
    return info


def register_tree_search(server, runtime, read, *, character, live_export):
    @server.tool(annotations=read)
    async def pob_optimize_tree(
        build: ReportBuild,
        metric: Metric = "TotalDPS",
        weight: Weight = 1.0,
        additional: Annotated[list[Goal], Field(max_length=2)] | None = None,
        points: Points = 0,
        max_refund: Points = 2,
        rules: Rules | None = None,
        metrics: Metrics | None = None,
        protect: Annotated[list[Index], Field(max_length=128)] | None = None,
        candidates: Annotated[int, Field(ge=1, le=12)] = 8,
        limit: Annotated[int, Field(ge=1, le=10)] = 3,
        after_equipping: AfterEquipping | None = None,
    ) -> dict[str, Any]:
        """Verify common-tree swaps or 1–3 new points on one pinned snapshot. No edits.
        Rank by weighted percentage gains for up to three setups of the same source. Each
        additional goal supplies its own build, metric and weight. Higher is better.
        Protect mechanic-critical node IDs and use rules.minimums for required stats.
        Read exact deltas and warnings. This bounded shortlist is not a global optimum.
        """
        goals = [Goal(build=build, metric=metric, weight=weight), *(additional or [])]
        return await asyncio.to_thread(
            optimize_tree,
            runtime,
            goals,
            character=character,
            live_export=live_export,
            after_equipping=after_equipping,
            points=points,
            max_refund=max_refund,
            rules=rules,
            metrics=metrics,
            protect=protect,
            candidates=candidates,
            limit=limit,
        )
