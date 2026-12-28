"""Compare a newly opened passive socket plus one jewel with ordinary branches."""

import asyncio
import math
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from itertools import combinations
from typing import Annotated, Any, Literal

from pydantic import Field

from .character import match_live_character
from .checks import EXTRA_STATS, METRICS, Rules
from .equipment import AfterEquipping, stage_equipment
from .jewels import (
    MAX_CANDIDATES,
    MAX_PROBES,
    Jewel,
    _baseline,
    _compact,
    _mean,
    _rank,
    _valid_ehp,
    candidates_for,
)
from .market import Market
from .models import Index
from .optimization import SOURCE_FIELDS, pin_snapshot
from .purchases import GUARDS, Price, Scenario, compare, update_frontier
from .trade_links import TradeLocale, offer_urls
from .trade_optimizer import Run, remaining
from .tree_search import _estimate, _paths, _shortlist

MAX_ROUTES = 8


def _donors(scans, goals, max_refund):
    """Bounded low-loss combinations of independent, whole common refunds."""
    rows = _estimate(scans, goals, "remove")
    result = {0: [(0, 0, (), ())]}
    pool = []
    for cost in range(1, max_refund + 1):
        pool.extend([r for r in rows if len(r[3]) == cost][:10])
    seen = set()
    for count in range(1, max_refund + 1):
        for group in combinations(pool, count):
            path = tuple(sorted(node for r in group for node in r[3]))
            if len(path) > max_refund or len(set(path)) != len(path) or path in seen:
                continue
            seen.add(path)
            result.setdefault(len(path), []).append(
                (-sum(r[0] for r in group), -sum(r[1] for r in group), tuple(r[2] for r in group), path)
            )
    for options in result.values():
        options.sort()
    return result


def _routes(catalog, scans, goals, points, max_refund, protect, targets, attribute, report):
    refunds = _donors(scans, goals, max_refund)
    names = {node: row["name"] for (node, _), row in scans[0]["remove"].items()}
    options = []
    missing = []
    for r in catalog["routes"]:
        path = r["path"]
        if targets and r["node"] not in targets:
            continue
        reason = r.get("blocked")
        needed = max(0, len(path) - points)
        if protect.intersection(path):
            reason = "protected_path"
        if needed > max_refund:
            reason = reason or "point_budget"
        donors = [row for row in refunds.get(needed, []) if r["fromNode"] not in row[3]]
        if reason or not donors:
            missing.append(
                {
                    "node": r["node"],
                    "distance": len(path),
                    "missing": max(0, needed - max_refund),
                    "reason": reason or "no_eligible_refund",
                    "attributes": r["attributes"],
                }
            )
            continue
        for slot, (_, _, roots, removed) in enumerate(donors[:3]):
            changes = [{"op": "tree", "action": "remove", "node": n} for n in roots]
            for node in path:
                changes.append({"op": "tree", "action": "allocate", "node": node})
                if node in r["attributes"]:
                    changes.append(
                        {"op": "tree", "action": "attribute", "node": node, "attribute": attribute}
                    )
            options.append(
                (
                    slot,
                    {
                        "kind": "socket",
                        "node": r["node"],
                        "fromNode": r["fromNode"],
                        "fromName": r["fromName"],
                        "allocated": path,
                        "allocatedNames": r["names"],
                        "refunded": list(removed),
                        "refundNames": [names.get(n) for n in removed],
                        "pointsUsed": len(path) - len(removed),
                        "changes": changes,
                    },
                )
            )
    report["nearMissing"] = missing[:8]
    options.sort(key=lambda t: t[0])
    return [plan for _, plan in options]


def _changed(base, row, plan, *, open_only=False):
    """Enforce exact before/after point pools and unchanged previous sockets."""
    if row.get("error"):
        return row["error"]
    if row.get("issues"):
        return row["issues"][0]
    if row["selection"] != base["selection"]:
        return "selection_changed"
    if base["grants"] != row["grants"]:
        return "granted_skills_changed"
    expected = dict(base["nodes"])
    for node in plan["refunded"]:
        if expected.pop(str(node), None) != 0:
            return "invalid_refund"
    for node in plan["allocated"]:
        if str(node) in expected:
            return "invalid_allocation"
        expected[str(node)] = 0
    if row["nodes"] != expected:
        return "unexpected_tree_change"
    before, after = base["points"], row["points"]
    if any(
        before[k] != after[k]
        for k in (
            "bySet",
            "cap",
            "unlockedSets",
            "limit",
            "level",
            "ascendancy",
            "secondaryAscendancy",
        )
    ) or any(after[k] - before[k] != plan["pointsUsed"] for k in ("common", "used")):
        return "point_budget_changed"
    slots = dict(row["sockets"])
    if plan["kind"] == "socket":
        current = slots.pop(str(plan["node"]), None)
        if current is None or (current == 0) != open_only:
            return "unexpected_socket"
    if slots != dict(base["sockets"]):
        return "existing_socket_changed"


def _candidates(catalog, items, budget, report):
    limited = {}
    for meta in dict(catalog["current"]).values():
        if key := meta.get("limitKey"):
            count, limit = limited.get(key, (0, meta["limit"]))
            limited[key] = count + 1, min(limit, meta["limit"])
    eligible = {}
    excluded = {}
    for i, (item, meta) in enumerate(zip(items, catalog["candidates"], strict=True)):
        reason = meta.get("error")
        if not reason and item.cost > budget:
            reason = "over_budget"
        if not reason and (key := meta.get("limitKey")) in limited:
            count, cap = limited[key]
            if count + 1 > min(cap, meta["limit"]):
                reason = "jewel_limit"
        if reason:
            excluded[item.key] = reason
        else:
            eligible[i] = set(meta["valid"])
    report["excluded"] = excluded
    return eligible


def _attached(plan, item, meta, receipts, report):
    slot = f"Jewel {plan['node']}"
    equip = {"op": "equip", "slot": slot, **item.change()}
    offer = {"key": item.key, "name": meta["name"], "slot": slot, "cost": item.cost}
    if item.key in receipts:
        raw, locale = receipts[item.key]
        selector = meta["selector"]
        offer.update(
            run_id=raw["run_id"],
            price=raw["price"],
            receivedAt=raw["receivedAt"],
            matchedStats=len(selector["filters"]),
            **offer_urls(report["league"], raw, selector, locale),
        )
    return dict(plan, key=item.key, cost=item.cost, offer=offer, changes=[*plan["changes"], equip])


def _order(row):
    return -row["scorePercent"], row["cost"], len(row["refunded"]), len(row["allocated"])


def optimize_socket_paths(
    runtime,
    goals,
    *,
    character=False,
    live_export=False,
    after_equipping=None,
    points=0,
    max_refund=0,
    protect=None,
    candidates=None,
    run_ids=None,
    budget=0,
    currency="div",
    allow_stale=False,
    max_ehp_loss_percent=0,
    rules=None,
    allow_tradeoffs=False,
    link_locale=None,
    limit=5,
    final_limit=8,
    target_nodes=None,
    attribute=None,
):
    if not (0 <= points <= 6 and 0 <= max_refund <= 3 and points + max_refund):
        raise ValueError("Provide 0–6 free common points and/or 1–3 refundable common points.")
    if not 2 <= final_limit <= 16 or not 1 <= limit <= 16:
        raise ValueError("Use 2–16 finalist slots and a result limit of 1–16.")
    first = goals[0].build
    if any(
        g.build.model_dump(include=SOURCE_FIELDS) != first.model_dump(include=SOURCE_FIELDS)
        for g in goals
    ):
        raise ValueError("Use one build and revision for all socket-path goals.")
    protected = set(protect or [])
    report = {
        "budget": budget,
        "currency": currency,
        "points": points,
        "maxRefund": max_refund,
        "protected": sorted(protected),
        "submitted": False,
        "availabilityVerified": False,
        "decision": "keep",
        "rows": [],
        "frontier": [],
        "goals": [],
        "checked": 0,
        "rejected": [],
        "coverage": {},
        "truncated": False,
        "exhaustive": False,
        "warnings": [
            "Bounded local search of common paths. One new socket per plan. Existing jewels stay equipped.",
            "Free common points are caller-supplied. Verify earned rewards and any game-side point deficit.",
            "Check listing availability, unknown effects and situational passives before purchases or refunds.",
        ],
    }
    items, receipts, rules = candidates_for(
        runtime,
        first,
        character,
        live_export,
        candidates or [],
        run_ids or [],
        currency,
        budget,
        rules,
        allow_stale,
        link_locale,
        report,
    )
    snapshot, info = pin_snapshot(runtime, first, character, live_export)
    info.update(stage_equipment(snapshot, [g.build for g in goals], after_equipping))
    report.update(info)
    deadline = time.monotonic() + 150
    coverage = report["coverage"]
    inputs = [item.change() for item in items]
    metrics = sorted(
        {
            *METRICS,
            *EXTRA_STATS,
            *GUARDS,
            "AreaOfEffectRadius",
            *(g.metric for g in goals),
            *(rules.minimums if rules else {}),
        }
    )
    distance = points + max_refund

    def run(index, options, changes=None):
        req = dict(snapshot, analysis=_compact(goals[index]), jewels=options)
        if changes:
            req["bundles"] = changes
        out = runtime.worker(req, timeout=remaining(deadline))
        if out.get("error"):
            raise ValueError("Native socket-path calculation failed: " + out["error"])
        return out

    def parallel(func):
        with ThreadPoolExecutor(max_workers=3) as pool:
            return list(pool.map(func, range(len(goals))))

    def scan(index):
        goal = goals[index]
        data = run(
            index,
            {
                "paths": {
                    "distance": distance,
                    "refunds": max_refund,
                    "metrics": list(dict.fromkeys([goal.metric, "TotalEHP"])),
                    "attribute": attribute,
                },
                "catalog": True,
                "candidates": inputs if index == 0 else [],
            },
        )
        _baseline(goal, data)
        return data

    def replay(index, opts, plans, base):
        out = run(index, opts, [r["changes"] for r in plans])
        rows = out.get("rows", [])
        if len(rows) != len(plans) + 1:
            raise ValueError("Incomplete socket-path replay.")
        _baseline(goals[index], rows[0])
        if (
            rows[0]["selection"] != base["selection"]
            or rows[0]["nodes"] != base["nodes"]
            or rows[0]["sockets"] != base["sockets"]
            or rows[0]["stats"][goals[index].metric] != base["stats"][goals[index].metric]
        ):
            raise ValueError("Baseline changed during socket-path replay.")
        return rows[1:]

    def search():
        bases = parallel(scan)
        cat = bases[0]
        report.update(native=cat["points"], candidates=len(items), attribute=attribute)
        # A caller may intentionally compare next level or an earned point not recorded in XML.
        report["projected"] = points > cat["points"]["free"]
        if report["projected"]:
            report["warnings"].append(
                "Requested free points exceed the native estimate. Treat this as a projection until confirmed."
            )
        scans = []
        for g, base in zip(goals, bases):
            if (
                base["nodes"] != cat["nodes"]
                or base["sockets"] != cat["sockets"]
                or base["points"] != cat["points"]
                or base["routes"] != cat["routes"]
            ):
                raise ValueError(
                    "Selected goals use different passive paths, sockets or point budgets."
                )
            add = base["unallocated"]
            remove = base.get("allocated", {"rows": [], "skipped": 0, "truncated": False})
            report["truncated"] |= (
                add["truncated"] or remove["truncated"] or bool(add["skipped"] + remove["skipped"])
            )
            scans.append(
                {
                    "base": base["stats"],
                    "add": _paths(add, protected, distance),
                    "remove": _paths(remove, protected, max_refund),
                }
            )
            report["goals"].append(
                {
                    "selection": base["selection"],
                    "metric": g.metric,
                    "weight": g.weight,
                    "base": base["stats"][g.metric],
                    "buildWarnings": base.get("buildWarnings", []),
                }
            )
        allowed = _candidates(cat, items, budget, report)
        if any(m.get("assumedLimit") for m in [*dict(cat["current"]).values(), *cat["candidates"]]):
            report["warnings"].append(
                "Applied a one-per-title limit where PoB supplied no unique jewel limit."
            )
        routes = _routes(
            cat, scans, goals, points, max_refund, protected, set(target_nodes or []), attribute, report
        )
        coverage["reachable"] = sorted({r["node"] for r in routes})
        compatible = [r for r in routes if any(r["node"] in nodes for nodes in allowed.values())]
        branches, count = _shortlist(scans, goals, points, max_refund, min(4, max(1, final_limit // 3)))
        for b in branches:
            end = b["changes"][-1]["node"]
            b.update(
                kind="branch",
                key=None,
                cost=0,
                node=end,
                fromNode=scans[0]["add"][end, tuple(b["allocated"])].get("root"),
            )
        coverage.update(
            branchPlans=count,
            branchFinalists=len(branches),
            socketPlans=len(compatible),
            screened=0,
            socketFinalists=0,
        )
        limit_routes = min(MAX_ROUTES, MAX_PROBES // max(1, len(allowed)))
        truncated = len(compatible) > limit_routes or count > len(branches)
        compatible = compatible[:limit_routes]
        ranked = []
        if compatible:
            opts = {
                "routeScreen": True,
                "candidates": inputs,
                "plans": [[-i - 1] for i in allowed],
                "metrics": metrics,
                "full": any(x in metrics for x in ("FullDPS", "FullDotDPS")),
            }
            batches = parallel(lambda i: replay(i, opts, compatible, bases[i]))
            flags = Counter()
            for plan, results in zip(compatible, zip(*batches, strict=True), strict=True):
                errors = [
                    _changed(base, row, plan, open_only=True)
                    for base, row in zip(bases, results, strict=True)
                ]
                if any(errors):
                    flags[next(e for e in errors if e)] += 1
                    continue
                if any(len(row["trials"]) != len(allowed) for row in results):
                    raise ValueError("Incomplete socket-path jewel screen.")
                coverage["screened"] += len(allowed)
                for pos, (j, nodes) in enumerate(allowed.items()):
                    if plan["node"] not in nodes:
                        flags["incompatible"] += 1
                        continue
                    trials = [r["trials"][pos] for r in results]
                    score, warning = _rank(
                        goals, bases, trials, rules, allow_tradeoffs, max_ehp_loss_percent
                    )
                    if warning:
                        flags[warning] += 1
                    if score is not None:
                        ranked.append((bool(warning), -score, items[j].cost, j, plan))
            coverage["screenFlags"] = dict(flags)
        ranked.sort(key=lambda t: t[:4])
        # Include the strongest socket path, the cheapest positive alternative,
        # then distinct routes/listings before additional refund permutations.
        picks = []
        if ranked:
            picks.append(ranked[0])
            positive = [t for t in ranked if not t[0] and t[1] < 0]
            if positive:
                cheap = min(positive, key=lambda t: (t[2], t[1]))
                if cheap not in picks:
                    picks.append(cheap)
            used = {(t[3], t[4]["node"]) for t in picks}
            for t in ranked:
                if (t[3], t[4]["node"]) not in used:
                    picks.append(t)
                    used.add((t[3], t[4]["node"]))
            picks.extend(t for t in ranked if t not in picks)
        room = final_limit - len(branches)
        coverage["socketFinalists"] = min(room, len(picks))
        report["truncated"] |= truncated or len(picks) > room
        finalists = branches + [
            _attached(plan, items[j], cat["candidates"][j], receipts, report)
            for _, _, _, j, plan in picks[:room]
        ]
        rows = [
            {
                "kind": "keep",
                "key": None,
                "node": None,
                "fromNode": None,
                "keys": [],
                "cost": 0,
                "left": budget,
                "allocated": [],
                "refunded": [],
                "pointsUsed": 0,
                "changes": [],
                "scorePercent": 0,
                "goals": [{"gainPercent": 0, "delta": {g.metric: 0}} for g in goals],
            }
        ]
        if finalists:
            batches = parallel(
                lambda i: replay(i, {"verify": True, "routeVerify": True}, finalists, bases[i])
            )
            report["checked"] = len(finalists)
            for plan, results in zip(finalists, zip(*batches, strict=True), strict=True):
                impacts = []
                for i, (g, base, row) in enumerate(zip(goals, bases, results, strict=True), 1):
                    evaluated = _changed(base, row, plan) or compare(
                        g, base, row, rules, allow_tradeoffs
                    )
                    if not isinstance(evaluated, str):
                        if not _valid_ehp(base["stats"], row["stats"], max_ehp_loss_percent):
                            evaluated = "ehp_floor"
                        elif not allow_tradeoffs and row["stats"].get("AreaOfEffectRadius", 0) < base[
                            "stats"
                        ].get("AreaOfEffectRadius", 0):
                            evaluated = "reduced_radius"
                    if isinstance(evaluated, str):
                        report["rejected"].append(
                            {"node": plan["node"], "key": plan["key"], "goal": i, "reason": evaluated}
                        )
                        break
                    impacts.append(evaluated)
                else:
                    score = _mean([v["gainPercent"] for v in impacts], goals)
                    if not math.isfinite(score):
                        raise ValueError("Nonfinite socket score.")
                    keys = [f"node:{plan['node']}"] + ([plan["key"]] if plan["key"] else [])
                    rows.append(
                        dict(
                            plan,
                            goals=impacts,
                            scorePercent=score,
                            keys=keys,
                            left=float(Decimal(str(budget)) - Decimal(str(plan["cost"]))),
                        )
                    )
        rows.sort(key=_order)
        report["rows"] = rows
        update_frontier(report)
        report["rows"] = rows[:limit]
        report["bestByKind"] = {
            kind: next((r for r in rows if r["kind"] == kind), None)
            for kind in ("keep", "branch", "socket")
        }
        if report["truncated"]:
            report["warnings"].append(
                "Shortlist only. Native verification covers the reported finalists."
            )
        if not compatible:
            report["warnings"].append("No compatible affordable jewel for a reachable socket.")

    try:
        search()
    except TimeoutError:
        report.update(decision="incomplete", truncated=True, rows=[], bestByKind={}, frontier=[])
        report["warnings"].append("Timeout. No partial ranking.")
    if run_ids:
        hero = Market(runtime, allow_character=character).snapshot()["hero"]
        if first.source == "live" and first.token != hero["token"]:
            raise ValueError("The live hero changed during socket-path optimization.")
        if first.source == "character":
            match_live_character(runtime, first.sha256, hero)
        if report["cache"]["stale"]:
            report.update(simulatedDecision=report["decision"], decision="replay_only")
    return report


def register_socket_paths(server, runtime, read, *, character, live_export):
    @server.tool(annotations=read)
    async def pob_optimize_socket_paths(
        goals: Annotated[list[Scenario], Field(min_length=1, max_length=3)],
        points: Annotated[int, Field(ge=0, le=6)] = 0,
        max_refund: Annotated[int, Field(ge=0, le=3)] = 0,
        protect: Annotated[list[Index], Field(max_length=180)] | None = None,
        target_nodes: Annotated[list[Index], Field(max_length=32)] | None = None,
        attribute: Literal["Strength", "Dexterity", "Intelligence"] | None = None,
        candidates: Annotated[list[Jewel], Field(max_length=MAX_CANDIDATES)] | None = None,
        run_ids: Annotated[list[Run], Field(max_length=6)] | None = None,
        budget: Price = 0,
        currency: Literal["div", "ex", "c"] = "div",
        rules: Rules | None = None,
        max_ehp_loss_percent: Annotated[float, Field(ge=0, le=100, allow_inf_nan=False)] = 0,
        allow_tradeoffs: bool = False,
        allow_stale: bool = False,
        link_locale: TradeLocale | None = None,
        limit: Annotated[int, Field(ge=1, le=16)] = 5,
        final_limit: Annotated[int, Field(ge=2, le=16)] = 8,
        after_equipping: AfterEquipping | None = None,
    ) -> dict[str, Any]:
        """Compare a new common passive socket plus an unused or priced jewel against ordinary branches.
        Provide confirmed free common points or allow whole refunds. Use protect for indispensable nodes.
        Set attribute to allow connectors with that explicit choice. Review nearMissing and bestByKind.
        Read-only, bounded, one new socket per plan. Cached trade receipts never send a market search.
        """
        return await asyncio.to_thread(
            optimize_socket_paths,
            runtime,
            goals,
            character=character,
            live_export=live_export,
            after_equipping=after_equipping,
            points=points,
            max_refund=max_refund,
            protect=protect,
            target_nodes=target_nodes,
            attribute=attribute,
            candidates=candidates,
            run_ids=run_ids,
            budget=budget,
            currency=currency,
            rules=rules,
            max_ehp_loss_percent=max_ehp_loss_percent,
            allow_tradeoffs=allow_tradeoffs,
            allow_stale=allow_stale,
            link_locale=link_locale,
            limit=limit,
            final_limit=final_limit,
        )
