"""Screen cached listings on one snapshot, then equip each finalist from scratch."""

import asyncio
import math
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import Field

from .character import match_live_character
from .checks import ELEMENTS, EXTRA_STATS, Rules, violations
from .market import METRICS
from .models import Equip, Name, Operation
from .optimization import SOURCE_FIELDS, is_number, pin_snapshot, preserve_caps
from .purchases import GUARDS, Option, Price, Scenario, replay, update_frontier
from .trade_cache import load_runs
from .trade_links import TradeLocale, offer_urls
from .trade_rotation import TradeRotation, rerank
from .trade_shortlist import shortlist

Run = Annotated[str, Field(pattern=r"^[a-f0-9]{24}$")]
Listing = Annotated[str, Field(pattern=r"^[a-f0-9]{40}$")]
Budget = Annotated[float, Field(gt=0, le=1e9, allow_inf_nan=False)]


class Rune(Operation):
    """Desired socket contents on a purchased item. Charge only for an actual replacement."""

    socket: Annotated[int, Field(ge=1, le=12)]
    name: Name
    cost: Price


Sockets = Annotated[
    dict[Name, Annotated[list[Rune], Field(min_length=1, max_length=12)]], Field(max_length=32)
]


def remaining(deadline):
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise TimeoutError
    return seconds


def calculate(runtime, snapshot, count, deadline, **args):
    result = runtime.worker(dict(snapshot, **args), timeout=remaining(deadline))
    if result.get("error"):
        raise ValueError(result["error"])
    rows = result.get("trials" if "analysis" in args else "rows", [])
    if len(rows) != count:
        raise ValueError("Incomplete PoB calculation. No partial ranking.")
    return rows, result


def price(value):
    return Decimal(str(value))


def prepare(runtime, snapshot, items, budget, slot_costs, listing_costs, runes, rejected, deadline):
    if (slot_costs.keys() | runes.keys()) - {x["slot"] for x in items}:
        raise ValueError("Setup slot has no eligible cached listings. Check spelling and budget.")
    if listing_costs.keys() - {x["key"] for x in items}:
        raise ValueError("Unknown or unavailable listing in listing_costs.")
    for socket_list in runes.values():
        if len({r.socket for r in socket_list}) != len(socket_list):
            raise ValueError("Specify each socket once.")
    pending = [x for x in items if x["slot"] in runes]
    for start in range(0, len(pending), 100):
        batch = pending[start : start + 100]
        entries = [
            {
                "slot": x["slot"],
                "raw": x["raw"],
                "runes": [r.model_dump(exclude={"cost"}) for r in runes[x["slot"]]],
            }
            for x in batch
        ]
        rows, _ = calculate(runtime, snapshot, len(batch), deadline, tradeSetup=entries)
        for item, result in zip(batch, rows, strict=True):
            if result.get("error"):
                item["error"] = result["error"]
                continue
            item["selector"] = result["original"]
            item["raw"] = result["raw"]
            item["changed"] = result["changed"]
    eligible = []
    for item in items:
        if item.get("error"):
            rejected[item["error"]] += 1
            continue
        slot = item["slot"]
        added = price(slot_costs.get(slot, 0)) + price(listing_costs.get(item["key"], 0))
        item["runes"] = [
            {**r.model_dump(), "changed": r.socket in item["changed"]} for r in runes.get(slot, [])
        ]
        rune_cost = sum(price(r["cost"]) for r in item["runes"] if r["changed"])
        item.update(extra=added, runeCost=rune_cost, total=price(item["price"]) + added + rune_cost)
        if item["total"] > budget:
            rejected["over_budget_with_setup"] += 1
        elif len(item["raw"]) > 16000 or len(item["raw"].encode()) > 32768:
            rejected["prepared_item_too_large"] += 1
        else:
            eligible.append(item)
    return eligible


def gaps(stats, base, rules):
    """Approximate margins for the shortlist only. Every final check uses actual PoB totals."""
    for key in ("Str", "Dex", "Int"):
        req = "Req" + key
        floor = min(0, base.get(key, 0) - base.get(req, 0))
        yield floor - stats.get(key, 0) + stats.get(req, 0)
    for elem in ELEMENTS:
        limit = rules.resists.get(elem, "cap")
        if limit == "ignore" or (elem == "Chaos" and stats.get("ChaosInoculation")):
            yield 0
        elif limit == "cap":
            # Missing* is clamped at zero. Retain the spare resistance of an overcapped item.
            if elem == "Chaos" and elem not in rules.resists and base.get("MissingChaosResist", 0) > 0:
                yield base.get("ChaosResistTotal", 0) - stats.get("ChaosResistTotal", 0)
            else:
                yield stats.get("Missing" + elem + "Resist", 0) - stats.get(elem + "ResistOverCap", 0)
        else:
            yield limit - stats.get(elem + "ResistTotal", 0)
    for pool in ("Mana", "Spirit"):
        mode = getattr(rules, pool.lower())
        key = pool + "Unreserved"
        floor = min(0, base.get(key, 0)) if mode == "auto" else 0
        yield 0 if mode == "ignore" else floor - stats.get(key, 0)
    for key, floor in rules.minimums.items():
        yield floor - stats.get(key, 0)


def detached_goals(run, goals):
    """Only independent native workers. Live bridge and receipt operations remain serial."""
    if len(goals) == 1:
        return [run(goals[0])]
    with ThreadPoolExecutor(max_workers=2) as pool:
        return list(pool.map(run, goals))


def screen(
    runtime,
    snapshot,
    goals,
    groups,
    rules,
    allow_tradeoffs,
    deadline,
    baselines,
    rejected,
    diagnostics,
    *,
    max_ehp_loss_percent=None,
):
    """Keep constrained singles for compensating packages. Never add their percentages for ranking."""
    metrics = sorted(
        {
            *METRICS,
            *EXTRA_STATS,
            *GUARDS,
            *(elem + "ResistOverCap" for elem in ELEMENTS),
            *(g.metric for g in goals),
            *(rules.minimums if rules else {}),
        }
    )
    result = []
    for start in range(0, len(groups), 200):
        batch = groups[start : start + 200]
        swaps = [[{"slot": x["slot"], "raw": x["raw"]} for x in group] for group in batch]
        rows = []

        def run(goal, batch_swaps=swaps):
            opts = goal.build.model_dump(exclude=SOURCE_FIELDS, exclude_none=True)
            return calculate(
                runtime,
                snapshot,
                len(batch_swaps),
                deadline,
                analysis=dict(opts, modeName="trade_screen", metrics=metrics, swaps=batch_swaps),
            )

        for j, (trials, report) in enumerate(detached_goals(run, goals)):
            goal = goals[j]
            base = report["base"]
            diagnostics["replacedWarnings"].update(report.get("replacedWarnings") or {})
            if not is_number(base.get(goal.metric)) or base[goal.metric] <= 0:
                raise ValueError(f"Goal {j + 1} needs a positive PoB baseline.")
            reference = (report["selection"], {k: base[k] for k in metrics if k in base})
            if j == len(baselines):
                baselines.append(reference)
            elif baselines[j] != reference:
                raise ValueError("Inconsistent baseline or skill selection during screening.")
            rows.append(trials)
        for i, group in enumerate(batch):
            gains, deficits = [], []
            blocked = None
            for j, goal in enumerate(goals):
                trial = rows[j][i]
                base, stats = baselines[j][1], trial.get("stats", {})
                if trial.get("error") or trial.get("unparsed") or not is_number(stats.get(goal.metric)):
                    for line in trial.get("unparsed") or []:
                        if (
                            len(diagnostics["unparsedExamples"]) < 8
                            and line not in diagnostics["unparsedExamples"]
                        ):
                            diagnostics["unparsedExamples"].append(line[:180])
                    rejected[
                        trial.get("error")
                        or ("unparsed_mods" if trial.get("unparsed") else "missing_metric")
                    ] += 1
                    break
                gain = 100 * (stats[goal.metric] / base[goal.metric] - 1)
                if not math.isfinite(gain):
                    raise ValueError("Non-finite market delta.")
                gains.append(gain)
                limits = rules or preserve_caps(base)
                deficits.extend(gaps(stats, base, limits))
                flags = violations(stats, limits, base)
                if flags:
                    blocked = blocked or "constraint:" + flags[0]
                if (
                    max_ehp_loss_percent is not None
                    and base.get("TotalEHP", 0) > 0
                    and (
                        stats.get("TotalEHP", 0) + 1e-8
                        < base["TotalEHP"] * (1 - max_ehp_loss_percent / 100)
                    )
                ):
                    blocked = blocked or "ehp_floor"
                if gain < -goal.max_loss_percent - 1e-8:
                    blocked = blocked or "goal_floor"
                if not allow_tradeoffs and (
                    stats.get("Cooldown", 0) > base.get("Cooldown", 0)
                    or any(stats.get(k, 0) < base.get(k, 0) for k in GUARDS[1:])
                ):
                    blocked = blocked or "utility_loss"
                if len(group) == 1 and j == 0:
                    group[0]["name"] = trial["names"][0]
                    group[0].setdefault("selector", trial["selectors"][0])
            else:
                score = sum(v * g.weight for v, g in zip(gains, goals)) / sum(g.weight for g in goals)
                result.append(
                    {
                        "group": group,
                        "total": sum(x["total"] for x in group),
                        "score": score,
                        "gains": gains,
                        "deficits": deficits,
                        "blocked": blocked,
                    }
                )
    return result


def finalists(rows, count):
    """Reserve places for each package size, lower costs and the largest benefit per unit."""
    ranked = sorted(rows, key=lambda x: (-x["score"], x["total"], len(x["group"])))
    if len(ranked) <= count:
        return ranked
    valid = [x for x in ranked if not x["blocked"] and x["score"] > 0]
    chosen = {}

    def take(entry):
        if entry is not None and len(chosen) < count:
            chosen[id(entry)] = entry

    if valid:
        take(next((x for x in valid if not any(i.get("review") for i in x["group"])), None))
        take(valid[0])
        for size in range(1, 5):
            take(next((x for x in valid if len(x["group"]) == size), None))
        take(min(valid, key=lambda x: x["total"]))
        take(max(valid, key=lambda x: x["score"] / float(x["total"])))
    for row in valid + [r for r in ranked if not r["blocked"]] + ranked:
        take(row)
    return list(chosen.values())


def inherit(runs, rules):
    if rules is not None:
        return rules
    saved = [r["rules"] for r in runs]
    if any(v != saved[0] for v in saved):
        raise ValueError("Runs use different constraints. Supply explicit rules for the final build.")
    return Rules.model_validate(saved[0]) if saved[0] is not None else None


def offer(item, league, locale):
    selector = item["selector"]
    links = offer_urls(league, item, selector, locale) if selector.get("base") else {}
    return {
        "slot": item["slot"],
        "key": item["key"],
        "name": item["name"],
        "run_id": item["run_id"],
        "receivedAt": item["receivedAt"],
        "price": item["price"],
        "setupCost": float(item["extra"]),
        "runeCost": float(item["runeCost"]),
        "runes": item["runes"],
        "cost": float(item["total"]),
        "base": selector.get("base"),
        "matchedStats": len(selector["filters"]),
        **links,
    }


def optimize(
    market,
    run_ids,
    goals,
    budget,
    currency,
    max_picks,
    package_limit,
    final_limit,
    rules,
    allow_tradeoffs,
    slot_costs,
    listing_costs,
    runes,
    link_locale,
    allow_stale,
    rotation=None,
):
    first = goals[0].build
    identity = first.model_dump(include=SOURCE_FIELDS)
    if rotation is not None:
        rotation.check_source(identity)
    if first.source == "saved" or any(
        g.build.model_dump(include=SOURCE_FIELDS) != identity for g in goals
    ):
        raise ValueError("Use one live token or one cached character digest for every goal.")
    runtime = market.runtime
    hero = market.snapshot()["hero"]
    if first.source == "live" and first.token != hero["token"]:
        raise ValueError("Inspect the latest live token before optimizing.")
    items, cache = load_runs(
        market, run_ids, hero, first.sha256, currency, budget, allow_stale=allow_stale
    )
    rules = inherit(cache["runs"], rules)
    if first.source == "character":
        match_live_character(runtime, first.sha256, hero)
    snapshot, info = pin_snapshot(runtime, first, market.allow_character, True)
    deadline = time.monotonic() + 160
    rejected = Counter()
    progress = {"singles": 0, "packages": 0, "finalists": 0}
    report = dict(
        info,
        cache=cache,
        budget=budget,
        currency=currency,
        maxPicks=max_picks,
        league=hero["lastLeague"],
        priceSource="cached",
        submitted=False,
        availabilityVerified=False,
        replacedWarnings={},
        unparsedExamples=[],
        manualReview=[],
        coverage=progress,
        decision="incomplete",
        rows=[],
        goals=[],
        frontier=[],
        rejected=[],
        checked=0,
        truncated=False,
        warnings=[
            *cache["warnings"],
            "Static scores are weighted percent changes across your scenarios.",
            "Links are filtered searches for the original listings, not guaranteed matches.",
        ],
    )
    locales = {
        r["run_id"]: link_locale
        or (TradeLocale.model_validate(r["link_locale"]) if r["link_locale"] else None)
        for r in cache["runs"]
    }
    limit = price(budget)
    try:
        items = prepare(
            runtime,
            snapshot,
            items,
            limit,
            slot_costs or {},
            listing_costs or {},
            runes or {},
            rejected,
            deadline,
        )
        baselines = []

        def evaluate(groups):
            return screen(
                runtime,
                snapshot,
                goals,
                groups,
                rules,
                allow_tradeoffs,
                deadline,
                baselines,
                rejected,
                report,
            )

        singles = evaluate([[x] for x in items])
        progress["singles"] = len(items)
        pool = []
        for single in singles:
            item = single["group"][0]
            item["review"] = item["slot"] in report["replacedWarnings"]
            item.update({k: single[k] for k in ("score", "gains", "deficits")})
            item["id"] = str(len(pool))
            pool.append(item)
        gap = [v for _, base in baselines for v in gaps(base, base, rules or preserve_caps(base))]
        candidates, coverage = shortlist(pool, limit, max_picks, package_limit, baseline_deficits=gap)
        progress["combinationSearch"] = coverage
        groups = [[pool[i] for i in option] for option in candidates]
        screened = singles + evaluate(groups)
        progress.update(
            packages=len(groups),
            usableSingles=len(pool),
            scored=len(screened),
            screeningErrors=dict(rejected),
            blockedByReason=dict(Counter(r["blocked"] for r in screened if r["blocked"])),
        )
        selected = finalists(screened, final_limit)
        progress["finalists"] = len(selected)
        report["truncated"] = not coverage["exhaustive"] or len(selected) != len(screened)
        if report["truncated"]:
            report["warnings"].append(
                "Bounded search. Only shortlisted packages were fully re-equipped."
            )
        if not selected:
            report["decision"] = "no_candidates"
        else:
            choices = []
            for entry in selected:
                options = tuple(
                    Option(
                        key=x["id"],
                        cost=float(x["total"]),
                        changes=[Equip(op="equip", slot=x["slot"], text=x["raw"])],
                    )
                    for x in sorted(entry["group"], key=lambda x: x["slot"])
                )
                if (
                    len({x["key"] for x in entry["group"]}) != len(options)
                    or len({o.destination() for o in options}) != len(options)
                    or entry["total"] > limit
                ):
                    raise ValueError("Unsafe package. Check listing identities, slots and budget.")
                choices.append((options, entry["total"]))
            exact = replay(
                runtime,
                snapshot,
                {},
                goals,
                choices,
                budget,
                currency,
                max_picks,
                rules,
                allow_tradeoffs,
                deadline=deadline,
                trade=True,
            )
            if exact["truncated"]:
                raise TimeoutError
            for (selection, base), goal in zip(baselines, exact["goals"], strict=True):
                if selection != goal["selection"] or not math.isclose(
                    base[goal["metric"]], goal["baseline"][goal["metric"]], rel_tol=1e-8
                ):
                    raise ValueError("Goal baseline changed during final validation.")
            report.update(
                {k: exact[k] for k in ("checked", "goals", "frontier", "rejected", "rows", "decision")}
            )
            for row in report["rows"]:
                row["offers"] = [
                    offer(pool[int(key)], hero["lastLeague"], locales[pool[int(key)]["run_id"]])
                    for key in row["keys"]
                ]
            report["items"] = {
                key: pool[int(key)]["raw"][:2048]
                for key in sorted({k for row in report["rows"] for k in row["keys"]})
            }
            for row in report["rows"]:
                lost = sorted({s for g in row["goals"] for s in g.get("lostGrantedSkills", [])})
                unknown = sorted(
                    {o["slot"] for o in row["offers"] if o["slot"] in report["replacedWarnings"]}
                )
                if lost or unknown:
                    row.update(lostGrantedSkills=lost, unmodeledSlots=unknown)
                    report["manualReview"].append(row)
            if report["manualReview"]:
                report["warnings"].append(
                    "Review lost item skills or unmodeled original modifiers separately. "
                    "These packages do not influence the automatic decision."
                )
                report["rows"] = [r for r in report["rows"] if "unmodeledSlots" not in r]
                update_frontier(report)
            if not report["rows"]:
                report["decision"] = (
                    "manual_review" if report["manualReview"] else "no_verified_package"
                )
            if rotation is not None and report["rows"]:
                rerank(runtime, snapshot, report, pool, rotation, rules, allow_tradeoffs, deadline)
            if cache["stale"]:
                report.update(simulatedDecision=report["decision"], decision="replay_only")
    except TimeoutError:
        report["truncated"] = True
        report["warnings"].append("Time limit reached. No partial ranking.")
    if market.snapshot()["hero"]["token"] != hero["token"]:
        raise ValueError("Live build changed during trade optimization.")
    if first.source == "character":
        match_live_character(runtime, first.sha256, hero)
    return report


def register_trade_optimizer(server, market, read):
    @server.tool(annotations=read)
    async def pob_optimize_trade(
        run_ids: Annotated[list[Run], Field(min_length=1, max_length=6)],
        goals: Annotated[list[Scenario], Field(min_length=1, max_length=3)],
        budget: Budget,
        currency: Literal["div", "ex", "c"],
        max_picks: Annotated[int, Field(ge=1, le=4)] = 3,
        package_limit: Annotated[int, Field(ge=1, le=1000)] = 200,
        final_limit: Annotated[int, Field(ge=1, le=16)] = 10,
        rules: Rules | None = None,
        allow_tradeoffs: bool = False,
        slot_costs: Annotated[dict[Name, Price], Field(max_length=32)] | None = None,
        listing_costs: Annotated[dict[Listing, Price], Field(max_length=100)] | None = None,
        runes: Sockets | None = None,
        link_locale: TradeLocale | None = None,
        allow_stale: bool = False,
        rotation: TradeRotation | None = None,
    ) -> dict[str, Any]:
        """Rank cached PoB trade listings and packages against a live or cached character.
        No new market requests. Use completed run IDs from pob_trade_review in one currency.
        Supply the same source revision across goals and use build.combat for confirmed conditions.
        Setup fees per slot and listing add together. Named runes are required per slot and cost extra
        only when changed. Review coverage, frontier and actual offers. Stale replay is simulation only.
        Supply rotation to re-equip the best verified packages and rank by damage over time.
        Static goals remain screening constraints. Use rotation.rotations[].weight for the final score.
        """
        return await asyncio.to_thread(
            optimize,
            market,
            run_ids,
            goals,
            budget,
            currency,
            max_picks,
            package_limit,
            final_limit,
            rules,
            allow_tradeoffs,
            slot_costs,
            listing_costs,
            runes,
            link_locale,
            allow_stale,
            rotation,
        )
