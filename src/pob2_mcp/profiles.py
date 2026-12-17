"""Configuration scenarios for the installed PoB engine. No live edits or account requests."""

import asyncio
import math
from typing import Annotated, Any, Literal

from pydantic import Field, StrictBool, StrictInt, model_validator

from .character import inspect_character, read_cache
from .checks import EXTRA_STATS, Rules, violations
from .files import build_path, publish, sha, verify
from .market import METRICS
from .models import Digest, Index, Name, Operation, Token

Profile = Literal["baseline", "mapping", "boss", "burst"]
Overrides = Annotated[dict[Name, StrictBool | StrictInt], Field(max_length=16)]
Assumptions = dict[Profile, Overrides]
STATS = (
    *METRICS,
    *EXTRA_STATS,
    "FullDPS",
    "TotalDot",
    "PoisonDPS",
    "BleedDPS",
    "IgniteDPS",
    "CritChance",
    "LifeUnreserved",
    "LifeRegen",
    "ManaRegen",
    "LifePerSecondCost",
    "ManaCost",
    "LifeCost",
    "MovementSpeedMod",
    "Rage",
    "MaximumRage",
    "WarcryPower",
    "FrenzyCharges",
    "PowerCharges",
    "EnduranceCharges",
    "RemovableFrenzyCharges",
    "RemovablePowerCharges",
    "RemovableEnduranceCharges",
)


class ProfileSource(Operation):
    """Use a saved name, an inspected character hash or a fresh live token. Positions start at 1."""

    source: Literal["saved", "character", "live"]
    name: Name | None = None
    sha256: Digest | None = None
    token: Token | None = None
    skill: Name | None = None
    group: Index | None = None

    @model_validator(mode="after")
    def check_source(self):
        if (self.name is not None) != (self.source == "saved"):
            raise ValueError("Only saved builds require a name.")
        if (self.token is not None) != (self.source == "live") or (self.token and self.sha256):
            raise ValueError("Live requires a token and no digest. Other sources cannot use tokens.")
        if self.source == "character" and not (self.sha256 and (self.skill or self.group)):
            raise ValueError("Choose a skill or group and the digest from pob_character.")
        return self


def verify_copy(runtime, xml, result, metrics):
    """Read back with the engine, including implicit defaults that XML may omit."""
    verify(xml.encode())
    plans = result["profiles"]
    saved = runtime.worker(
        {
            "name": "Profile check",
            "xml": xml,
            "profiles": {
                "mode": "verify",
                "metrics": metrics,
                "sets": {k: v["id"] for k, v in plans.items()},
            },
        }
    )
    for key in (
        "skill",
        "gem",
        "part",
        "statSet",
        "activeSkill",
        "minionSkill",
        "group",
        "weaponSet",
        "config",
        "skillSet",
        "tree",
        "itemSet",
    ):
        if saved.get("hero", {}).get(key) != result["hero"].get(key):
            raise ValueError("PoB changed the active selection on reload.")
    for key, stats in [("current", result["current"]), *((k, v["stats"]) for k, v in plans.items())]:
        actual = saved.get("reloaded", {}).get(key, {})
        if actual.keys() != stats.keys() or any(
            not math.isclose(v, actual[k], abs_tol=1e-5) for k, v in stats.items()
        ):
            raise ValueError(f"PoB changed the {key} calculation on reload.")


def evaluate(
    runtime,
    build,
    mode,
    *,
    character=False,
    live_export=False,
    assumptions=None,
    rules=None,
    new_name=None,
):
    if mode == "apply":
        if not new_name or not build.sha256 or build.source == "live":
            raise ValueError("Saving a copy requires a saved or character digest and an unused name.")
        target = build_path(new_name, runtime.builds)
        if target.exists():
            raise ValueError("Choose an unused name.")
    metrics = sorted(set(STATS).union(rules.minimums if rules else ()))
    opts = {
        "mode": mode,
        "skill": build.skill,
        "group": build.group,
        "metrics": metrics,
        "assumptions": assumptions,
    }
    if build.source == "saved":
        data = runtime.evaluate(build.name, expected=build.sha256, profiles=opts)
    else:
        if build.source == "live" and live_export:
            export = runtime.live({"mode": "trade_export", "token": build.token})
            source = {"name": "Live", "xml": export["xml"]}
        elif build.source == "character" and character:
            source = inspect_character(runtime, build.sha256, export=True)
        else:
            raise ValueError("Live export requires --live --trade. Cache access requires --character.")
        data = runtime.worker(dict(source, profiles=opts))
        if "error" in data:
            raise ValueError(data["error"])
        data.update(source=build.source)
        if build.sha256:
            data["sha256"] = build.sha256
    data["currentFlags"] = violations(data["current"], rules)
    graph = data["mechanics"]
    for key in ("conditions", "counters", "charges"):
        graph[key] = graph[key] or {}
    for action in graph["skills"]:
        for key in ("consumes", "requires", "blocked"):
            action[key] = action[key] or {}
    for plan in data.get("profiles", {}).values():
        for key in ("settings", "reasons", "setup", "requirements"):
            plan[key] = plan[key] or {}
        plan["flags"] = violations(plan["stats"], rules, data["current"])
        if plan.get("unmet"):
            plan["flags"].append(plan["unmet"])
    if mode == "apply":
        xml = data.pop("xml")
        verify_copy(runtime, xml, data, metrics)
        if build.source == "character":
            read_cache(runtime, build.sha256)
        elif sha(build_path(build.name, runtime.builds).read_bytes()) != build.sha256:
            raise ValueError("Source changed during calculation.")
        data["copy"] = publish(target, xml.encode())
    return data


def register_profiles(server, runtime, read, local, *, character, live_export, copies):
    async def run(build, mode, **kw):
        return await asyncio.to_thread(
            evaluate, runtime, build, mode, character=character, live_export=live_export, **kw
        )

    @server.tool(annotations=read)
    async def pob_config_analyze(build: ProfileSource) -> dict[str, Any]:
        """Inspect the skill, visible fields, conditions, thresholds and mechanic dependencies.
        Check mechanics.skills for producers, costs and weapon sets. A dependent is not a provider.
        """
        return await run(build, "analyze")

    @server.tool(annotations=read)
    async def pob_config_suggest(build: ProfileSource) -> dict[str, Any]:
        """Suggest four scenarios and measure independent nonzero changes from baseline.
        Probes are hypothetical variations, never evidence of uptime. Do not sum their deltas.
        """
        return await run(build, "suggest")

    @server.tool(annotations=read)
    async def pob_config_compare(
        build: ProfileSource, assumptions: Assumptions | None = None, rules: Rules | None = None
    ) -> dict[str, Any]:
        """Compare current and four detached scenarios. Set explicit assumptions by profile
        using adjustable fields or bounded counts from mechanics.charges. Read setup, warnings and unmet.
        Check enemy presets before comparing DPS. Pass rules={} for resource and cap checks.
        """
        return await run(build, "compare", assumptions=assumptions, rules=rules)

    if copies:

        @server.tool(annotations=local)
        async def pob_config_apply(
            build: ProfileSource,
            new_name: Name,
            assumptions: Assumptions | None = None,
            rules: Rules | None = None,
        ) -> dict[str, Any]:
            """On explicit request, verify and save four config sets to a NEW build only.
            Supply a saved name and SHA-256 or a character SHA-256 with skill/group. No live changes.
            """
            return await run(build, "apply", new_name=new_name, assumptions=assumptions, rules=rules)
