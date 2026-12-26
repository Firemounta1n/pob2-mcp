"""One strike can contain several simultaneous damage rolls. Never multiply a PoB total twice."""

from math import isclose, isfinite
from statistics import fmean

from .optimization import is_number

VIEWS = ("damage", "linearBurstEstimate", "strikeDamage")


def prepare_strikes(action, values, row):
    stats = row["stats"]
    hits = stats.get("AverageBurstHits")
    together = row.get("simultaneousBurstHits", 1)
    count = hits / together if is_number(hits) and together in (1, 2) else 0
    known = isfinite(count) and 1 <= count <= 256 and isclose(count, round(count), abs_tol=1e-6)
    profile = row.get("burstProfile")
    if profile and (
        not known
        or not isclose(count, profile["strikes"], abs_tol=1e-6)
        or profile["speed"] <= -100
        or profile["ramp"] < 0
    ):
        raise ValueError("Inconsistent native strike profile. Verify the selected skill part and hand.")
    if action.strike_times:
        if known and len(action.strike_times) != round(count):
            raise ValueError("The strike schedule does not match PoB's simultaneous strike count.")
        offsets = action.strike_times
        source = "provided_fractions"
    elif profile:
        # Same model as the skill's PoB pre-calculation: one non-damaging
        # normal attack followed by N faster strikes. Do not apply speed twice.
        ratio = 1 + profile["speed"] / 100
        offsets = [(ratio + i) / (ratio + round(count)) for i in range(1, round(count) + 1)]
        source = "pob_windup"
        values["warnings"].append(
            "PoB assumes one normal non-hitting windup. Strike timestamps are modeled, not observed."
        )
    elif known:
        offsets = [i / round(count) for i in range(1, round(count) + 1)]
        source = "even_spacing"
        values["warnings"].append(
            "Strike offsets assume equal spacing, first strike after one interval. No observed timestamps."
        )
    else:
        values.update(strikeSource="unknown")
        values["warnings"].append(
            "Unknown or fractional strike count. Supply strike_times. Completed damage only."
        )
        return
    n = len(offsets)
    weights = action.strike_weights
    weight_source = "provided"
    if not weights and profile:
        weights = [1 + i * profile["ramp"] / 100 for i in range(n)]
        weight_source = "pob_strike_ramp"
    if not weights:
        first = stats.get("AverageDamage")
        total = values["damage"]
        # CalcOffence may reduce repeat damage, e.g. seals. Preserve both the
        # first roll and the total instead of repeating the first damage value.
        if known and n > 1 and is_number(first) and 0 < first < total:
            repeat = (total - first) / (hits - 1)
            weights = [first + (together - 1) * repeat] + [repeat * together] * (n - 1)
            weight_source = "pob_first_and_repeats"
        else:
            weights = [1] * n
            weight_source = "equal"
    mass = sum(weights)
    values.update(
        strikeSource=source,
        strikeWeightSource=weight_source,
        strikeOffsets=[f * values["time"] for f in offsets],
        strikeFractions=[x / mass for x in weights],
        simultaneousHits=together,
    )


def scoring_windows(actions, seconds):
    if not any(a.mode == "burst" for a in actions.values()):
        return [seconds]
    return sorted(
        {
            t
            for t in (
                1,
                2,
                3,
                5,
                10,
                15,
                30,
                round(seconds * 0.85, 8),
                round(seconds * 0.95, 8),
                seconds,
            )
            if 0 < t <= seconds
        }
    )


def windows(actions, seconds, checks):
    if not any(a.mode == "burst" for a in actions.values()):
        return checks or []
    return sorted(set(checks or []) | set(scoring_windows(actions, seconds)))


def _points(row, seconds):
    dist = row.get("distribution")
    if dist:
        return {p["at"]: p for p in dist["meanWindows"]}
    return {p["at"]: p for p in [*row["checkpoints"], dict(row, at=seconds)]}


def _gain(base, current):
    return 100 * (current / base - 1) if base > 1e-8 else None


def compare_windows(base, trial, seconds, actions):
    """Fixed windows are independent of display checkpoints. Skip zero denominators."""
    a, b = _points(base, seconds), _points(trial, seconds)
    selected = scoring_windows(actions, seconds)
    rows = []
    for t in sorted(a):
        row = {k: _gain(a[t][k], b[t][k]) for k in VIEWS}
        rows.append(dict(at=t, scored=t in selected, **row))
    stable = [r for r in rows if r["scored"]]
    usable = [r for r in stable if r["strikeDamage"] is not None]

    # Weight by baseline damage, avoiding huge gains at tiny denominators.
    def score(metric):
        return _gain(sum(a[r["at"]][metric] for r in usable), sum(b[r["at"]][metric] for r in usable))

    scores = {k: score(k) for k in VIEWS}
    flags = []
    if not usable or base.get("unknownStrikeTiming") or trial.get("unknownStrikeTiming"):
        flags.append("missing_timing")
    for key in ("strikeDamage", "linearBurstEstimate"):
        vals = [r[key] for r in stable if r[key] is not None]
        if vals and min(vals) < -1e-6 and max(vals) > 1e-6:
            flags.append("window_sign_change")
            break
    for r in stable:
        vals = [r[k] for k in VIEWS if r[k] is not None]
        if vals and min(vals) < -1e-6 and max(vals) > 1e-6:
            flags.append("method_sign_change")
            break
    for r in stable:
        vals = [r[k] for k in VIEWS if r[k] is not None]
        if vals and max(vals) - min(vals) > 5:
            flags.append("spread_over_5pp")
            break
    return {"windows": rows, "scoredAt": [r["at"] for r in usable], "scores": scores, "flags": flags}


def mean_windows(rows, seconds):
    pts = [_points(r, seconds) for r in rows]
    return [dict(at=t, **{k: fmean(p[t][k] for p in pts) for k in VIEWS}) for t in sorted(pts[0])]
