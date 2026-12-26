"""Read-only native modifiers for a detached skill or actor."""

import asyncio
from typing import Annotated, Any, Literal

from pydantic import Field, model_validator

from .analysis import Limit, Metrics, Offset, ReportBuild
from .models import Operation
from .optimization import SOURCE_FIELDS, is_number, pin_snapshot

Scope = Literal["player", "skill", "weapon1", "weapon2", "enemy"]
Stat = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_:]{0,95}$")]
Flag = Literal[
    "Attack",
    "Spell",
    "Hit",
    "Dot",
    "Melee",
    "Area",
    "Projectile",
    "Bow",
    "Sword",
    "Axe",
    "Mace",
    "Claw",
    "Dagger",
    "Staff",
    "Wand",
    "Spear",
    "Crossbow",
    "Unarmed",
    "Cast",
    "Weapon",
    "WeaponMelee",
    "WeaponRanged",
    "Weapon1H",
    "Weapon2H",
    "Quarterstaff",
    "Talisman",
    "Flail",
    "Trap",
    "Thorns",
    "Ailment",
    "MeleeHit",
]
# Only scalar stats with known semantics can be injected, never arbitrary mod names,
# template text, conditions or executable values from the client.
NumericStat = Literal[
    "Damage",
    "PhysicalDamage",
    "FireDamage",
    "ColdDamage",
    "LightningDamage",
    "ChaosDamage",
    "ElementalDamage",
    "Speed",
    "CritChance",
    "CritMultiplier",
    "Accuracy",
    "AreaOfEffect",
    "EnemyHeavyStunBuildup",
    "ArmourBreakPerHit",
    "Duration",
    "CooldownRecovery",
    "FirePenetration",
    "ColdPenetration",
    "LightningPenetration",
    "ChaosPenetration",
    "Life",
    "Mana",
    "EnergyShield",
    "Armour",
    "Evasion",
    "LifeRegen",
    "ManaRegen",
    "FireResist",
    "ColdResist",
    "LightningResist",
    "ChaosResist",
    "ElementalResist",
    "FireResistMax",
    "ColdResistMax",
    "LightningResistMax",
    "ChaosResistMax",
    "BlockChance",
    "MovementSpeed",
    "Str",
    "Dex",
    "Int",
    "MaximumRage",
    "RageEffect",
    "FrenzyChargesMax",
    "PowerChargesMax",
    "EnduranceChargesMax",
]


class Probe(Operation):
    """Independent global player bonus. Numeric native PoB units, e.g. Damage INC 10."""

    stat: NumericStat
    kind: Literal["BASE", "INC", "MORE"]
    value: Annotated[float, Field(gt=0, le=500, allow_inf_nan=False)]
    flags: Annotated[list[Flag], Field(max_length=5)] = Field(default_factory=list)

    @model_validator(mode="after")
    def valid(self):
        if len(set(self.flags)) != len(self.flags):
            raise ValueError("Duplicate modifier flags.")
        if self.stat.endswith("ChargesMax") and (
            self.kind != "BASE" or self.value > 10 or self.value % 1
        ):
            raise ValueError("Charge cap probes require 1 to 10 flat charges.")
        return self


def sources(
    runtime,
    build,
    *,
    stat,
    scope,
    query,
    metrics,
    probes,
    measure_nodes,
    limit,
    offset,
    character,
    live_export,
):
    if not stat and (probes or measure_nodes):
        raise ValueError("Select an exact modifier name before probing.")
    if metrics and len(set(metrics)) != len(metrics):
        raise ValueError("Metrics must be distinct.")
    if measure_nodes and limit > 20:
        raise ValueError("Request at most 20 source rows when measuring passives.")
    metrics = metrics or ["TotalDPS", "AverageBurstDamage", "TotalEHP", "Life"]
    setup = build.model_dump(exclude=SOURCE_FIELDS, exclude_none=True)
    setup.update(
        modeName="mod_sources",
        stat=stat,
        scope=scope,
        metrics=metrics,
        query=query or "",
        limit=limit,
        offset=offset,
        measureNodes=measure_nodes,
    )
    if stat is None:
        setup.pop("stat")
    requests = [setup] + [dict(setup, probe=p.model_dump(), measureNodes=False) for p in probes or []]
    snapshot, info = pin_snapshot(runtime, build, character, live_export)
    result = runtime.worker(dict(snapshot, encounter=requests), timeout=90)
    if result.get("error"):
        raise ValueError(result["error"])
    batches = result.get("rows", [])
    if len(batches) != len(requests) or any(row.get("error") for row in batches):
        raise ValueError("Incomplete modifier report.")
    out = batches[0]
    if out.get("combined") == []:
        out["combined"] = {}
    if out.get("stats") == []:
        out["stats"] = {}
    out.update(info, scope=scope, metrics=metrics, probes=[])
    out["assumptions"] = build.model_dump(
        include={"assume_weapons_from", "group_sets", "combat"}, exclude_none=True
    )
    for row, p in zip(batches[1:], probes or [], strict=True):
        if row.get("selection") != out.get("selection"):
            raise ValueError("A probe changed the skill, set or configuration.")
        before = out["stats"]
        after = row["stats"] or {}
        keys = [m for m in metrics if is_number(before.get(m)) and is_number(after.get(m))]
        out["probes"].append(
            {
                "modifier": p.model_dump(),
                "stats": after,
                "delta": {m: after[m] - before[m] for m in keys},
                "percent": {m: 100 * (after[m] / before[m] - 1) for m in keys if before[m] > 0},
                "missing": [m for m in metrics if m not in keys],
                "limits": row["limits"],
                "buildWarnings": row.get("buildWarnings", []),
            }
        )
    if probes:
        out.setdefault("warnings", []).append(
            "Each probe adds one independent global player modifier. Scope only filters the source report. "
            "No equipment, slot legality or price is implied. A zero delta can reflect flags, a cap, "
            "rounding or a modifier that the selected formula does not read."
        )
    return out


def register_mod_sources(server, runtime, read, *, character, live_export):
    @server.tool(annotations=read)
    async def pob_modifier_sources(
        build: ReportBuild,
        stat: Stat | None = "Damage",
        scope: Scope = "skill",
        query: Annotated[str, Field(min_length=1, max_length=96)] | None = None,
        metrics: Metrics | None = None,
        probes: Annotated[list[Probe], Field(min_length=1, max_length=8)] | None = None,
        measure_nodes: bool = False,
        limit: Limit = 20,
        offset: Offset = 0,
    ) -> dict[str, Any]:
        """Trace a native modifier key, its evaluated values, conditions and sources.
        Set stat=null for key discovery. Query filters names there or sources on an exact key.
        Scope selects a player, enemy, skill or weapon modifier context. Metrics and limits
        always describe the player. Probes each add one independent global player bonus on a
        fresh snapshot. measure_nodes estimates removing a contributing whole passive.
        """
        return await asyncio.to_thread(
            sources,
            runtime,
            build,
            character=character,
            live_export=live_export,
            stat=stat,
            scope=scope,
            query=query,
            metrics=metrics,
            probes=probes,
            measure_nodes=measure_nodes,
            limit=limit,
            offset=offset,
        )
