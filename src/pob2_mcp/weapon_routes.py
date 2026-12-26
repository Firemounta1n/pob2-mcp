"""Bounded search over PoB paths. Only detached replays determine the final order."""

from collections import defaultdict
from dataclasses import dataclass
from itertools import combinations


@dataclass(frozen=True)
class Move:
    gain: float = 0
    defence: float = 0
    add: tuple = ()  # (node, pool) pairs in allocation order
    refund: tuple = ()
    roots: tuple = ()

    @property
    def cost(self):
        return len(self.add) - len(self.refund)

    def rank(self):
        return -self.gain, len(self.refund), -self.defence, len(self.add), self.add, self.refund

    def join(self, other):
        return Move(
            self.gain + other.gain,
            self.defence + other.defence,
            self.add + other.add,
            self.refund + other.refund,
            self.roots + other.roots,
        )


def _paths(scans, goals, pool, action, protect):
    # A common route is only usable if the same steps work in every setup.
    tables = []
    for scan, goal in zip(scans, goals):
        if pool and pool != goal.build.weapon_set:
            continue
        scope = "weapon" if pool else "common"
        rows = scan[scope].get(action, {}).get("rows", [])
        tables.append(
            (
                scan["stats"],
                goal,
                {
                    tuple(r["path"]): r
                    for r in rows
                    if r["set"] == pool
                    and not r.get("hasChoice")
                    and not r.get("protectedPath")
                    and protect.isdisjoint(r["path"])
                },
            )
        )
    keys = set.intersection(*(set(tab) for _, _, tab in tables))
    paths = {}
    for path in sorted(keys):
        gain = defence = 0
        for base, goal, tab in tables:
            delta = tab[path]["delta"]
            gain += goal.weight * delta[goal.metric] / base[goal.metric]
            if base.get("TotalEHP"):
                defence += goal.weight * delta.get("TotalEHP", 0) / base["TotalEHP"]
        if action == "refund":
            paths[path] = Move(gain, defence, refund=path)
        else:
            roots = tuple({tab[path]["root"] for _, _, tab in tables if tab[path].get("root")})
            paths[path] = Move(gain, defence, tuple((node, pool) for node in path), roots=roots)
    return paths


def _best(moves, cap):
    buckets = defaultdict(list)
    for move in sorted(moves, key=Move.rank):
        bucket = buckets[move.cost]
        if len(bucket) < cap:
            bucket.append(move)
    return [m for group in buckets.values() for m in group]


def _options(scans, goals, pool, protect, distance, refunds):
    paths = _paths(scans, goals, pool, "add", protect)
    adds = _best(paths.values(), 14)
    # Include two branches (e.g. two leaves after the same connector).
    # Subtract their shared prefix exactly once in the estimate and point count.
    forks = {}
    for x, y in combinations(adds, 2):
        prefix = tuple(n for n, _ in x.add if (n, pool) in y.add)
        k = len(prefix)
        if k >= min(len(x.add), len(y.add)) or len(x.add) + len(y.add) - k > distance:
            continue
        if k and (
            prefix not in paths or x.add[:k] != y.add[:k] or tuple(n for n, _ in x.add[:k]) != prefix
        ):
            continue
        both = x.join(y)
        shared = paths.get(prefix, Move())
        merged = x.add + y.add[k:]
        forks[tuple(sorted(merged))] = Move(
            both.gain - shared.gain, both.defence - shared.defence, merged, roots=both.roots
        )
    adds = _best(adds + list(forks.values()), 12)
    removes = _best(_paths(scans, goals, pool, "refund", protect).values(), 10)
    if refunds >= 2:
        pairs = []
        for x, y in combinations(removes, 2):
            if len(x.refund) + len(y.refund) <= refunds and set(x.refund).isdisjoint(y.refund):
                pairs.append(x.join(y))
        removes = _best(removes + pairs, 10)
    options = [
        a.join(r)
        for a in [Move(), *adds]
        for r in [Move(), *removes]
        if set(a.roots).isdisjoint(r.refund)
    ]
    # Retain low-churn variants alongside the highest predicted gain.
    short = _best(options, 7)
    short.extend(_best([m for m in options if not m.refund], 3))
    return list(dict.fromkeys([Move(), *short]))


def _combine(pools, budget, ceiling):
    # Key by actual cost, not the sum of weapon points. A common refund
    # can fund an addition to EACH set. Keep alternatives for later conflicts.
    states = {(0, 0): [Move()]}
    for pool, moves in enumerate(pools):
        staged = defaultdict(list)
        for (common, peak), partial in states.items():
            for m in moves:
                c = common if pool else budget["common"] + m.cost
                count = budget["bySet"][pool - 1] + m.cost if pool else 0
                high = max(peak, count)
                if count < 0 or high > budget["cap"] or c + high > ceiling:
                    continue
                added = {n for n, _ in m.add}
                for prev in partial:
                    if not added.isdisjoint(n for n, _ in prev.add) or not set(m.roots).isdisjoint(
                        prev.refund
                    ):
                        continue
                    staged[c, high].append(prev.join(m))
        states = {k: sorted(v, key=Move.rank)[:24] for k, v in staged.items()}
    return [m for options in states.values() for m in options if m.add or m.refund]


def shortlist(scans, goals, ceiling, protect, distance, refunds, candidates, lock_common, loss=0):
    budget = scans[0]["points"]
    pools = [
        [Move()] if i == 0 and lock_common else _options(scans, goals, i, protect, distance, refunds)
        for i in range(len(goals) + 1)
    ]
    moves = _combine(pools, budget, ceiling)
    # Reserve room for plans predicted to preserve defences. High damage
    # routes with fragile donors would otherwise dominate the entire beam.
    weights = [g.weight for g in goals]
    guarded = _combine(
        [
            [m for m in choices if m.defence >= -weight * loss / 100 - 1e-9]
            for choices, weight in zip(pools, [sum(weights), *weights])
        ],
        budget,
        ceiling,
    )
    # Preserve the best no-refund and isolated changes even when joint
    # candidates crowd the beam. A bad donor must not spoil the entire run.
    single = []
    for i, options in enumerate(pools):
        solo = [o if j == i else [Move()] for j, o in enumerate(pools)]
        one = _combine(solo, budget, ceiling)
        single.extend(sorted(one, key=Move.rank)[:1])
    cheap = _combine([[m for m in p if not m.refund] for p in pools], budget, ceiling)
    ranked = sorted(moves + guarded + single + cheap, key=Move.rank)
    if not ranked:
        return [], 0
    selected = []
    seen = set()

    def take(m):
        key = tuple(sorted(m.add)), tuple(sorted(m.refund))
        if key not in seen and len(selected) < candidates:
            seen.add(key)
            selected.append({"refund": list(m.refund), "add": [{"id": n, "set": s} for n, s in m.add]})

    if guarded:
        take(min(guarded, key=Move.rank))
    if cheap:
        take(min(cheap, key=Move.rank))
    take(ranked[0])
    for m in sorted(single, key=Move.rank):
        if m.gain > 0 and len(selected) < max(3, candidates - 2):
            take(m)
    for m in sorted(ranked, key=lambda move: (len(move.refund), move.rank())):
        if m.gain > 0 and len(selected) < candidates - 1 and m.refund:
            take(m)
            break
    donors = set()
    for m in ranked:
        if m.refund not in donors:
            take(m)
            donors.add(m.refund)
    for m in ranked:
        take(m)
    return selected, len(moves)
