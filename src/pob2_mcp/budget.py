"""Cross-category progression tiers. Only joint PoB replays can determine a winner."""

import asyncio
import math
import re
import time
from collections import Counter
from decimal import Decimal
from itertools import combinations
from typing import Annotated, Any, Literal

from mcp.server.fastmcp.exceptions import ToolError
from pydantic import Field, model_validator

from .budget_picks import Pick, compatible, target
from .character import match_live_character
from .checks import Rules
from .equipment import AfterEquipping, stage_equipment
from .gear_coverage import budget_coverage, compare_to_free
from .gear_packages import RINGS, exclude_unchanged, refine, ring_pool
from .gear_positions import worn
from .market import Market
from .models import Equip, Index, Name, Operation, Skill, Tree
from .optimization import SOURCE_FIELDS, is_number, pin_snapshot, preserve_caps
from .purchases import CONTEXT, Price, Scenario, compare, update_frontier
from .reoptimize import SecondPass
from .trade_cache import load_runs
from .trade_links import TradeLocale
from .trade_optimizer import (
    Listing,
    Run,
    Sockets,
    detached_goals,
    gaps,
    inherit,
    offer,
    prepare,
    price,
    remaining,
    screen,
)
from .trade_shortlist import shortlist

Action = Annotated[Equip | Skill | Tree, Field(discriminator="op")]


class BudgetOption(Operation):
    """One indivisible upgrade. A socket path may include its jewel."""

    key: Name
    cost: Price
    changes: Annotated[list[Action], Field(min_length=1, max_length=24)]
    listing_key: Listing | None = None

    @model_validator(mode="after")
    def check(self):
        if not self.key.strip() or self.key.startswith(("market:", "owned:")):
            raise ValueError("Provide a distinct non-market option key.")
        if len({target(c) for c in self.changes}) != len(self.changes):
            raise ValueError("Repeated destination within one option.")
        items = [c for c in self.changes if isinstance(c, Equip)]
        if len(items) > 1 or (self.listing_key and (not items or not items[0].text)):
            raise ValueError("Use one item per option. A cached offer requires its original item text.")
        added = set()
        for c in self.changes:
            if isinstance(c, Tree):
                if c.action == "allocate":
                    added.add(c.node)
                elif c.action == "attribute" and c.node not in added:
                    raise ValueError("Choose attributes only on explicitly added common nodes.")
            if isinstance(c, Equip):
                if (
                    not c.slot.strip()
                    or c.id == 0
                    or (
                        c.text
                        and (
                            not c.text.startswith("Rarity: ")
                            or len(c.text.encode()) > 32768
                            or re.search(r"\x00|[\r\n]Unique ID:", c.text)
                        )
                    )
                ):
                    raise ValueError("Provide an inventory item or validated English item text.")
            elif isinstance(c, Skill):
                if (
                    not c.gem
                    or c.remove
                    or c.enabled is not None
                    or c.group_enabled is not None
                    or c.main
                ):
                    raise ValueError("Only existing, enabled gem positions can change.")
                if c.gem == 1 and c.name is not None:
                    raise ValueError("Use level or quality for the main active gem.")
                # Meta skills may socket other active skills. The worker checks the actual
                # native effect type before applying the proposal on a detached copy.
                if c.name is None and ((c.level or 0) > 21 or (c.quality or 0) > 23):
                    raise ValueError("Use base gem levels up to 21 and base quality up to 23.")
        return self


def manual_picks(options, items):
    """Reconcile a socket-path winner against its source listing and exact price."""
    if len({o.key for o in options}) != len(options):
        raise ValueError("Each supplied option requires a unique key.")
    picks = []
    for o in options:
        c = next((x for x in o.changes if isinstance(x, Equip)), None)
        matches = [
            i
            for i in items
            if c
            and c.text
            and c.text.strip().replace("\r\n", "\n") == i["raw"].strip().replace("\r\n", "\n")
        ]
        if o.listing_key:
            matches = [i for i in matches if i["key"] == o.listing_key]
            if not matches:
                raise ValueError("Unknown or changed cached item in supplied option.")
        cached = None
        if matches:
            matches = [
                i
                for i in matches
                if i["slot"] == c.slot
                or (i["slot"].startswith("Jewel ") and c.slot.startswith("Jewel "))
            ]
            if len({i["key"] for i in matches}) != 1:
                raise ValueError("Ambiguous item. Supply its listing_key and use the supported slot.")
            cached = next((i for i in matches if i["slot"] == c.slot), matches[0])
            if "selector" not in cached or "name" not in cached:
                raise ValueError(
                    "The source offer was not validated by PoB. Check the listing slot and modifiers."
                )
            if price(o.cost) < cached["total"]:
                raise ValueError("Supplied cost omits part of the listing price or preparation.")
        picks.append(Pick(o.key, price(o.cost), o.changes, cached))
    return picks


def market_trials(
    runtime,
    snapshot,
    goals,
    items,
    limit,
    max_picks,
    package_limit,
    rules,
    tradeoffs,
    diagnostics,
    rejected,
    deadline,
    texts=None,
    locked=False,
    max_ehp_loss_percent=None,
):
    bases = []

    def evaluate(groups):
        return screen(
            runtime,
            snapshot,
            goals,
            groups,
            rules,
            tradeoffs,
            deadline,
            bases,
            rejected,
            diagnostics,
            max_ehp_loss_percent=max_ehp_loss_percent,
        )

    expanded = ring_pool(items, texts or {}, locked)
    singles = evaluate([[i] for i in expanded])
    pool = []
    for row in singles:
        item = row["group"][0]
        item.update({k: row[k] for k in ("score", "gains", "deficits")})
        pool.append(item)
    gap = [v for _, base in bases for v in gaps(base, base, rules or preserve_caps(base))]
    combos, coverage = shortlist(pool, limit, max_picks, package_limit, baseline_deficits=gap)
    rows = singles + evaluate([[pool[i] for i in indices] for indices in combos])
    # A ring that is invalid with one retained original may win with the other one.
    # Evaluate this before the shortlist cutoff. Retained originals are never receipts.
    swaps = []
    rings = sorted(RINGS.intersection(texts or {}))
    if not locked and len(rings) == 2:
        for item in pool:
            dest = item["slot"]
            if dest in rings:
                other = next(s for s in rings if s != dest)
                swaps.append([item, {"slot": other, "raw": texts[dest], "total": Decimal(0)}])
    for swapped in evaluate(swaps):
        swapped["group"] = swapped["group"][:1]
        rows.append(swapped)
    # Scores only order the shortlist. Finalists are rebuilt with all changes together.
    rows.sort(key=lambda r: market_priority(r, diagnostics["replacedWarnings"]))
    diagnostics["coverage"].update(
        marketSingles=len(items),
        marketDestinations=len(expanded),
        marketRetainedRingTrials=len(swaps),
        distinctListings=len({x["key"] for x in items}),
        marketPositionsBySlot=dict(Counter(i["slot"] for i in expanded)),
        marketUsable=len(pool),
        marketPackages=len(combos),
        marketSearch=coverage,
        marketErrors=dict(rejected),
        marketBlocked=dict(Counter(row["blocked"] for row in rows if row["blocked"])),
        marketSlots=dict(Counter(i["slot"] for i in items)),
    )
    trials = []
    for r in rows:
        picks = tuple(
            Pick(
                "market:" + i["key"] + ":" + i["slot"],
                i["total"],
                [Equip(op="equip", slot=i["slot"], text=i["raw"])],
                i,
            )
            for i in r["group"]
        )
        trials.append((picks, r["total"]))
    return trials, bases


def market_priority(row, unknown_slots):
    # A missing resistance is a hard failure. An unmodeled rune is a review
    # requirement. Preserve enough viable gear candidates to show that distinction.
    return (
        bool(row["blocked"]),
        any(item["slot"] in unknown_slots for item in row["group"]),
        -row["score"],
        row["total"],
        len(row["group"]),
    )


def schedule(manual, market, levels, budget, max_picks, count):
    """Stratify full replays across costs, equipment and mixed packages."""
    maximum = max(levels)
    supplied = []
    for size in range(1, max_picks + 1):
        for combo in combinations(manual, size):
            cost = sum(p.cost for p in combo)
            if cost <= maximum and compatible(combo):
                supplied.append((combo, cost))
    # Keep one representative per tier and slot family before filling by rank.
    chosen = {}

    def take(entry):
        if not entry or len(chosen) >= count:
            return
        combo, total = entry
        key = tuple(sorted(p.key for p in combo))
        if len(combo) <= max_picks and total <= maximum and compatible(combo):
            chosen.setdefault(key, entry)

    def first(cap, kind=None, size=None):
        return next(
            (
                r
                for r in market
                if r[1] <= cap
                and (not size or len(r[0]) == size)
                and (not kind or any(kind in p.kinds for p in r[0]))
            ),
            None,
        )

    def join(one, cap, equipment_only=False):
        for two, cost in market:
            if (
                len(one[0]) + len(two) <= max_picks
                and cost + one[1] <= cap
                and (not equipment_only or (len(two) == 1 and "equipment" in two[0].kinds))
                and compatible(one[0] + two)
            ):
                return one[0] + two, cost + one[1]
        return None

    free = [e for e in supplied if e[1] == 0]
    if free:
        take(free[-1])
    for cap in dict.fromkeys((budget, maximum)):
        take(first(cap, "equipment", 1))
        take(first(cap))
        take(first(cap, size=1))
        take(first(cap, size=2))
        if supplied and max_picks >= 2:
            take(join(supplied[0], cap))
            take(join(supplied[0], cap, equipment_only=True))
    for cap in levels:
        take(first(cap))
    for pick in manual:
        take(((pick,), pick.cost))
    # Distinct hand/ring placements of the same sale must not crowd out mixed
    # packages such as an active gem, a ring and a prepared helmet.
    if max_picks >= 3 and supplied:
        for one in supplied:
            if len(one[0]) != 1:
                continue
            pairs = [
                (one[0] + pair, one[1] + cost)
                for pair, cost in market
                if len(pair) == 2 and cost + one[1] <= maximum and compatible(one[0] + pair)
            ]
            if pairs:
                # Preserve one representative per slot combination before taking
                # more orders of the same rings or the same high-scoring weapon.
                families = {}
                for proposal in pairs:
                    group = tuple(
                        sorted(
                            "ring" if p.listing["slot"] in RINGS else p.listing["slot"]
                            for p in proposal[0]
                            if p.listing
                        )
                    )
                    families.setdefault(group, proposal)
                for proposal in sorted(families.values(), key=lambda p: p[1]):
                    take(proposal)
            if len(chosen) >= count:
                break
    for cap in dict.fromkeys((budget, maximum)):
        for one in supplied:
            if len(chosen) >= count:
                break
            if one[1] <= cap and len(one[0]) < max_picks:
                take(join(one, cap))
    seen_slots = set()
    for entry in market:
        if len(entry[0]) == 1:
            slot = entry[0][0].listing["slot"]
            if slot not in seen_slots:
                seen_slots.add(slot)
                take(entry)
    for e in supplied:
        take(e)
    # Bound scan work independently of the number of receipts. Count to one
    # past the replay limit to report a genuinely incomplete search.
    truncated = False

    def extra(combo, total):
        if total > maximum or len(combo) > max_picks or not compatible(combo):
            return False
        if len(chosen) == count:
            return tuple(sorted(p.key for p in combo)) not in chosen
        take((combo, total))
        return False

    for entry in [*supplied, *market]:
        if extra(*entry):
            truncated = True
            break
    if not truncated:
        for one, cost in supplied:
            if len(one) < max_picks and any(extra(one + two, cost + price2) for two, price2 in market):
                truncated = True
                break
    return list(chosen.values()), truncated


def replay(
    runtime,
    snapshot,
    report,
    goals,
    choices,
    bases,
    rules,
    tradeoffs,
    ehp,
    points,
    max_refund,
    protect,
    locale,
    deadline,
):
    bundles = []
    for combo, _ in choices:
        if not compatible(combo):
            raise ValueError("Repeated destination or listing.")
        # Gems must be changed before equipment can renumber a skill group.
        all_changes = [c for p in combo for c in p.changes]
        changes = sorted(all_changes, key=lambda c: {"skill": 0, "tree": 1, "equip": 2}[c.op])
        bundles.append([c.model_dump(exclude_none=True) for c in changes])
    checks = []

    def run(g):
        setup = g.build.model_dump(exclude=SOURCE_FIELDS, exclude_none=True)
        return setup, runtime.worker(
            dict(
                snapshot,
                analysis=dict(setup, modeName="purchases"),
                budget=True,
                tradeFinal=True,
                bundles=bundles,
            ),
            timeout=remaining(deadline),
        )

    for j, (setup, record) in enumerate(detached_goals(run, goals)):
        g = goals[j]
        rows = record.get("rows", [])
        if len(rows) != len(choices) + 1 or rows[0].get("error") or rows[0].get("issues"):
            raise ValueError(
                "Original setup could not be verified or PoB returned an incomplete batch."
            )
        base = rows[0]
        if not is_number(base["stats"].get(g.metric)) or base["stats"][g.metric] <= 0:
            raise ValueError("Every objective needs a positive baseline.")
        if bases and (
            base["selection"] != bases[j][0]
            or not math.isclose(base["stats"][g.metric], bases[j][1][g.metric], rel_tol=1e-8)
        ):
            raise ValueError("Screening and replay baselines differ.")
        report["goals"].append(
            {
                "selection": base["selection"],
                "selectionRequest": setup,
                "baseline": {k: base["stats"][k] for k in (g.metric, *CONTEXT) if k in base["stats"]},
                "metric": g.metric,
                "weight": g.weight,
                "maxLossPercent": g.max_loss_percent,
                "buildWarnings": base.get("buildWarnings", []),
            }
        )
        checks.append((base, rows[1:]))
    covered = {b["selection"]["group"] for b, _ in checks}
    if any(c["op"] == "skill" and c["group"] not in covered for group in bundles for c in group):
        raise ValueError("Provide a goal for every modified gem group.")
    report["checked"] = len(choices)
    for i, (combo, total) in enumerate(choices):
        keys = [o.key for o in combo]
        changes = bundles[i]
        gains = []
        unknown, lost = set(), set()
        route = None
        for j, (g, (base, trials)) in enumerate(zip(goals, checks, strict=True)):
            trial = trials[i]
            outcome = compare(g, base, trial, rules, tradeoffs)
            if isinstance(outcome, str):
                reason = outcome
                break
            before, after = base["stats"].get("TotalEHP"), trial["stats"].get("TotalEHP")
            if (
                is_number(before)
                and before > 0
                and (not is_number(after) or after + 1e-8 < before * (1 - ehp / 100))
            ):
                reason = "ehp_floor"
                break
            added, removed = trial["allocated"], trial["refunded"]
            if route and route != (added, removed):
                reason = "tree_changed_between_goals"
                break
            route = added, removed
            if (
                len(removed) > max_refund
                or len(added) - len(removed) > points
                or protect.intersection(removed)
            ):
                reason = "point_budget_or_protected"
                break
            if (added or removed) and not any(c["op"] == "tree" for c in changes):
                reason = "unexpected_tree_change"
                break
            unknown.update(trial["unknown"])
            unknown.update(c["slot"] for c in changes if c.get("slot") in report["replacedWarnings"])
            lost.update((Counter(base["grantedSkills"]) - Counter(trial["grantedSkills"])).elements())
            gains.append(outcome)
        else:
            score = sum(v["gainPercent"] * g.weight for v, g in zip(gains, goals, strict=True)) / sum(
                g.weight for g in goals
            )
            listings = [p.listing for p in combo if p.listing]
            offers = [offer(o, report["league"], locale.get(o["run_id"])) for o in listings]
            for record, item in zip(offers, listings, strict=True):
                record["receiptSlot"] = item.get("receiptSlot", item["slot"])
            kinds = sorted(set.union(*(o.kinds for o in combo)))
            row = {
                "keys": keys,
                "_replay": changes,
                "costs": {p.key: float(p.cost) for p in combo},
                "cost": float(total),
                "left": float(price(report["budget"]) - total),
                "categories": kinds,
                "equippedSlots": [c["slot"] for c in changes if c["op"] == "equip"],
                "destinations": {
                    p.key: [c.slot for c in p.changes if isinstance(c, Equip)] for p in combo
                },
                "scorePercent": score,
                "goals": gains,
                "allocated": added,
                "refunded": removed,
                "pointsUsed": len(added) - len(removed),
                "offers": offers,
            }
            if listings:
                row["recheck"] = {
                    "offers": [
                        {
                            "key": x["key"],
                            "slot": x.get("receiptSlot", x["slot"]),
                            "run_id": x["run_id"],
                        }
                        for x in listings
                    ],
                    "extra_cost": float(total - sum(price(x["price"]) for x in listings)),
                }
            if unknown or lost:
                report["manualReview"].append(
                    dict(row, unmodeledSlots=sorted(unknown), lostGrantedSkills=sorted(lost))
                )
            else:
                report["rows"].append(row)
            continue
        report["rejected"].append({"keys": keys, "goal": j + 1, "reason": reason})


def _include_staged(out, staged):
    """Provide one copyable replay from the original, including purchases already made."""
    if not staged:
        return
    for record in (out.get("freeReplay"), out.get("current", {}).get("replay")):
        if not record:
            continue
        changes = record["changes"]
        replaced = {c["slot"] for c in changes if c["op"] == "equip"}
        full = [c for c in changes if c["op"] != "equip"]
        full.extend(c for c in staged if c["slot"] not in replaced)
        full.extend(c for c in changes if c["op"] == "equip")
        record["fromOriginal"] = full
        record["after_equipping"] = [
            c for c in full if c["op"] == "equip" and not c["slot"].startswith("Jewel ")
        ]


def summarize(out, levels, budget, threshold):
    rows = out["rows"]
    rows.sort(key=lambda r: (-r["scorePercent"], r["cost"], len(r["keys"])))
    compare_to_free(out)
    update_frontier(out)

    def ref(row):
        return (
            {
                k: row[k]
                for k in (
                    "keys",
                    "categories",
                    "cost",
                    "scorePercent",
                    "gainVsFreePercent",
                    "destinations",
                )
                if k in row
            }
            if row
            else None
        )

    def tier(limit):
        valid = [r for r in rows if r["scorePercent"] > 1e-8 and price(r["cost"]) <= limit]

        def find(pred):
            return ref(next((x for x in valid if pred(x)), None))

        best = ref(valid[0]) if valid else None

        def count(row):
            return sum(not key.startswith("owned:") for key in row["keys"]) or 1

        return {
            "budget": float(limit),
            "best": best,
            "left": float(limit - price(best["cost"]) if best else limit),
            "bestEquipment": find(lambda r: count(r) == 1 and r["categories"] == ["equipment"]),
            "bestSingle": find(lambda r: count(r) == 1),
            "bestBundle": find(lambda r: count(r) > 1),
            "bestMixed": find(lambda r: len(r["categories"]) > 1),
        }

    out["tiers"] = [tier(t) for t in levels]
    current = out["current"] = tier(budget)
    free = out["bestFree"] = out["tiers"][0]["best"]
    best = current["best"]
    score = best["scorePercent"] if best else 0
    future = next(
        (
            x
            for x in out["frontier"]
            if price(x["cost"]) > budget and x["scorePercent"] - score >= threshold - 1e-8
        ),
        None,
    )
    out["nextStep"] = None
    if future:
        out["nextStep"] = dict(
            future,
            extraScorePoints=future["scorePercent"] - score,
            saveFromNow=float(price(future["cost"]) - budget),
            saveAfterCurrent=None,
        )
        # Credit only identical options. Different preparations of the same
        # listing may require repricing. Never presume any resale income.
        used = next((x["costs"] for x in rows if best and x["keys"] == best["keys"]), {})
        sunk = sum(price(v) for k, v in used.items() if k not in future["keys"])
        out["nextStep"]["saveAfterCurrent"] = float(price(future["cost"]) - budget + sunk)
        out["nextStep"]["unreusedCurrentKeys"] = [k for k in used if k not in future["keys"]]
    if not rows and out["manualReview"]:
        decision = "manual_review"
    elif not best:
        decision = "save" if future else "keep"
    elif best["cost"] == 0:
        decision = "free"
    elif score - (free["scorePercent"] if free else 0) < threshold - 1e-8:
        decision = "save" if future else "free" if free else "keep"
    else:
        decision = "review_upgrade"
    if out.get("cache", {}).get("stale"):
        out.update(decision="replay_only", simulatedDecision=decision)
    else:
        out["decision"] = decision
    # Keep a single replay, not a copy of every listing in every combination.
    # The affordable winner may still be below the spending threshold.
    replay_changes = None
    for row in rows:
        changes = row.pop("_replay", None)
        if best and row["keys"] == best["keys"] and replay_changes is None:
            replay_changes = changes
    for row in out["manualReview"]:
        row.pop("_replay", None)
    free_score = free["scorePercent"] if free else 0
    out["decisionBasis"] = {
        "bestScorePercent": score,
        "freeScorePercent": free_score,
        "extraScorePoints": score - free_score,
        "requiredScorePoints": threshold,
        "pendingCost": best["cost"] if out["decision"] == "review_upgrade" else 0,
        "note": (
            "current.best is a candidate. Only review_upgrade warrants a paid review. "
            "Compare the score difference against free, confirm availability and replay all goals."
        ),
    }
    if replay_changes:
        out["current"]["replay"] = {
            "keys": best["keys"],
            "changes": replay_changes,
            "after_equipping": [
                c for c in replay_changes if c["op"] == "equip" and not c["slot"].startswith("Jewel ")
            ],
        }


def optimize_budget(
    runtime,
    goals,
    budget,
    currency,
    *,
    tiers=None,
    options=None,
    run_ids=None,
    points=0,
    max_refund=0,
    protect=None,
    max_picks=3,
    package_limit=200,
    final_limit=12,
    rules=None,
    allow_tradeoffs=False,
    max_ehp_loss_percent=0,
    step_percent=5,
    slot_costs=None,
    listing_costs=None,
    runes=None,
    link_locale=None,
    allow_stale=False,
    character=False,
    live_export=False,
    after_equipping=None,
    auto_positions=True,
):
    first = goals[0].build
    if any(
        g.build.model_dump(include=SOURCE_FIELDS) != first.model_dump(include=SOURCE_FIELDS)
        for g in goals
    ):
        raise ValueError("All scenarios must use a single build revision.")
    levels = sorted({price(0), price(budget), *(price(t) for t in tiers or [])})
    limit = levels[-1]
    if not options and not run_ids:
        raise ValueError("Supply priced options or completed trade runs.")
    if not run_ids and (slot_costs or listing_costs or runes):
        raise ValueError("Listing preparation requires cached runs. Price supplied options in full.")
    locales = {}
    cache = None
    items = []
    if run_ids:
        if not limit:
            raise ValueError("Include a positive budget or savings tier for market candidates.")
        if (
            not live_export
            or first.source == "saved"
            or (first.source == "character" and not character)
        ):
            raise ValueError(
                "Use a live or enabled character source with --live --trade for cached runs."
            )
        market = Market(runtime, allow_character=character)
        hero = market.snapshot()["hero"]
        if first.source == "live" and first.token != hero["token"]:
            raise ValueError("Refresh the live token.")
        if first.source == "character":
            match_live_character(runtime, first.sha256, hero)
        items, cache = load_runs(
            market, run_ids, hero, first.sha256, currency, float(limit), allow_stale=allow_stale
        )
        rules = inherit(cache["runs"], rules)
        locales = {
            s["run_id"]: link_locale
            or (TradeLocale.model_validate(s["link_locale"]) if s["link_locale"] else None)
            for s in cache["runs"]
        }
    snapshot, out = pin_snapshot(runtime, first, character, live_export)
    out.update(stage_equipment(snapshot, [g.build for g in goals], after_equipping))
    texts = worn(snapshot["xml"], after_equipping)
    gear_requested = any(not x["slot"].startswith("Jewel ") for x in items) or any(
        isinstance(c, Equip) and not c.slot.startswith("Jewel ")
        for opt in options or []
        for c in opt.changes
    )
    position_texts = texts if auto_positions and gear_requested else {}
    locked = bool(RINGS.intersection(set(slot_costs or {}) | set(runes or {})))
    out.update(
        budget=budget,
        currency=currency,
        maxPicks=max_picks,
        stepPercent=step_percent,
        points=points,
        maxRefund=max_refund,
        maxEhpLossPercent=max_ehp_loss_percent,
        checked=0,
        goals=[],
        coverage={},
        decision="incomplete",
        replacedWarnings={},
        unparsedExamples=[],
        rows=[],
        rejected=[],
        frontier=[],
        manualReview=[],
        submitted=False,
        availabilityVerified=False,
        truncated=False,
        warnings=[
            "Weighted static gains on one source. Verify rotation, availability and total costs before buying.",
            "Levels include hypothetical savings. Thresholds measure percentage points over the free or current plan.",
            "Common points and prices for supplied changes are inputs. Do not spend unconfirmed points.",
        ],
    )
    if cache is not None:
        out.update(cache=cache, league=hero["lastLeague"], needsRecheck=True)
        out["warnings"].extend(cache["warnings"])
        if any(s["ageSeconds"] > 120 for s in cache["runs"]):
            out["warnings"].append(
                "Offers are over two minutes old. Recheck finalists and their exact rolls."
            )
    deadline = time.monotonic() + 175
    try:
        ranked, bases = [], []
        if cache is not None:
            rejected = Counter()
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
            candidates = exclude_unchanged(items, texts)
            out["coverage"]["unchangedListings"] = len(items) - len(candidates)
            ranked, bases = market_trials(
                runtime,
                snapshot,
                goals,
                candidates,
                limit,
                max_picks,
                package_limit,
                rules,
                allow_tradeoffs,
                out,
                rejected,
                deadline,
                position_texts,
                locked,
                max_ehp_loss_percent,
            )
        manual = manual_picks(options or [], items)
        choices, truncated = schedule(manual, ranked, levels, price(budget), max_picks, final_limit)
        if position_texts:
            choices = refine(
                runtime,
                snapshot,
                goals,
                position_texts,
                choices,
                manual,
                levels,
                price(budget),
                max_picks,
                package_limit,
                final_limit,
                rules,
                max_ehp_loss_percent,
                locked,
                deadline,
                out,
            )
            placements = out["coverage"].get("placements", {})
            truncated |= placements.get("capped", False) or placements.get("finalistsCapped", False)
        out["coverage"].update(supplied=len(manual), finalists=len(choices), finalistsCapped=truncated)
        out["truncated"] = truncated or not out["coverage"].get("marketSearch", {}).get(
            "exhaustive", True
        )
        if out["truncated"]:
            out["warnings"].append("Bounded search. Only the listed finalists were fully rebuilt.")
        if choices:
            replay(
                runtime,
                snapshot,
                out,
                goals,
                choices,
                bases,
                rules,
                allow_tradeoffs,
                max_ehp_loss_percent,
                points,
                max_refund,
                set(protect or []),
                locales,
                deadline,
            )
        summarize(out, levels, price(budget), step_percent)
        _include_staged(out, snapshot.get("afterEquipment"))
    except TimeoutError:
        out.update(decision="incomplete", truncated=True, rows=[], frontier=[], manualReview=[])
        out["warnings"].append("Timeout. No partial ranking.")
    budget_coverage(out, texts, options, auto_positions)
    if run_ids:
        if market.snapshot()["hero"]["token"] != hero["token"]:
            raise ValueError("Live build changed during budget optimization.")
        if first.source == "character":
            match_live_character(runtime, first.sha256, hero)
    return out


def register_budget(server, runtime, read, *, character, live_export):
    @server.tool(annotations=read)
    async def pob_optimize_budget(
        goals: Annotated[list[Scenario], Field(min_length=1, max_length=3)],
        budget: Price,
        currency: Literal["div", "ex", "c"] = "div",
        tiers: Annotated[list[Price], Field(max_length=8)] | None = None,
        options: Annotated[list[BudgetOption], Field(max_length=12)] | None = None,
        run_ids: Annotated[list[Run], Field(max_length=6)] | None = None,
        points: Annotated[int, Field(ge=0, le=15)] = 0,
        max_refund: Annotated[int, Field(ge=0, le=15)] = 0,
        protect: Annotated[list[Index], Field(max_length=256)] | None = None,
        max_picks: Annotated[int, Field(ge=1, le=3)] = 3,
        package_limit: Annotated[int, Field(ge=1, le=1000)] = 200,
        final_limit: Annotated[int, Field(ge=1, le=24)] = 12,
        step_percent: Annotated[float, Field(ge=0, le=1000, allow_inf_nan=False)] = 5,
        max_ehp_loss_percent: Annotated[float, Field(ge=0, le=100, allow_inf_nan=False)] = 0,
        rules: Rules | None = None,
        allow_tradeoffs: bool = False,
        slot_costs: Annotated[dict[Name, Price], Field(max_length=32)] | None = None,
        listing_costs: Annotated[dict[Listing, Price], Field(max_length=100)] | None = None,
        runes: Sockets | None = None,
        link_locale: TradeLocale | None = None,
        allow_stale: bool = False,
        after_equipping: AfterEquipping | None = None,
        auto_positions: bool = True,
        second_pass: SecondPass | None = None,
    ) -> dict[str, Any]:
        """Compare free changes, gear, jewels, tree paths, active gems and supports at several budgets.
        For equipment the default explores owned placements including both ring positions.
        after_equipping is already owned and is excluded from all costs. Use the same context.
        For active gems, including nested skills, supply the existing position and level or quality
        without name. Only a support replacement takes a name. Verify the effect in the same group.
        Use one build revision and currency. Supply cached run_ids and/or complete priced options.
        Include tiers above budget to look ahead. Supply confirmed common points for socket routes.
        Read decision first. current.best can lose to free by the step_percent test (default 5
        score points). Use current.replay.changes on the original. For a gear finalist pass
        nonempty current.replay.after_equipping to links, tree, jewel and rotation reports.
        Only full native package replays count. Check coverage, manualReview and recheck before buying.
        Set second_pass={} to automatically repeat the searches on an actionable equipment finalist.
        This report makes no external request. Stale runs are only available for historical replay.
        """
        if second_pass and after_equipping:
            raise ValueError("For an already staged loadout use pob_reoptimize directly.")
        result = await asyncio.to_thread(
            optimize_budget,
            runtime,
            goals,
            budget,
            currency,
            tiers=tiers,
            options=options,
            run_ids=run_ids,
            points=points,
            max_refund=max_refund,
            protect=protect,
            max_picks=max_picks,
            package_limit=package_limit,
            final_limit=final_limit,
            step_percent=step_percent,
            max_ehp_loss_percent=max_ehp_loss_percent,
            rules=rules,
            allow_tradeoffs=allow_tradeoffs,
            slot_costs=slot_costs,
            listing_costs=listing_costs,
            runes=runes,
            link_locale=link_locale,
            allow_stale=allow_stale,
            after_equipping=after_equipping,
            auto_positions=auto_positions,
            character=character,
            live_export=live_export,
        )
        if second_pass is not None:
            replay = (result.get("current") or {}).get("replay") or {}
            gear = replay.get("after_equipping")
            if result.get("decision") not in {"free", "review_upgrade"} or not gear:
                result["secondPass"] = {"status": "not_applicable", "reason": "no_actionable_gear"}
            else:
                try:
                    _, result["secondPass"] = await server.call_tool(
                        "pob_reoptimize",
                        {
                            "goals": [g.model_dump(exclude_none=True) for g in goals],
                            "after_equipping": gear,
                            "rules": (rules or Rules()).model_dump(),
                            "options": second_pass.model_dump(exclude_none=True),
                        },
                    )
                except ToolError:
                    result["secondPass"] = {"status": "failed", "reason": "rerun_pob_reoptimize"}
        return result
