"""Generate paid placements and zero-cost moves before the final native budget replays."""

from collections import Counter
from dataclasses import replace
from decimal import Decimal
from itertools import combinations

from .gear_analysis import _evaluate, _measure
from .gear_positions import placements, ring_layouts
from .models import Equip

RINGS = {"Ring 1", "Ring 2", "Ring 3"}


def exclude_unchanged(items, texts):
    """Skip identical fixed-slot replacements. An identical second ring can still be useful."""

    def unchanged(item):
        slot = item["slot"]
        if slot in RINGS or slot not in texts:
            return False
        return texts[slot].strip().splitlines() == item["raw"].strip().splitlines()

    return [item for item in items if not unchanged(item)]


def ring_pool(items, texts, locked):
    """Expand actual listing destinations. Preserve the receipt slot for exact rechecks."""
    rings = sorted(RINGS.intersection(texts))
    if len(rings) < 2 or locked:
        return items
    result = list(items)
    known = {(o["key"], o["slot"]) for o in items}
    for item in items:
        if item["slot"] not in rings:
            continue
        for dest in rings:
            identity = (item["key"], dest)
            if identity not in known:
                result.append(dict(item, slot=dest, receiptSlot=item["slot"]))
                known.add(identity)
    return result


def _owned(move, texts):
    from .budget import Pick

    key = "owned:" + "|".join(f"{dst}<-{src}" for dst, src in sorted(move.items()))
    return Pick(
        key, Decimal(0), [Equip(op="equip", slot=dst, text=texts[src]) for dst, src in move.items()]
    )


def arrangements(combo, texts, locked):
    """A purchased ring and a retained ring are different identities, even with equal rolls."""
    ring_picks = {}
    other = []
    for p in combo:
        if len(p.changes) == 1 and isinstance(p.changes[0], Equip) and p.changes[0].slot in RINGS:
            ring_picks[p.key] = p
        else:
            other.append(p)
    # A caller-specified inventory id or slot-specific setup is not freely relocatable.
    if (
        not RINGS.intersection(texts)
        or any(c.slot in RINGS for p in other for c in p.changes if isinstance(c, Equip))
        or any(
            not p.changes[0].text or p.changes[0].slot not in texts or (p.listing and locked)
            for p in ring_picks.values()
        )
    ):
        yield combo
        return
    if len(RINGS.intersection(texts)) < 2:
        yield combo
        return
    for layout in ring_layouts(texts, ring_picks):
        picks = list(other)
        move = {}
        for dest, (kind, key) in layout.items():
            if kind == "owned":
                move[dest] = key
            else:
                p = ring_picks[key]
                listing = p.listing
                if listing:
                    listing = dict(
                        listing, receiptSlot=listing.get("receiptSlot", listing["slot"]), slot=dest
                    )
                picks.append(
                    replace(
                        p, listing=listing, changes=[p.changes[0].model_copy(update={"slot": dest})]
                    )
                )
        if move:
            picks.append(_owned(move, texts))
        yield tuple(picks)


def _identity(combo):
    return tuple(
        sorted((p.key, tuple(c.slot for c in p.changes if isinstance(c, Equip))) for p in combo)
    )


def _all_gear(combo):
    return all(
        isinstance(c, Equip) and c.text and not c.slot.startswith("Jewel ")
        for p in combo
        for c in p.changes
    )


def refine(
    runtime,
    snapshot,
    goals,
    texts,
    scheduled,
    manual,
    levels,
    budget,
    max_picks,
    package_limit,
    final_limit,
    rules,
    ehp,
    locked,
    deadline,
    report,
):
    """Screen the small manual equipment pool too. Failed singles may form a valid joint package."""
    from .budget import compatible

    if not texts:
        return scheduled
    moves, capped = placements(texts)
    proposals = {}
    mixed = []
    for move in moves:
        combo = (_owned(move, texts),)
        proposals[_identity(combo)] = (combo, Decimal(0))
    gear = [p for p in manual if _all_gear([p])]
    candidates = list(scheduled)
    for count in range(1, max_picks + 1):
        for combo in combinations(gear, count):
            cost = sum(p.cost for p in combo)
            if cost <= max(levels):
                candidates.append((combo, cost))
    if not candidates and not moves:
        return scheduled
    bound = max(package_limit, final_limit) + len(moves)
    for combo, cost in candidates:
        if not _all_gear(combo):
            if (combo, cost) in scheduled:
                mixed.append((combo, cost))
            continue
        for layout in arrangements(combo, texts, locked):
            if not compatible(layout):
                continue
            signature = _identity(layout)
            if signature in proposals:
                continue
            if len(proposals) >= bound:
                capped = True
                continue
            proposals[signature] = layout, cost
    if not proposals:
        return scheduled
    groups = [
        [{"slot": c.slot, "raw": c.text} for p in combo for c in p.changes]
        for combo, _ in proposals.values()
    ]
    bases, rows, unknown = _measure(runtime, snapshot, goals, groups, rules, deadline)
    report["replacedWarnings"].update(unknown)
    ordered, reasons = [], Counter()
    by_slot = Counter()
    for entry, trials, group in zip(proposals.values(), rows, groups, strict=True):
        evaluation = _evaluate(goals, bases, trials, rules, ehp)
        by_slot.update({x["slot"] for x in group})
        error = evaluation.get("error")
        flags = evaluation.get("flags")
        review = any(x["slot"] in unknown for x in group)
        if error or flags or review:
            reasons[error or (flags[0] if flags else "unparsed_original")] += 1
        ordered.append(
            (
                (
                    bool(error),
                    bool(flags),
                    review,
                    -evaluation.get("scorePercent", 0),
                    entry[1],
                    len(group),
                ),
                entry,
            )
        )
    ordered.sort(key=lambda r: r[0])
    shortlist = {}

    def take(entry):
        if entry and len(shortlist) < final_limit:
            shortlist.setdefault(_identity(entry[0]), entry)

    def best(cap, paid):
        return next((e for _, e in ordered if e[1] <= cap and (e[1] > 0) == paid), None)

    # Reserve the best feasible free placement, even if it is only a fraction of a percent.
    free = best(Decimal(0), False)
    if free and any(
        entry == free and not any(priority[:3]) and priority[3] < -1e-8 for priority, entry in ordered
    ):
        take(free)
    for e in mixed:
        if e[1] == 0:
            take(e)
    take(best(budget, True))
    for cap in levels:
        take(best(cap, True))
    # Keep a share for tree, skill and jewel packages in cross-category budgets.
    for e in mixed:
        take(e)
    # Distinct purchased sets get a replay before alternative placements of
    # the exact same listings. This also keeps low-cost armour on the frontier.
    seen = set()
    for _, e in ordered:
        identity = tuple(
            sorted(
                p.listing["key"] if p.listing else p.key for p in e[0] if not p.key.startswith("owned:")
            )
        )
        if identity and identity not in seen:
            take(e)
            seen.add(identity)
    for _, e in ordered:
        take(e)
    report["coverage"]["placements"] = {
        "freeGenerated": len(moves),
        "screened": len(ordered),
        "bySlot": dict(by_slot),
        "flags": dict(reasons),
        "capped": capped,
        "ringMovesLockedBySetup": locked,
        "finalistsCapped": len(proposals) + len(mixed) > len(shortlist),
    }
    return list(shortlist.values())
