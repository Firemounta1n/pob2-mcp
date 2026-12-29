"""One bounded, detached follow-up pass. Explicit actions only, no market or editor writes."""

import asyncio
from typing import Annotated, Any, Literal

from mcp.server.fastmcp.exceptions import ToolError
from pydantic import Field

from .analysis import GemNames, SupportIndex
from .audit_checks import check_report
from .audit_log import digest, revision, selection
from .checks import Rules
from .equipment import AfterEquipping, stage_equipment
from .gear_inventory import audit_inventory
from .gear_positions import worn
from .models import Digest, Index, Operation
from .optimization import Goal, pin_snapshot
from .purchases import Scenario
from .rotation_inputs import Ability, Key, Pool, Script, Seconds, Trigger
from .tree_search import Points
from .weapon_tree import WeaponGoal

Goals = Annotated[list[Scenario], Field(min_length=1, max_length=3)]
Area = Literal["sets", "gems", "tree", "jewels", "equipment", "timing"]


class LinkPool(Operation):
    """Override the search for a particular skill group. Ownership is a separate check."""

    candidates: GemNames | None = None
    sockets: Annotated[list[SupportIndex], Field(min_length=1, max_length=5)] | None = None
    exclude: GemNames | None = None


class Timing(Operation):
    seconds: Seconds
    actions: Annotated[dict[Key, Ability], Field(min_length=1, max_length=12)]
    rotations: Annotated[list[Script], Field(min_length=1, max_length=4)]
    pools: Annotated[dict[Key, Pool], Field(max_length=12)] | None = None
    triggers: Annotated[dict[Key, Trigger], Field(max_length=12)] | None = None
    swap_seconds: Annotated[float, Field(ge=0, le=10, allow_inf_nan=False)] = 0


class SecondPass(Operation):
    """Actions, candidates and passive allowances must be known, never inferred from DPS."""

    areas: Annotated[list[Area], Field(min_length=1, max_length=6)] | None = None
    points: Points = 0
    max_refund: Points = 2
    protect: Annotated[list[Index], Field(max_length=128)] | None = None
    weapon_goals: Annotated[list[WeaponGoal], Field(min_length=2, max_length=3)] | None = None
    links: (
        Annotated[
            dict[Annotated[str, Field(pattern=r"^[1-9][0-9]{0,3}$")], LinkPool], Field(max_length=3)
        ]
        | None
    ) = None
    max_trials: Annotated[int, Field(ge=1, le=3000)] = 3000
    rotation: Timing | None = None
    offset: Annotated[int, Field(ge=0, le=255)] = 0
    expected_plan_id: Digest | None = None
    max_steps: Annotated[int, Field(ge=1, le=64)] = 64


def settings(goals, options):
    builds = [g.build for g in goals]
    other = [g.build for g in options.weapon_goals or []]
    if options.rotation:
        other.extend(a.build for a in options.rotation.actions.values())
        if not any(
            selection(b) in {selection(x) for x in builds}
            for b in [a.build for a in options.rotation.actions.values()]
        ):
            raise ValueError("The rotation must include a selected goal.")
    if len({revision(b) for b in builds + other}) != 1 or any(not b.group for b in builds + other):
        raise ValueError("Use pinned groups from one revision for all goals, weapons and timing.")
    if len(set(map(selection, builds))) != len(builds):
        raise ValueError("Use distinct context selections for different goals.")
    if set(options.links or {}) - {str(b.group) for b in builds}:
        raise ValueError("Link pool does not match a selected group.")
    if options.areas and len(set(options.areas)) != len(options.areas):
        raise ValueError("Use each area once.")


def gem_probes(skills, group):
    """Local sensitivity controls, including for corrupted gems. No ownership claim."""
    row = next((x for x in skills if x.get("group") == group), None)
    if not row or not row.get("enabled") or not row.get("gems") or row.get("activeGrant"):
        return []
    gem = row["gems"][0]
    level, quality = gem.get("level"), gem.get("quality")
    if (
        not gem.get("enabled")
        or not gem.get("name")
        or type(level) is not int
        or type(quality) is not int
    ):
        return []
    op = {"op": "skill", "group": group, "gem": 1}
    # Vary the stored base fields, never overwrite a +1 corruption or model a level-41 gem.
    level = level - 1 if level >= 20 else level + 1
    quality = 0 if quality >= 20 else 20
    return [
        [dict(op, level=level)],
        [dict(op, quality=quality)],
        [dict(op, level=level, quality=quality)],
    ]


def weapon_passes(goals, supplied):
    """Keep the other sets fixed when multiple requested skills share a set."""
    available = {}
    for goal in goals:
        if goal.build.weapon_set:
            available.setdefault(goal.build.weapon_set, goal)
    if supplied:
        base = list(supplied)
    else:
        base = [available[i] for i in sorted(available)]
    if len(base) < 2 or [g.build.weapon_set for g in base] != list(range(1, len(base) + 1)):
        return []
    result = [base]
    for goal in goals:
        mode = goal.build.weapon_set
        if mode and mode <= len(base) and selection(base[mode - 1].build) != selection(goal.build):
            result.append([*base[: mode - 1], goal, *base[mode:]])
    return result


def job_plan(goals, rules, gear, opts, inventory, skills=()):
    """A fixed allowlist. No tool name, price query, code or arbitrary options from the client."""
    jobs = []
    omitted = []
    applicable = set(opts.areas or ("sets", "gems", "tree", "jewels", "equipment", "timing"))
    full = [g.model_dump(exclude_none=True) for g in goals]
    plain = [
        Goal(build=g.build, metric=g.metric, weight=g.weight).model_dump(exclude_none=True)
        for g in goals
    ]
    raw = [x.model_dump(exclude_none=True) for x in gear or []]
    flags = rules.model_dump()

    def add(area, tool, params):
        if area in applicable:
            jobs.append((area, "pob_" + tool, params))

    for ix, g in enumerate(goals):
        b = plain[ix]["build"]
        metric = list(dict.fromkeys([g.metric, "TotalEHP", "PhysicalMaximumHitTaken", "Life"]))
        if gear:
            jobs.append(
                (
                    "control",
                    "pob_test_changes",
                    {"build": b, "metrics": metric, "variants": [raw], "rules": flags},
                )
            )
        add("sets", "weapon_sets", {"build": b})
        add(
            "sets",
            "full_dps",
            dict(build=b, **({} if g.build.full_dps_groups else {"groups": [g.build.group]})),
        )
        pool = (opts.links or {}).get(str(g.build.group), LinkPool())
        if "gems" in applicable:
            variants = gem_probes(skills, g.build.group)
            if variants:
                add(
                    "gems",
                    "test_changes",
                    {"build": b, "metrics": metric, "variants": variants, "rules": flags},
                )
            elif not any(
                row.get("group") == g.build.group and row.get("activeGrant") for row in skills
            ):
                omitted.append(f"inspect_active_gem_{ix + 1}")
        add(
            "gems",
            "optimize_links",
            dict(
                build=b,
                metrics=metric,
                limit=3,
                max_trials=opts.max_trials,
                **pool.model_dump(exclude_none=True),
            ),
        )
        for mode in ("allocated", "unallocated"):
            add(
                "tree",
                "power_report",
                {"build": b, "metrics": metric, "mode": mode, "scope": "active", "limit": 4},
            )
    point_args = {"points": opts.points, "max_refund": opts.max_refund, "protect": opts.protect}
    add("tree", "optimize_tree", dict(**plain[0], additional=plain[1:], rules=flags, **point_args))
    if "tree" in applicable:
        passes = weapon_passes([WeaponGoal(**g) for g in full], opts.weapon_goals)
        for weapon in passes:
            add(
                "tree",
                "optimize_weapon_tree",
                dict(
                    goals=[
                        dict(g.model_dump(exclude_none=True), rules=(g.rules or rules).model_dump())
                        for g in weapon
                    ],
                    **point_args,
                ),
            )
        if (not passes and any(g.build.weapon_set != 1 for g in goals)) or (
            passes and any(not g.build.weapon_set or g.build.weapon_set > len(passes[0]) for g in goals)
        ):
            omitted.append("supply_ordered_weapon_goals")
    add("jewels", "optimize_jewels", {"goals": full, "rules": flags, "budget": 0})
    add("jewels", "optimize_socket_paths", dict(goals=full, rules=flags, budget=0, **point_args))
    if "equipment" in applicable:
        add(
            "equipment",
            "analyze_gear",
            {"goals": full, "rules": flags, "stage": "affixes", "summary_only": True},
        )
        for row in inventory["slots"]:
            if row["state"] != "equipped":
                continue
            if row["slot"] == "Amulet":
                for g in plain:
                    add(
                        "equipment", "anoints", {"build": g["build"], "metric": g["metric"], "limit": 3}
                    )
            if gear and not row.get("staged"):
                continue
            n = (row.get("sockets") or []).count("S")
            for ix in range(1, n + 1):
                for g in plain:
                    if row.get("weaponSet") and row["weaponSet"] != g["build"].get(
                        "assume_weapons_from", g["build"].get("weapon_set", 1)
                    ):
                        continue
                    add(
                        "equipment",
                        "runes",
                        {
                            "build": g["build"],
                            "slot": row["slot"],
                            "socket": ix,
                            "kind": "all",
                            "metrics": [g["metric"]],
                            "limit": 3,
                        },
                    )
    if "timing" in applicable:
        if opts.rotation:
            add("timing", "simulate_rotation", opts.rotation.model_dump(exclude_none=True))
        else:
            omitted.append("rotation_inputs_required")
    if len(jobs) > 256:
        raise ValueError("Over 256 checks. Run subsets via areas or separate goal groups.")
    if not jobs:
        raise ValueError("No jobs. Supply the rotation or choose another area.")
    return jobs, omitted


def concise(name, out):
    """Report scoped leaders only. Retain the joint controls for any downstream replay."""
    rows = out.get("rows") or []
    if name == "pob_test_changes":
        return [
            {
                k: r[k]
                for k in (
                    "stats",
                    "delta",
                    "flags",
                    "issues",
                    "unparsed",
                    "unresolvedAugments",
                    "missing",
                    "index",
                )
                if k in r
            }
            for r in rows[:4]
        ]
    if name == "pob_analyze_gear":
        return {
            "free": out.get("bestFree"),
            "coverage": {
                k: out.get("coverage", {}).get(k) for k in ("eligible", "measured", "incompleteSlots")
            },
        }
    if name == "pob_weapon_sets":
        return {"pointBudget": out.get("pointBudget")}
    keys = (
        "id",
        "name",
        "nodeId",
        "cost",
        "percent",
        "delta",
        "deltaPercent",
        "changes",
        "allocated",
        "refunded",
        "plan",
        "supports",
        "scorePercent",
        "damage",
        "averageDps",
        "stats",
        "gainPercent",
        "assignment",
        "flags",
        "distance",
        "skill",
        "count",
        "node",
        "keys",
        "variant",
        "key",
    )
    return [{k: r[k] for k in keys if k in r} for r in rows[:2] if isinstance(r, dict)]


async def run_pass(server, runtime, goals, rules, gear, options, character, live_export):
    opts = options or SecondPass()
    settings(goals, opts)
    snapshot, info = await asyncio.to_thread(
        pin_snapshot, runtime, goals[0].build, character, live_export
    )
    stage = stage_equipment(snapshot, [g.build for g in goals], gear)
    stamp = stage.get("afterEquipping", {}).get("equipmentSha256")
    inventory = {"slots": []}
    if not opts.areas or "equipment" in opts.areas:
        texts = worn(snapshot["xml"], gear)
        inventory = await asyncio.to_thread(
            audit_inventory,
            snapshot["xml"],
            runtime.home,
            staged={i.slot: texts[i.slot] for i in gear or []},
        )
    skills = []
    if not opts.areas or "gems" in opts.areas:
        # Inspect the actual detached groups. A granted skill can shift XML positions.
        original = await asyncio.to_thread(
            runtime.worker, {"name": snapshot["name"], "xml": snapshot["xml"]}
        )
        skills = original.get("skills", [])
    jobs, omitted = job_plan(goals, rules or Rules(), gear, opts, inventory, skills)
    plan_id = digest([info, stamp, jobs, omitted])
    if opts.expected_plan_id and opts.expected_plan_id != plan_id:
        raise ValueError("Follow-up plan changed. Restart at offset 0 with matching inputs.")
    if opts.offset >= len(jobs):
        raise ValueError("Offset is outside the current plan.")
    end = min(len(jobs), opts.offset + opts.max_steps)
    reports = []
    for number, (area, name, job) in enumerate(jobs[opts.offset : end], opts.offset):
        args = {k: v for k, v in job.items() if v is not None}
        if gear and area != "control":
            args["after_equipping"] = snapshot["afterEquipment"]
        result = {"step": number, "area": area, "tool": name}
        for key in ("slot", "socket", "mode"):
            if key in args:
                result[key] = args[key]
        if "build" in args:
            result["group"] = args["build"]["group"]
        if area == "gems" and name == "pob_test_changes":
            result["sensitivityOnly"] = args["variants"]
        try:
            _, out = await server.call_tool(name, args)
        except ToolError as exc:
            code = str(exc).rsplit(": ", 1)[-1]
            if code not in {
                "unparsed_mods",
                "unverified_limited_augment",
                "augmentLimitWarning",
                "jewelLimitWarning",
                "socketLimitWarning",
                "lost_equipment",
                "equipment_changed_group_layout",
                "unplanned_item_loss",
                "lost_trade_group",
                "item_level_requirement",
                "inactive_slot",
                "invalid_equipment_slot",
                "bad_item",
            }:
                code = "rerun_tool_for_details"
            reports.append(dict(result, status="failed", issues=[code]))
            continue
        if out.get("afterEquipping", {}).get("equipmentSha256") != (
            None if area == "control" else stamp
        ):
            raise ValueError("Equipment changed during follow-up. Discard these results.")
        if out.get("snapshotSha256", info["snapshotSha256"]) != info["snapshotSha256"]:
            raise ValueError("Source changed during follow-up. Refresh contexts.")
        issues, facts = check_report(name, args, out)
        reports.append(
            dict(
                result,
                status="limited" if issues else "checked",
                issues=list(issues),
                facts=facts,
                preview=concise(name, out),
            )
        )
    _, final = await asyncio.to_thread(pin_snapshot, runtime, goals[0].build, character, live_export)
    if final != info:
        raise ValueError("Source changed during follow-up. Refresh contexts.")
    return {
        **info,
        **stage,
        "planId": plan_id,
        "offset": opts.offset,
        "total": len(jobs),
        "nextOffset": end if end < len(jobs) else None,
        "reports": reports,
        "omitted": omitted,
        "complete": not (omitted or opts.offset or end < len(jobs))
        and all(r["status"] == "checked" for r in reports),
        "submitted": False,
        "interpretation": "Individual hypotheses only. Check ownership and costs. Replay the combined "
        "changes on each original goal. Never add scores, buy automatically or assume uptime.",
    }


def register_reoptimize(server, runtime, read, *, character, live_export):
    @server.tool(annotations=read)
    async def pob_reoptimize(
        goals: Goals,
        after_equipping: AfterEquipping | None = None,
        rules: Rules | None = None,
        options: SecondPass | None = None,
    ) -> dict[str, Any]:
        """Run a bounded read-only pass on owned gear or repeat it with a single hypothetical loadout.
        All selected checks run automatically. Supply equal context and a rotation if known.
        Use options.areas or max_steps and offset for long passes. Compare planId before combining
        pages. No purchases, edits, raw RPC forwarding or new market requests."""
        return await run_pass(
            server, runtime, goals, rules, after_equipping, options, character, live_export
        )
