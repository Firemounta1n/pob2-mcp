"""Bounded candidate generation. Only a joint PoB calculation can validate a package."""

from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from heapq import nsmallest
from itertools import islice, zip_longest


@dataclass(slots=True)
class _Candidate:
    ids: tuple[int, ...]
    cost: Decimal
    score: float
    gains: tuple[float, ...]
    deficits: tuple[float, ...]
    shortfall: float


def _interleave(lists, limit):
    seen = set()
    result = []
    for row in zip_longest(*lists):
        for pick in row:
            if pick is not None and pick.ids not in seen:
                seen.add(pick.ids)
                result.append(pick)
                if len(result) == limit:
                    return result
    return result


def _diverse(pool, items, count, *, singles=False):
    """Keep distinct slot combinations, cheap alternatives and ways to recover missing stats."""
    if not pool:
        return []

    def safe(p):
        return p.shortfall, -p.score, p.cost

    best, cheapest = {}, {}
    for p in pool:
        slots = tuple(sorted(items[i]["slot"] for i in p.ids))
        if slots not in best or safe(p) < safe(best[slots]):
            best[slots] = p
        if slots not in cheapest or (p.cost, -p.score) < (cheapest[slots].cost, -cheapest[slots].score):
            cheapest[slots] = p

    def efficiency(p):
        return -p.score / max(float(p.cost), 1e-12), p.cost

    # A missing stat on one listing must not disqualify an entire combination.
    # Keep raw score leaders as well as predictions that clear the constraints.
    safe_order = nsmallest(count, pool, key=safe)
    if singles:
        # A specialist with weak standalone damage may fix an otherwise unusable weapon.
        specialists = [
            min(pool, key=lambda p: (p.deficits[n], -p.score, p.cost))
            for n in range(len(pool[0].deficits))
        ]
    else:
        specialists = []
    ranks = [
        specialists,
        sorted(best.values(), key=safe),
        # Leave room for another slot even if one slot dominates all global rankings.
        sorted(cheapest.values(), key=lambda p: (p.cost, -p.score)),
        safe_order[::2],
        safe_order[1::2],
        nsmallest(count, pool, key=lambda p: (-p.score, p.cost)),
        nsmallest(count, pool, key=efficiency),
        nsmallest(count, pool, key=lambda p: (p.cost, -p.score)),
        nsmallest(count, pool, key=lambda p: (-min(p.gains, default=0), p.shortfall, -p.score)),
    ]
    for n in range(len(pool[0].gains)):
        ranks.append(nsmallest(count, pool, key=lambda p: (-p.gains[n], p.shortfall, p.cost)))
    return _interleave(ranks, count)


def _affordable(ordered, items, costs, budget, max_picks):
    # Every prefix of length >= 2 is itself a valid package. Stopping after
    # limit+1 yields also bounds the number of deeper branches ever traversed.
    def visit(start, ids, slots, keys, left):
        for pos in range(start, len(ordered)):
            i = ordered[pos]
            if costs[i] > left:
                break
            slot, key = items[i]["slot"], items[i]["key"]
            if slot in slots or key in keys:
                continue
            picks = (*ids, i)
            if len(picks) >= 2:
                yield tuple(sorted(picks))
            if len(picks) < max_picks:
                yield from visit(pos + 1, picks, slots | {slot}, keys | {key}, left - costs[i])

    if max_picks >= 2:
        yield from visit(0, (), set(), set(), budget)


def _extend(beam, singles, items, budget, baseline):
    seen = set()
    result = []
    for left in beam:
        keys = {items[i]["key"] for i in left.ids}
        slots = {items[i]["slot"] for i in left.ids}
        for right in singles:
            cost = left.cost + right.cost
            if cost > budget:
                break
            i = right.ids[0]
            if items[i]["key"] in keys or items[i]["slot"] in slots:
                continue
            ids = tuple(sorted((*left.ids, i)))
            if ids in seen:
                continue
            seen.add(ids)
            # Each standalone deficit already contains the baseline once.
            deficits = tuple(
                a + b - base for a, b, base in zip(left.deficits, right.deficits, baseline)
            )
            result.append(
                _Candidate(
                    ids,
                    cost,
                    left.score + right.score,
                    tuple(a + b for a, b in zip(left.gains, right.gains)),
                    deficits,
                    sum(d for d in deficits if d > 0),
                )
            )
    return result


def shortlist(items, budget, max_picks, limit, *, baseline_deficits=None):
    """Return original row indices for affordable multi-item trials and coverage metadata.

    Deficits are signed gaps to the same floors in every row. Positive means
    short. Supply signed baseline gaps when rows contain absolute gaps.
    """
    if not 1 <= max_picks <= 4 or limit < 0:
        raise ValueError("Choose one to four purchases and a nonnegative trial limit.")
    budget = Decimal(str(budget))
    costs = [Decimal(str(r["total"])) for r in items]
    if not budget.is_finite() or budget < 0 or any(not v.is_finite() or v < 0 for v in costs):
        raise ValueError("Budget and total costs must be finite and nonnegative.")
    ordered = sorted((i for i, cost in enumerate(costs) if cost <= budget), key=costs.__getitem__)
    preview = list(islice(_affordable(ordered, items, costs, budget, max_picks), limit + 1))
    exhaustive = len(preview) <= limit
    selected = preview[:limit]
    if not exhaustive and limit:
        candidates = [
            _Candidate(
                (i,),
                costs[i],
                items[i]["score"],
                tuple(items[i]["gains"]),
                tuple(items[i]["deficits"]),
                sum(d for d in items[i]["deficits"] if d > 0),
            )
            for i in ordered
        ]
        baseline = tuple(baseline_deficits or (0,) * len(candidates[0].deficits))
        if any(
            len(p.deficits) != len(baseline) or len(p.gains) != len(candidates[0].gains)
            for p in candidates
        ):
            raise ValueError("Every listing must use the same goals and constraint dimensions.")
        width = min(160, max(80, limit // 5))
        beam = _diverse(candidates, items, width, singles=True)
        singles = sorted(beam, key=lambda p: p.cost)
        lists = []
        for _ in range(2, max_picks + 1):
            pool = _extend(beam, singles, items, budget, baseline)
            if not pool:
                break
            ranked = _diverse(pool, items, max(limit, width))
            lists.append(ranked)
            beam = ranked[:width]
        selected = [p.ids for p in _interleave(lists, limit)]
        if len(selected) < limit:
            # Price or duplicate listing keys may leave a sparse beam. Fill
            # any remaining trials with known legal packages from the preview.
            selected = list(dict.fromkeys(selected + preview))[:limit]
    return selected, {
        "exhaustive": exhaustive,
        "affordableAtLeast": len(preview),
        "selected": len(selected),
        "bySize": dict(Counter(str(len(p)) for p in selected)),
    }
