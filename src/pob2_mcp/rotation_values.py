"""Translate an isolated PoB MAIN result into one activation on a timeline."""

import math

from .encounter import METRICS, RESOURCES, payment
from .optimization import is_number


def _number(value, key, *, positive=False):
    if not is_number(value) or value < 0 or (positive and value == 0):
        raise ValueError(f"Missing or invalid {key} for rotation.")
    return value


def _timing(stats, mode, damage, use_time, native_cd, warnings):
    if use_time is not None:
        return _number(use_time, "use_time", positive=True), "use_time"
    if stats.get("SkillTriggerRate") is not None:
        raise ValueError("A trigger rate does not specify action time. Supply use_time.")
    if "WarcryCastTime" in stats:
        return _number(stats["WarcryCastTime"], "WarcryCastTime", positive=True), "WarcryCastTime"

    elapsed, source = stats.get("Time"), "Time"
    if elapsed is None and stats.get("Speed"):
        elapsed, source = 1 / _number(stats["Speed"], "Speed", positive=True), "1/Speed"
    # CalcOffence caps Speed at Repeats / Cooldown before setting Time.
    # The original spell CastRate, when available, precedes that cap.
    repeats = _number(stats.get("Repeats", 1), "Repeats", positive=True)
    if native_cd and (
        elapsed is None or math.isclose(_number(elapsed, "Time") * repeats, native_cd, rel_tol=1e-6)
    ):
        if mode == "burst" or not stats.get("CastRate"):
            raise ValueError("Cooldown-limited PoB timing. Supply use_time for the animation.")
        elapsed, source = 1 / _number(stats["CastRate"], "CastRate", positive=True), "1/CastRate"

    if mode == "burst":
        # A simultaneous dual-wield strike can count as two burst hits. PoB
        # already folds both weapons into TotalDPS and AverageBurstDamage.
        if stats.get("HitSpeed") or damage == 0:
            raise ValueError("Independent hit timing or zero burst damage. Supply use_time.")
        elapsed = damage / _number(
            stats.get("TotalDPS"), "TotalDPS or explicit use_time", positive=True
        )
        source = "AverageBurstDamage/TotalDPS"
        warnings.append("Burst time assumes continuous single-target strikes at PoB's average rate.")
    return _number(elapsed, "action time or explicit use_time", positive=True), source


def read_values(
    row: dict,
    mode: str,
    *,
    use_time: float | None = None,
    cooldown: float | None = None,
    duration: float | None = None,
    secondary: bool = False,
    free: bool = False,
) -> dict:
    """Damage is per completed activation, or per active second in persistent DPS mode."""
    stats = row.get("stats")
    if not isinstance(stats, dict) or row.get("error"):
        raise ValueError("No valid PoB result for rotation.")
    if mode != "utility" and mode not in METRICS and not (secondary and mode == "dot"):
        raise ValueError("Unknown rotation damage mode.")
    warnings = []
    metric = "TotalDotInstance" if mode == "dot" else METRICS.get(mode, "utility")
    damage = 0 if mode == "utility" else _number(stats.get(metric), metric)
    if mode == "burst" and not stats.get("ShowBurst"):
        raise ValueError("PoB did not report a multi-hit burst.")
    if mode == "hit" and stats.get("ShowBurst"):
        warnings.append("Hit counts one attempt only. Use burst for a complete multi-hit action.")
    if mode in ("dps", "dot"):
        if (
            secondary
            and mode == "dps"
            and (
                not stats.get("HitSpeed")
                or stats.get("TriggerOverlaps", 1) > 1
                or stats.get("DpsMultiplier", 1) != 1
                or not math.isclose(
                    damage,
                    _number(stats.get("AverageDamage"), "AverageDamage")
                    * _number(stats["HitSpeed"], "HitSpeed", positive=True),
                    rel_tol=0.001,
                )
            )
        ):
            raise ValueError("Secondary DPS needs a proven single instance. Use hit per event instead.")
        duration = _number(
            stats.get("Duration") if duration is None else duration,
            "persistent duration",
            positive=True,
        )
        warnings.append(
            "Persistent DPS assumes one effect at the selected snapshot rate during contact."
        )
    elif duration not in (None, 0):
        raise ValueError("Only persistent DPS accepts duration.")
    else:
        duration = 0

    # A chance to bypass a cooldown can yield a smaller EffectiveCooldown.
    # Use the guaranteed cooldown for deterministic scheduling.
    native_cd = _number(
        stats.get("Cooldown", stats.get("TrapCooldown", stats.get("EffectiveCooldown", 0))),
        "Cooldown",
    )
    if cooldown is None and stats.get("EffectiveCooldown", native_cd) != native_cd:
        warnings.append("Using Cooldown without probabilistic cooldown bypasses.")
    if secondary:
        elapsed, source = 0, "event"
        if not row.get("triggered"):
            warnings.append("Triggerable only. Verify the enabling source and the actual event.")
        if mode == "dot":
            warnings.append("TotalDotInstance is one ground or damage-over-time effect. Check overlap.")
    else:
        elapsed, source = _timing(stats, mode, damage, use_time, native_cd, warnings)
    result = {
        "time": elapsed,
        "timeSource": source,
        "cooldown": native_cd if cooldown is None else _number(cooldown, "cooldown"),
        "duration": duration,
        "damage": damage,
        "metric": metric,
        "warnings": warnings,
    }
    unsupported = ("ESCost", "RageCost", "LifePercentCost", "ManaPercentCost", "SoulCost", "WardCost")
    extra = [key for key in unsupported if stats.get(key)]
    if extra:
        if secondary:
            raise ValueError("Unsupported secondary costs: " + ", ".join(extra))
        warnings.append(
            "Costs outside flat Life and Mana require separate tracking: " + ", ".join(extra)
        )
    for pool in RESOURCES:
        key = pool.lower()
        cost = payment(stats, pool, 1)
        if secondary and free:
            if (
                stats.get(pool + "Cost") not in (0, None)
                or stats.get(pool + "HasCost")
                or stats.get(pool + "PerSecondCost")
            ):
                raise ValueError("Cannot waive a reported secondary " + pool + " cost.")
            if cost is None:
                warnings.append("No PoB " + pool + " cost field. Assumed free by request.")
                cost = 0
        if secondary and not cost and stats.get(pool + "PerSecondCost"):
            raise ValueError("Cannot infer per-event cost from a continuous rate.")
        if cost is None:
            raise ValueError(f"Missing or invalid upfront {pool} cost.")
        result[key] = cost
        result[key + "Cap"] = _number(stats.get(pool + "Unreserved"), pool + "Unreserved")
        # CalcOffence can derive PerSecondCost from the upfront cost and
        # Speed. Never charge the same activation twice.
        if not cost and stats.get(pool + "PerSecondCost"):
            warnings.append(f"Continuous {pool} cost requires separate tracking.")
        rate = stats.get("Net" + pool + "Regen", stats.get(pool + "RegenRecovery"))
        if not is_number(rate):
            raise ValueError(f"Missing or invalid signed {pool} recovery.")
        if "Net" + pool + "Regen" not in stats:
            warnings.append(f"Using signed {pool}RegenRecovery. Verify any additional degeneration.")
        result[key + "Rate"] = rate
    return result
