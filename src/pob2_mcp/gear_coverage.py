"""Separate intent, search receipts, screening and full replays. A draft never counts as a search."""

from collections import Counter

from .optimization import is_number


def audit_coverage(out, selected):
    effects = out.get("effects", [])
    measured = Counter(v["slot"] for v in effects if is_number(v.get("valuePercent")))
    plans = {x["slot"]: x for x in out.get("searches", {}).get("slots", [])}
    probes = out.get("affixCoverage", {})
    rows = []
    for row in out["inventory"]["slots"]:
        s = row["slot"]
        plan = plans.get(s, {})
        counts = probes.get("slots", {}).get(s, {})
        gaps = []
        if row["state"] != "equipped":
            gaps.append(row["state"])
        elif s not in selected:
            gaps.append("outside_requested_scope")
        elif probes:
            if s in probes["controlErrors"]:
                gaps.append(probes["controlErrors"][s])
            if not counts.get("eligible"):
                gaps.append("no_supported_probe")
            if counts.get("generated", 0) < counts.get("eligible", 0):
                gaps.append("probe_limit")
            if measured[s] < counts.get("generated", 0):
                gaps.append("partial_measurement")
            if out["stage"] == "searches" and not plan.get("directions"):
                gaps.append(plan.get("status", "missing_plan"))
        rows.append(
            {
                "slot": s,
                "state": row["state"],
                "requested": s in selected,
                "eligible": counts.get("eligible"),
                "measured": measured[s],
                "directions": len(plan.get("directions", [])),
                "gaps": gaps,
            }
        )
    out["coverage"] = {
        "slots": rows,
        "eligible": probes.get("eligible"),
        "measured": sum(measured.values()),
        "incompleteSlots": [
            r["slot"] for r in rows if r["gaps"] and r["state"] in ("missing", "equipped")
        ],
        "directions": sum(r["directions"] for r in rows),
        "submitted": False,
        "marketChecked": False,
    }


def budget_coverage(out, texts, options, enabled):
    receipts = out.get("cache", {}).get("runs", [])
    received, supplied, replayed = Counter(), Counter(), Counter()
    searched, limited = set(), set()
    for r in receipts:
        received.update(r["slots"])
        searched.update(r["slots"])
        limited.update(r["missingSlots"] + r["cappedSlots"])
        if r["stale"] or r["budget"] < out["budget"]:
            limited.update(r["slots"])
    for option in options or []:
        supplied.update(c.slot for c in option.changes if c.op == "equip")
    for row in out["rows"]:
        replayed.update(row.get("equippedSlots", []))
    coverage = out["coverage"]
    screened = coverage.get("placements", {}).get("bySlot", {})
    slots = list(dict.fromkeys([*texts, *received, *supplied, *replayed, *sorted(limited)]))
    rows = {}
    for s in slots:
        rows[s] = {
            "equipped": s in texts,
            "supplied": supplied[s],
            "searched": s in searched,
            "received": received[s],
            "limitedReceipt": s in limited,
            "placementScreens": screened.get(s, 0),
            "verifiedReplays": replayed[s],
            "replacedUnknown": s in out["replacedWarnings"],
        }
    skipped = [s for s in texts if s not in searched and not supplied[s]]
    coverage.update(
        slots=rows,
        withoutCandidates=skipped,
        autoPositions=enabled,
        uncheckedMarketSlots=[s for s in texts if s not in searched],
        partial=bool(
            skipped
            or limited
            or out["truncated"]
            or out["manualReview"]
            or out["replacedWarnings"]
            or out.get("cache", {}).get("partial")
        ),
    )
    if skipped:
        out["warnings"].append(
            "Some equipped slots had no purchase input. See coverage.withoutCandidates."
        )
    if not enabled:
        out["warnings"].append(
            "Automatic positions disabled. Supply and verify free assignments separately."
        )


def compare_to_free(out):
    """Normalize each gain against a single feasible free row, never a per-stat fantasy maximum."""
    free = next((r for r in out["rows"] if r["cost"] == 0 and r["scorePercent"] > 1e-8), None)
    for row in out["rows"]:
        deltas = []
        for i, effect in enumerate(row.get("goals", [])):
            reference = free["goals"][i] if free else {}
            floor = 100 + reference.get("gainPercent", 0)
            relative = (
                100 * (effect["gainPercent"] - reference.get("gainPercent", 0)) / floor
                if floor > 0
                else None
            )
            effect["gainVsFreePercent"] = relative
            delta = effect.get("delta", {})
            old = reference.get("delta", {})
            effect["deltaVsFree"] = {
                k: v - old.get(k, 0) for k, v in delta.items() if not free or k in old
            }
            deltas.append(relative)
        row["gainVsFreePercent"] = deltas
    if free:
        out["freeReplay"] = {"keys": free["keys"], "changes": free.get("_replay", [])}
    out["relativeTo"] = "best_free" if free else "original"
