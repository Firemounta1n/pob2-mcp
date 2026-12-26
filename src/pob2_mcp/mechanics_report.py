"""Choose a measurement for one resolved MAIN effect without assuming event rates or uptime."""

from .encounter import RESOURCES, payment
from .optimization import is_number

DOT = ("TotalDotInstance", "TotalDot", "PoisonDPS", "BleedDPS", "IgniteDPS")
DAMAGE = (
    "AverageDamage",
    "AverageBurstDamage",
    "AverageBurstHits",
    "TotalDPS",
    "CombinedDPS",
    "FullDPS",
    "FullDotDPS",
    *DOT,
)
TIMING = (
    "Time",
    "Speed",
    "HitSpeed",
    "Duration",
    "Cooldown",
    "EffectiveCooldown",
    "TrapCooldown",
    "SkillTriggerRate",
    "TriggerRateCap",
    "Repeats",
)
OTHER_COSTS = ("ESCost", "RageCost", "LifePercentCost", "ManaPercentCost", "SoulCost", "WardCost")


def _numbers(stats, keys):
    return {key: stats[key] for key in keys if is_number(stats.get(key))}


def _resources(stats, warnings):
    other = _numbers(stats, OTHER_COSTS)
    if any(other.values()):
        warnings.append("Track costs outside flat Life and Mana separately.")
    result = {"other": {k: v for k, v in other.items() if v}}
    for pool in RESOURCES:
        source = next(
            (k for k in ("Net" + pool + "Regen", pool + "RegenRecovery") if is_number(stats.get(k))),
            None,
        )
        cost = payment(stats, pool, 1)
        per_second = stats.get(pool + "PerSecondCost")
        cap = stats.get(pool + "Unreserved")
        result[pool] = {
            "upfront": cost,
            "unreserved": cap if is_number(cap) else None,
            "perSecondCost": per_second if is_number(per_second) else None,
            "recovery": stats[source] if source else None,
            "recoverySource": source,
        }
        if cost is None:
            warnings.append(f"Unknown upfront {pool} cost. Verify before treating a use as free.")
        elif is_number(cap) and cost > cap:
            warnings.append(f"Upfront {pool} cost exceeds the unreserved pool.")
        if is_number(per_second) and per_second > 0:
            warnings.append(f"Check {pool} cost timing before adding a rate to upfront payments.")
    warnings.append("Verify sustain over the actual sequence with starting pools and measured gains.")
    return result


def _recommend(traits, damage, timing, warnings):
    def choice(tool, metric=None, mode=None, secondary=False):
        return {"tool": tool, "metric": metric, "mode": mode, "secondary": secondary}

    full = damage.get("FullDPS", 0) > 0
    if full and damage.get("TotalDPS") == 0:
        warnings.append("Verify included groups in FullDPS before ranking this zero-TotalDPS effect.")
        return choice("pob_full_dps", "FullDPS")
    if traits.get("proxy") or traits.get("minion"):
        return choice("pob_full_dps", "FullDPS" if full else None)
    if not traits.get("available"):
        return choice("pob_weapon_sets")

    triggered = traits.get("triggered", False)
    # A single dual-wield strike can already account for both native burst hits.
    simultaneous = traits.get("simultaneousHits", 1)
    series = traits.get("showBurst") and damage.get("AverageBurstHits", 0) > simultaneous
    persistent = timing.get("Duration", 0) > 0 and (
        traits.get("sustained") or (not series and timing.get("HitSpeed", 0) > 0)
    )
    if not triggered and persistent and damage.get("TotalDPS", 0) > 0:
        warnings.append("Verify uptime, target contact and refresh timing before using sustained DPS.")
        return choice("pob_simulate_rotation", "TotalDPS", "dps")
    if series and not triggered and damage.get("AverageBurstDamage", 0) > 0:
        warnings.append("Use complete bursts and check strike timing. Simultaneous hits are included.")
        return choice("pob_simulate_rotation", "AverageBurstDamage", "burst")
    if damage.get("AverageDamage", 0) > 0:
        return choice("pob_simulate_rotation", "AverageDamage", "hit", triggered)
    if triggered and damage.get("TotalDotInstance", 0) > 0:
        warnings.append("Confirm duration, contact and instance overlap for this secondary effect.")
        return choice("pob_simulate_rotation", "TotalDotInstance", "dot", True)
    dot = next((k for k in DOT if damage.get(k, 0) > 0), None)
    if dot:
        return choice("pob_breakdown", dot)
    if damage.get("TotalDPS", 0) > 0 and not triggered:
        warnings.append("Provide active seconds on target and count paid uses separately.")
        return choice("pob_encounter", "TotalDPS", "dps")
    if full:
        return choice("pob_full_dps", "FullDPS")
    warnings.append("Check the selected effect, stat set and part before assigning a damage metric.")
    return choice("pob_breakdown")


def summarize_mechanics(data):
    """Keep scalar evidence independent of the caller's short list of requested metrics."""
    raw = data.get("mechanics") or {}
    traits = raw.get("traits") or {}
    stats = data.get("stats") or {}
    damage, timing = _numbers(stats, DAMAGE), _numbers(stats, TIMING)
    warnings = []
    if not traits.get("available"):
        warnings.append("Verify the selected group and weapon set before using this effect.")
    if traits.get("proxy") or traits.get("minion"):
        warnings.append("Check actor counts and uptime. Player rotations exclude proxies and minions.")
    if traits.get("trap"):
        warnings.append("Verify trap placement, arming and actual activations separately.")
    if traits.get("triggered"):
        warnings.append("Verify the trigger event. Never apply the trigger rate twice.")
        if timing.get("SkillTriggerRate") == 0:
            warnings.append("PoB reports zero trigger rate. Verify a source before counting events.")
    elif traits.get("triggerable"):
        warnings.append("Triggerable alone does not establish a secondary activation.")
    if any(damage.get(k, 0) > 0 for k in DOT):
        warnings.append("Check DoT duration, stacking and overlap before combining damage components.")
    facts = raw.get("facts") or {}
    if facts:
        warnings.append("Verify pre-use resources and gain conditions before repeating the action.")
    return {
        "traits": traits,
        "effects": raw.get("effects") or [],
        "facts": facts,
        "damage": damage,
        "timing": timing,
        "resources": _resources(stats, warnings),
        "recommendation": _recommend(traits, damage, timing, warnings),
        "warnings": warnings,
    }
