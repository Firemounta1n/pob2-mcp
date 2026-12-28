"""Per-scenario constraints shared by standalone calculations and market review."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

ELEMENTS = ("Fire", "Cold", "Lightning", "Chaos")
EXTRA_STATS = ("Mana", "Spirit", "ChaosInoculation", *("Missing" + e + "Resist" for e in ELEMENTS))
METRICS = (
    "Life",
    "EnergyShield",
    "Evasion",
    "Armour",
    "BlockChance",
    "TotalEHP",
    "PhysicalMaximumHitTaken",
    "ChaosMaximumHitTaken",
    "FireMaximumHitTaken",
    "ColdMaximumHitTaken",
    "LightningMaximumHitTaken",
    "FireResistTotal",
    "ColdResistTotal",
    "LightningResistTotal",
    "ChaosResistTotal",
    "Str",
    "Dex",
    "Int",
    "ReqStr",
    "ReqDex",
    "ReqInt",
    "SpiritUnreserved",
    "Spirit",
    "ManaUnreserved",
    "ManaPerSecondCost",
    "CombinedDPS",
    "TotalDPS",
    "AverageDamage",
    "ShockChance",
    "CurrentShock",
    "Speed",
    "HitChance",
)

Resistance = Literal["cap", "ignore"] | Annotated[int, Field(ge=-200, le=200)]
Pool = Literal["auto", "ignore", "required"]


class Rules(BaseModel):
    """Use PoB's own caps unless an explicit exception or numeric minimum is given."""

    model_config = ConfigDict(extra="forbid", strict=True)
    resists: dict[Literal["Fire", "Cold", "Lightning", "Chaos"], Resistance] = Field(
        default_factory=dict
    )
    mana: Pool = "auto"
    spirit: Pool = "auto"
    life: Literal["auto", "one"] = "auto"
    minimums: dict[
        Annotated[str, Field(pattern=r"^[A-Za-z0-9_]{1,64}$")],
        Annotated[float, Field(allow_inf_nan=False)],
    ] = Field(default_factory=dict, max_length=16)


def violations(stats, rules=None, baseline=None):
    """Without rules, preserve the original resource and attribute checks."""
    flags = []
    for key in ("Str", "Dex", "Int"):
        req = "Req" + key
        floor = (
            min(0, baseline[key] - baseline[req])
            if baseline and key in baseline and req in baseline
            else 0
        )
        if stats.get(key, 0) - stats.get(req, 0) < floor or (
            rules and (key not in stats or req not in stats)
        ):
            flags.append(key)
    for pool in ("Mana", "Spirit"):
        mode = getattr(rules, pool.lower(), "auto")
        if mode == "ignore":
            continue
        key = pool + "Unreserved"
        if mode == "required" and stats.get(pool, 0) <= 0:
            flags.append(pool)
        floor = min(0, baseline[key]) if mode == "auto" and baseline and key in baseline else 0
        if stats.get(key, 0) < floor or (rules and key not in stats and stats.get(pool) != 0):
            flags.append(key)
    if rules is None:
        return flags
    if (baseline or {}).get("ChaosInoculation") and not stats.get("ChaosInoculation"):
        flags.append("lost_ChaosInoculation")
    for elem in ELEMENTS:
        target = rules.resists.get(elem, "cap")
        # Report the baseline shortfall. In comparisons preserve an already
        # uncapped chaos total unless the caller explicitly requested a target.
        if (
            elem == "Chaos"
            and elem not in rules.resists
            and baseline
            and not baseline.get("ChaosInoculation")
            and baseline.get("MissingChaosResist", 0) > 0
            and type(baseline.get("ChaosResistTotal")) in (float, int)
        ):
            target = baseline["ChaosResistTotal"]
        if target == "ignore" or (elem == "Chaos" and stats.get("ChaosInoculation") is True):
            continue
        if target == "cap":
            key = "Missing" + elem + "Resist"
            if key not in stats or stats[key] > 0:
                flags.append(key)
        else:
            key = elem + "ResistTotal"
            if key not in stats or stats[key] < target:
                flags.append(key)
    if rules.life == "one" and stats.get("Life") != 1:
        flags.append("expected_one_life")
    for key, floor in rules.minimums.items():
        if type(stats.get(key)) not in (int, float) or stats[key] < floor:
            flags.append(key)
    return list(dict.fromkeys(flags))
