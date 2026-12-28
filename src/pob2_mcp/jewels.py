"""Joint passive-jewel assignments on a detached, pinned PoB build."""

import asyncio
import math
import re
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import Field, model_validator

from .character import match_live_character
from .checks import EXTRA_STATS, METRICS, Rules, violations
from .equipment import AfterEquipping, stage_equipment
from .market import Market
from .models import Index, Name, Operation
from .optimization import SOURCE_FIELDS, is_number, pin_snapshot, preserve_caps
from .purchases import GUARDS, Price, Scenario, compare, update_frontier
from .trade_cache import load_runs
from .trade_links import TradeLocale, offer_urls
from .trade_optimizer import Run, inherit, remaining

MAX_CANDIDATES = 150
MAX_SOCKETS = 16
MAX_PROBES = 900


class Jewel(Operation):
    """One physical jewel in a single currency. Inventory ids are free."""

    key: Name
    cost: Price = 0
    id: Index | None = None
    text: Annotated[str, Field(min_length=1, max_length=16000)] | None = None

    @model_validator(mode="after")
    def validate_item(self):
        if (self.id is None) == (self.text is None):
            raise ValueError("Provide either an unused PoB inventory id or English jewel text.")
        if self.id and self.cost:
            raise ValueError("A jewel already in inventory costs zero.")
        if self.key.startswith("equipped:") or not self.key.strip():
            raise ValueError("Provide a distinct non-reserved listing key.")
        if self.text and (
            not self.text.startswith("Rarity: ")
            or "\x00" in self.text
            or len(self.text.encode()) > 32768
            or any(l.startswith("Unique ID:") for l in self.text.splitlines())
        ):
            raise ValueError("Provide sanitized PoB jewel text without unique identifiers.")
        return self

    def change(self):
        return self.model_dump(include={"text", "id"}, exclude_none=True)


def candidates_for(
    runtime,
    first,
    character,
    live_export,
    candidates,
    run_ids,
    currency,
    budget,
    rules,
    allow_stale,
    locale,
    report,
):
    items = list(candidates)
    receipts = {}
    if run_ids:
        if budget <= 0:
            raise ValueError("Provide a positive purchase budget for cached trade receipts.")
        if not live_export or first.source == "saved":
            raise ValueError(
                "Trade receipts require live trade access and the matching live or cached character."
            )
        market = Market(runtime, allow_character=character)
        hero = market.snapshot()["hero"]
        if first.source == "live" and first.token != hero["token"]:
            raise ValueError("Inspect the latest live token.")
        if first.source == "character":
            match_live_character(runtime, first.sha256, hero)
        offers, cache = load_runs(
            market, run_ids, hero, first.sha256, currency, budget, allow_stale=allow_stale
        )
        rules = inherit(cache["runs"], rules)
        locales = {
            r["run_id"]: locale
            or (TradeLocale.model_validate(r["link_locale"]) if r["link_locale"] else None)
            for r in cache["runs"]
        }
        report.update(cache=cache, league=hero["lastLeague"])
        report["warnings"].extend(cache["warnings"])
        cache["skippedNonJewelSlots"] = dict(
            Counter(o["slot"] for o in offers if not re.fullmatch(r"Jewel [1-9][0-9]*", o["slot"]))
        )
        cache["duplicateJewelListings"] = 0
        if cache["skippedNonJewelSlots"]:
            report["warnings"].append(
                "Only passive Jewel <node> listings are used from mixed trade receipts."
            )
        # One physical item can appear in receipts from different sockets.
        for offer in sorted(offers, key=lambda x: -x["receivedAt"]):
            if offer["slot"] in cache["skippedNonJewelSlots"]:
                continue
            if offer["key"] in receipts:
                cache["duplicateJewelListings"] += 1
                continue
            receipts[offer["key"]] = (offer, locales[offer["run_id"]])
            items.append(Jewel(key=offer["key"], cost=offer["price"], text=offer["raw"]))
        cache["uniqueJewelListings"] = len(receipts)
    if len(items) > MAX_CANDIDATES:
        raise ValueError(
            f"Narrow the search to {MAX_CANDIDATES} distinct supplied or cached candidates."
        )
    inventory = [v.id for v in items if v.id]
    if len({v.key for v in items}) != len(items) or len(set(inventory)) != len(inventory):
        raise ValueError("One key per physical jewel, with no repeated inventory ids or listing keys.")
    supplied = {v.text.strip().replace("\r\n", "\n") for v in candidates if v.text}
    if len(supplied) != sum(bool(v.text) for v in candidates) or any(
        offer["raw"].strip().replace("\r\n", "\n") in supplied for offer, _ in receipts.values()
    ):
        raise ValueError(
            "Duplicate supplied jewel text. Use distinct inventory ids or verified listing keys for identical copies."
        )
    return items, receipts, rules


class Board:
    """Positive ids are equipped items. Negative ids address the candidate list."""

    def __init__(self, catalog, candidates, locked_nodes, budget, review_unparsed_originals=False):
        self.items = candidates
        self.budget = Decimal(str(budget))
        self.current = {int(k): v for k, v in (catalog["sockets"] or {}).items()}
        self.meta = {int(k): v for k, v in (catalog["current"] or {}).items()}
        if len(catalog["candidates"]) != len(candidates):
            raise ValueError("Incomplete native candidate catalog.")
        self.meta.update({-i: d for i, d in enumerate(catalog["candidates"], 1)})
        if set(locked_nodes) - self.current.keys():
            raise ValueError("Lock only allocated passive jewel sockets.")
        self.locked = {i: "locked" for i in locked_nodes}
        self.opaque = set()
        for node, value in self.current.items():
            if value and self.meta[value].get("error"):
                if self.meta[value]["error"] == "unparsed_mods" and review_unparsed_originals:
                    self.opaque.add(value)
                    continue
                self.locked[node] = self.meta[value]["error"]
        self.nodes = sorted(self.current.keys() - self.locked.keys())
        if len(self.nodes) > MAX_SOCKETS:
            raise ValueError(f"Lock sockets to leave at most {MAX_SOCKETS} editable positions.")
        self.original = tuple(self.current[i] for i in self.nodes)
        self.fixed = tuple(self.current[i] for i in self.locked if self.current[i])
        self.cost = {-i: Decimal(str(v.cost)) for i, v in enumerate(candidates, 1)}
        self.names = {i: f"equipped:{i}" for i in self.meta if i > 0}
        self.names.update({-i: v.key for i, v in enumerate(candidates, 1)})
        self.names[0] = None
        self.options = []
        self.unusable = {}
        for i, item in enumerate(candidates, 1):
            m = self.meta[-i]
            if m.get("error"):
                self.unusable[item.key] = m["error"]
            elif self.cost[-i] > self.budget:
                self.unusable[item.key] = "over_budget"
            elif not set(m["valid"]).intersection(self.nodes):
                self.unusable[item.key] = "no_compatible_socket"
        for node, current in zip(self.nodes, self.original):
            allowed = [
                j
                for j, m in self.meta.items()
                if j != current
                and j not in self.fixed
                and j not in self.opaque
                and self.names[j] not in self.unusable
                and node in m.get("valid", ())
            ]
            if current and 0 in self.original:
                allowed.append(0)
            self.options.append([current, *sorted(allowed, key=lambda j: (self.cost.get(j, 0), j))])

    def total(self, plan):
        return sum((self.cost[j] for j in plan if j < 0), Decimal(0))

    def removed_opaque(self, plan):
        return [
            n
            for n, j in zip(self.nodes, plan)
            if self.current[n] != j and self.current[n] in self.opaque
        ]

    def feasible(self, plan):
        if plan.count(0) > self.original.count(0) or self.total(plan) > self.budget:
            return False
        used = set()
        limits = {}
        for j in (*self.fixed, *plan):
            if j == 0:
                continue
            if j in used:
                return False
            used.add(j)
            m = self.meta[j]
            if "limitKey" in m:
                key = m["limitKey"]
                count, limit = limits.get(key, (0, m["limit"]))
                if count + 1 > min(m["limit"], limit):
                    return False
                limits[key] = (count + 1, min(m["limit"], limit))
        return True

    def enumerate(self, limit):
        # Stop on BOTH output size and visited states, including dead ends.
        plans = []
        steps = 0

        def walk(prefix):
            nonlocal steps
            if len(prefix) == len(self.nodes):
                if prefix != self.original:
                    plans.append(prefix)
                return len(plans) <= limit
            for value in self.options[len(prefix)]:
                steps += 1
                if steps > 24000:
                    return False
                nxt = (*prefix, value)
                if self.feasible(nxt) and not walk(nxt):
                    return False
            return True

        return plans if walk(()) else None

    def probes(self):
        probes = {}
        for i, opts in enumerate(self.options):
            for value in opts[1:]:
                plan = list(self.original)
                if value > 0:
                    old = self.original.index(value)
                    if plan[i] not in self.options[old]:
                        continue
                    plan[old] = plan[i]
                plan[i] = value
                if not value:
                    continue
                probes[i, value] = tuple(plan)
        if len(set(probes.values())) > MAX_PROBES:
            raise ValueError("Too many jewel probes. Narrow the candidate list or lock fixed sockets.")
        return probes

    def shortlist(self, estimates, limit):
        # Prefix heuristic only. Keep an unmodified prefix and affordable
        # alternatives at each depth. Recompute each full lineup in PoB.
        beam = {(): 0}
        width = min(128, max(24, limit))
        for i, opts in enumerate(self.options):
            scored = {}
            for prefix, prior in beam.items():
                for j in opts:
                    plan = (*prefix, j)
                    if self.feasible(plan):
                        scored[plan] = prior + estimates.get((i, j), 0)
            ranked = sorted(scored, key=lambda p: (-scored[p], self.total(p), p))
            if i + 1 == len(self.nodes):
                return [p for p in ranked if p != self.original][:limit]
            keep = {self.original[: i + 1]}
            by_cost = sorted(ranked, key=lambda p: (self.total(p), -scored[p]))
            keep.update(by_cost[: width // 5])
            keep.update(ranked[:width])
            beam = {plan: scored[plan] for plan in keep if plan in scored}
        return []

    def changes(self, plan):
        # Clear all occupied destinations before moving any existing jewel.
        clear, place = [], []
        for node, old, j in zip(self.nodes, self.original, plan, strict=True):
            if old == j:
                continue
            change = {"op": "equip", "slot": f"Jewel {node}"}
            if old:
                clear.append(dict(change, id=0))
            if j:
                place.append(dict(change, **({"id": j} if j > 0 else self.items[-j - 1].change())))
        return clear + place

    def matches(self, plan, sockets):
        actual = {int(k): v for k, v in (sockets or {}).items()}
        if self.current.keys() != actual.keys() or any(
            actual[i] != self.current[i] for i in self.locked
        ):
            return False
        for node, j in zip(self.nodes, plan):
            expected = self.items[-j - 1].id if j < 0 else j
            if expected is None:
                if not actual[node] or actual[node] in self.fixed + self.original:
                    return False
            elif expected != actual[node]:
                return False
        used = [j for j in actual.values() if j]
        return len(set(used)) == len(used)


def _compact(goal):
    return dict(goal.build.model_dump(exclude=SOURCE_FIELDS, exclude_none=True), modeName="purchases")


def _baseline(goal, base, board=None):
    if base.get("error"):
        raise ValueError(f"PoB jewel evaluation failed: {base['error']}")
    if (
        base.get("issues")
        or not is_number(base["stats"].get(goal.metric))
        or base["stats"][goal.metric] <= 0
    ):
        raise ValueError("Select an active skill with a positive baseline for each jewel goal.")
    if board and not board.matches(board.original, base["sockets"]):
        raise ValueError("The allocated jewel sockets changed across scenarios.")


def _mean(values, goals):
    return sum(v * g.weight for v, g in zip(values, goals, strict=True)) / sum(g.weight for g in goals)


def _valid_ehp(before, after, loss):
    start = before.get("TotalEHP")
    return (
        not is_number(start)
        or not start
        or (is_number(after.get("TotalEHP")) and after["TotalEHP"] + 1e-8 >= start * (1 - loss / 100))
    )


def _rank(goals, bases, rows, rules, allow_tradeoffs, ehp):
    gains = []
    reason = None
    for goal, base, row in zip(goals, bases, rows, strict=True):
        before = base["stats"]
        after = row.get("stats") or {}
        if row.get("error") or not is_number(after.get(goal.metric)):
            return None, row.get("error", "missing_metric")
        gain = (after[goal.metric] / before[goal.metric] - 1) * 100
        if not math.isfinite(gain):
            return None, "invalid_metric"
        gains.append(gain)
        if violations(after, rules if rules is not None else preserve_caps(before), before):
            reason = "constraints"
        elif not _valid_ehp(before, after, ehp):
            reason = "ehp_floor"
        elif gain < -goal.max_loss_percent - 1e-8:
            reason = "goal_floor"
        elif not allow_tradeoffs and (
            after.get("Cooldown", 0) > before.get("Cooldown", 0)
            or any(after.get(k, 0) < before.get(k, 0) for k in (*GUARDS[1:], "AreaOfEffectRadius"))
        ):
            reason = "utility_loss"
    return _mean(gains, goals), reason


def optimize(
    runtime,
    goals,
    budget,
    currency,
    candidates,
    run_ids,
    locked_nodes,
    max_plans,
    final_limit,
    rules,
    max_ehp_loss_percent,
    allow_tradeoffs,
    allow_stale,
    link_locale,
    character,
    live_export,
    review_unparsed_originals=False,
    after_equipping=None,
):
    first = goals[0].build
    if any(
        g.build.model_dump(include=SOURCE_FIELDS) != first.model_dump(include=SOURCE_FIELDS)
        for g in goals
    ):
        raise ValueError("Use one build and revision across all jewel goals.")
    report = {
        "budget": budget,
        "currency": currency,
        "submitted": False,
        "availabilityVerified": False,
        "decision": "keep",
        "manualReview": [],
        "maxEhpLossPercent": max_ehp_loss_percent,
        "checked": 0,
        "rows": [],
        "rejected": [],
        "frontier": [],
        "goals": [],
        "coverage": {"probes": 0, "screened": 0, "enumeratedAll": False},
        "exhaustive": False,
        "truncated": False,
        "warnings": [
            "Only allocated passive sockets. Equipped jewels have zero reuse cost. No sale credit or automatic tree changes.",
            "Scores are weighted percent changes across PoB setups. Confirm unmodeled mechanics and market availability.",
        ],
    }
    items, receipts, rules = candidates_for(
        runtime,
        first,
        character,
        live_export,
        candidates,
        run_ids,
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

    def native(g, controls, **extras):
        return runtime.worker(
            dict(snapshot, analysis=_compact(g), jewels=controls, **extras), timeout=remaining(deadline)
        )

    def search():
        catalog = native(goals[0], {"catalog": True, "candidates": inputs})
        _baseline(goals[0], catalog)
        board = Board(catalog, items, locked_nodes, budget, review_unparsed_originals)
        report.update(
            sockets=[
                {
                    "node": n,
                    "current": board.names[j],
                    "name": board.meta[j].get("name") if j else None,
                    "locked": board.locked.get(n),
                    "unparsed": board.meta[j].get("unparsed", []) if j else [],
                }
                for n, j in sorted(board.current.items())
            ],
            excluded=board.unusable,
            candidates=len(items),
            editableNodes=board.nodes,
        )
        if any(m.get("assumedLimit") for m in board.meta.values()):
            report["warnings"].append("A unique jewel had no parsed limit. Assumed one copy per title.")
        if any(s["unparsed"] for s in report["sockets"]):
            report["warnings"].append(
                "PoB cannot model some original jewel lines. Removing those jewels is simulation only."
            )
        if not board.nodes:
            report["decision"] = "no_editable_sockets"
            return
        plans = board.enumerate(max_plans)
        coverage["enumeratedAll"] = plans is not None
        baseline = {}

        def screen(plan_list):
            def run(pair):
                index, g = pair
                out = native(
                    g,
                    {
                        "candidates": inputs,
                        "nodes": board.nodes,
                        "plans": plan_list,
                        "metrics": metrics,
                        "full": any(x in metrics for x in ("FullDPS", "FullDotDPS")),
                    },
                )
                _baseline(g, out, board)
                if len(out.get("trials", [])) != len(plan_list):
                    raise ValueError("Incomplete native jewel screen.")
                reference = out["selection"], out["stats"][g.metric]
                if index in baseline and baseline[index] != reference:
                    raise ValueError("The baseline changed between screens.")
                baseline[index] = reference
                return out

            with ThreadPoolExecutor(max_workers=3) as pool:
                bases = list(pool.map(run, enumerate(goals)))
            return [
                _rank(goals, bases, rows, rules, allow_tradeoffs, max_ehp_loss_percent)
                for rows in zip(*(b["trials"] for b in bases), strict=True)
            ]

        if plans is None:
            probes = board.probes()
            unique = list(dict.fromkeys(probes.values()))
            coverage["probes"] = len(unique)
            estimates = dict(zip(unique, screen(unique), strict=True)) if unique else {}
            plans = board.shortlist({key: estimates[p][0] or 0 for key, p in probes.items()}, max_plans)
            report["warnings"].append(
                "Bounded placement search. Single probes select complete assignments and can miss synergies."
            )
        if not plans:
            report.update(exhaustive=coverage["enumeratedAll"], truncated=not coverage["enumeratedAll"])
            report["decision"] = "no_alternative_assignment"
            return
        scores = screen(plans)
        coverage["screened"] = len(plans)
        coverage["screenFlags"] = dict(Counter(reason for _, reason in scores if reason))
        ranked = sorted(
            zip(plans, scores),
            key=lambda x: (
                bool(x[1][1]),
                -(x[1][0] if x[1][0] is not None else -math.inf),
                board.total(x[0]),
                sum(a != b for a, b in zip(x[0], board.original)),
            ),
        )
        # Keep varied price points ahead of otherwise equivalent permutations.
        chosen = {}
        for plan, _ in ranked:
            chosen.setdefault(frozenset(plan), plan)
        finalists = list(chosen.values())[:final_limit]
        finalists.extend([p for p, _ in ranked if p not in finalists][: final_limit - len(finalists)])
        if board.opaque and final_limit > 1:
            for manual in (True, False):
                if not any(bool(board.removed_opaque(p)) == manual for p in finalists):
                    extra = next(
                        (p for p, _ in ranked if bool(board.removed_opaque(p)) == manual), None
                    )
                    if extra:
                        finalists[-1] = extra
        report.update(exhaustive=coverage["enumeratedAll"] and len(finalists) == len(plans))
        report["truncated"] = not report["exhaustive"]
        changes = [board.changes(p) for p in finalists]

        def verify(pair):
            index, goal = pair
            out = native(goal, {"verify": True}, bundles=changes)
            rows = out.get("rows", [])
            if len(rows) != len(changes) + 1:
                raise ValueError("Incomplete native jewel verification.")
            base = rows[0]
            _baseline(goal, base, board)
            if (base["selection"], base["stats"][goal.metric]) != baseline[index]:
                raise ValueError("The native jewel baseline changed during final replay.")
            return rows

        with ThreadPoolExecutor(max_workers=3) as pool:
            batches = list(pool.map(verify, enumerate(goals)))
        for goal, batch in zip(goals, batches):
            report["goals"].append(
                {
                    "selection": batch[0]["selection"],
                    "metric": goal.metric,
                    "base": batch[0]["stats"][goal.metric],
                    "weight": goal.weight,
                    "buildWarnings": batch[0].get("buildWarnings", []),
                }
            )
        report["checked"] = len(finalists)
        for i, plan in enumerate(finalists, 1):
            keys = [board.names[j] for j in plan]
            impacts = []
            for g, (goal, batch) in enumerate(zip(goals, batches), 1):
                base, row = batch[0], batch[i]
                why = compare(goal, base, row, rules, allow_tradeoffs)
                if not isinstance(why, str):
                    if not board.matches(plan, row["sockets"]):
                        why = "slot_mismatch"
                    elif base["nodes"] != row["nodes"]:
                        why = "tree_changed"
                    elif base["grants"] != row["grants"]:
                        why = "granted_skills_changed"
                    elif not _valid_ehp(base["stats"], row["stats"], max_ehp_loss_percent):
                        why = "ehp_floor"
                    elif not allow_tradeoffs and row["stats"].get("AreaOfEffectRadius", 0) < base[
                        "stats"
                    ].get("AreaOfEffectRadius", 0):
                        why = "reduced_radius"
                if isinstance(why, str):
                    report["rejected"].append({"keys": keys, "goal": g, "reason": why})
                    break
                impacts.append(why)
            else:
                cost = board.total(plan)
                assignment = []
                for node, j in zip(board.nodes, plan):
                    data = {
                        "node": node,
                        "key": board.names[j],
                        "name": board.meta[j].get("name") if j else None,
                        "cost": float(board.cost.get(j, 0)),
                        "previous": board.names[board.current[node]],
                    }
                    if data["key"] in receipts:
                        offer, lang = receipts[data["key"]]
                        selector = board.meta[j]["selector"]
                        data.update(
                            run_id=offer["run_id"],
                            receivedAt=offer["receivedAt"],
                            matchedStats=len(selector["filters"]),
                            **offer_urls(report["league"], offer, selector, lang),
                        )
                    assignment.append(data)
                score = _mean([v["gainPercent"] for v in impacts], goals)
                opaque = board.removed_opaque(plan)
                report["manualReview" if opaque else "rows"].append(
                    {
                        "unmodeledNodes": opaque,
                        "keys": keys,
                        "cost": float(cost),
                        "left": float(board.budget - cost),
                        "scorePercent": score,
                        "goals": impacts,
                        "assignment": assignment,
                        "changes": changes[i - 1],
                    }
                )
        report["rows"].sort(key=lambda row: (-row["scorePercent"], row["cost"]))
        report["manualReview"].sort(key=lambda row: (-row["scorePercent"], row["cost"]))
        update_frontier(report)
        if not report["rows"]:
            report["decision"] = "manual_review" if report["manualReview"] else "no_verified_assignment"
        if report["truncated"]:
            report["warnings"].append(
                "Only finalists were rebuilt from fresh XML. Check coverage before treating this as optimal."
            )

    try:
        search()
    except TimeoutError:
        report.update(
            decision="incomplete",
            truncated=True,
            exhaustive=False,
            rows=[],
            manualReview=[],
            frontier=[],
        )
        report["warnings"].append("Timeout. No partial ranking.")
    if run_ids:
        hero = Market(runtime, allow_character=character).snapshot()["hero"]
        if first.source == "live" and first.token != hero["token"]:
            raise ValueError("The live hero changed during optimization.")
        if first.source == "character":
            match_live_character(runtime, first.sha256, hero)
        if report["cache"]["stale"]:
            report.update(simulatedDecision=report["decision"], decision="replay_only")
    return report


def register_jewels(server, runtime, read, *, character, live_export):
    @server.tool(annotations=read)
    async def pob_optimize_jewels(
        goals: Annotated[list[Scenario], Field(min_length=1, max_length=3)],
        budget: Price = 0,
        currency: Literal["div", "ex", "c"] = "div",
        candidates: Annotated[list[Jewel], Field(max_length=MAX_CANDIDATES)] | None = None,
        run_ids: Annotated[list[Run], Field(max_length=6)] | None = None,
        locked_nodes: Annotated[list[Index], Field(max_length=32)] | None = None,
        max_plans: Annotated[int, Field(ge=1, le=1000)] = 240,
        final_limit: Annotated[int, Field(ge=1, le=16)] = 6,
        max_ehp_loss_percent: Annotated[float, Field(ge=0, le=100, allow_inf_nan=False)] = 0,
        rules: Rules | None = None,
        allow_tradeoffs: bool = False,
        allow_stale: bool = False,
        link_locale: TradeLocale | None = None,
        review_unparsed_originals: bool = False,
        after_equipping: AfterEquipping | None = None,
    ) -> dict[str, Any]:
        """Jointly reassign equipped passive jewels, unused inventory and/or priced candidates.
        Use one pinned build, up to three goals and one currency. No candidates means free moves.
        Optional run_ids use completed trade receipts only. No market requests. Protect irreplaceable
        mechanics via locked_nodes. Opt in to review_unparsed_originals only for hypothetical
        removals in manualReview. Check coverage, native replay, assignment and warnings.
        """
        return await asyncio.to_thread(
            optimize,
            runtime,
            goals,
            budget,
            currency,
            candidates or [],
            run_ids or [],
            locked_nodes or [],
            max_plans,
            final_limit,
            rules,
            max_ehp_loss_percent,
            allow_tradeoffs,
            allow_stale,
            link_locale,
            character,
            live_export,
            review_unparsed_originals,
            after_equipping=after_equipping,
        )
