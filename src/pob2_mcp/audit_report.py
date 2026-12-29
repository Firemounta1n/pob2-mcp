"""Derive gaps from observed calls, without accepting user-supplied completion flags."""

import asyncio
from collections import Counter
from time import monotonic
from typing import Annotated, Any, Literal

from mcp.server.fastmcp.exceptions import ToolError
from pydantic import Field

from .analysis import Bundle, Target
from .audit_log import digest, objectives_key, revision, rules_key, selection
from .character import passive_coverage, read_cache
from .checks import Rules
from .equipment import AfterEquipping
from .models import Digest
from .optimization import pin_snapshot
from .reoptimize import Goals

Scope = Literal["free", "upgrade", "compare", "equipment"]
Cursor = Annotated[str, Field(pattern=r"^[a-f0-9]{16}:[0-9]{1,16}$")]
PRIVATE = {
    "metrics",
    "objectivesKey",
    "weaponObjectives",
    "rulesKey",
    "winner",
    "staged",
    "receipts",
    "offersKey",
    "replays",
}


def public_event(e):
    return {
        "seq": e.seq,
        "tool": e.tool,
        "status": e.outcome,
        "issues": list(e.issues),
        "facts": {k: v for k, v in e.facts.items() if k not in PRIVATE},
    }


def check(events, tool, *, reason=None):
    if not events:
        return {"tool": tool, "status": "missing", "issues": [reason] if reason else []}
    return public_event(events[-1])


def weapon_coverage(events, goals, contexts, rule_hash, sets):
    """One native pass supports only one skill per set. Keep split passes visible."""
    wanted = {ctx: [digest(g.metric), rule_hash] for ctx, g in zip(contexts, goals, strict=True)}
    seen = {}
    direct = []
    for event in events:
        if len(event.contexts) != sets:
            continue
        objectives = event.facts.get("weaponObjectives", {})
        valid = {
            ctx for ctx, goal in wanted.items() if objectives.get(ctx) == goal and ctx in event.contexts
        }
        if len(valid) == len(wanted):
            direct.append(event)
        elif event.facts.get("verified"):
            for ctx in valid:
                seen[ctx] = event
    result = check(direct, "pob_optimize_weapon_tree", reason="verify_all_unlocked_sets")
    if (
        not direct
        and len(seen) == len(wanted)
        and len({g.build.weapon_set for g in goals}) < len(goals)
    ):
        result.update(
            status="limited",
            issues=sorted(
                {"separate_weapon_searches_replay_each_goal"}.union(*(e.issues for e in seen.values()))
            ),
            facts={"passes": sorted({e.seq for e in seen.values()}), "sets": sets},
        )
    return result


def coverage(
    events,
    goals,
    rules,
    scope,
    gear=None,
    replay=None,
    rotation_required=False,
    budget=None,
    currency="div",
):
    contexts = [selection(g.build) for g in goals]
    objectives = objectives_key([g.model_dump(exclude_none=True) for g in goals])
    rule_hash = rules_key((rules or Rules()).model_dump())
    checks = {}

    def matches(tool, context=None, staged=None, joint=False):
        for event in events:
            if event.tool != "pob_" + tool or event.equipment != staged:
                continue
            if context and context not in event.contexts:
                continue
            if joint and (
                event.facts.get("objectivesKey", objectives) != objectives
                or tuple(contexts) != event.contexts
            ):
                continue
            if event.facts.get("rulesKey", rule_hash) != rule_hash:
                continue
            yield event

    def add(key, tool, items, reason=None):
        checks[key] = check(list(items), "pob_" + tool, reason=reason)

    for i, (ctx, g) in enumerate(zip(contexts, goals, strict=True), 1):
        add(
            f"context.{i}",
            "context",
            (
                e
                for e in matches("context", ctx)
                if not e.facts.get("metrics") or digest(g.metric) in e.facts["metrics"]
            ),
            "resolve_pinned_goal",
        )
    if scope == "compare":
        return checks
    add("equipment", "analyze_gear", matches("analyze_gear", joint=True))
    if scope == "equipment" and gear:
        add("after.equipment", "analyze_gear", matches("analyze_gear", staged=gear, joint=True))
    if scope == "upgrade":
        choices = [
            e
            for e in matches("optimize_budget", joint=True)
            if e.facts.get("currency") == currency and e.facts.get("budget") == budget
        ]
        add("budget", "optimize_budget", choices)
        if choices:
            candidate = choices[-1].facts
            if candidate.get("marketPartial"):
                checks["budget"]["status"] = "limited"
                checks["budget"]["issues"].append("partial_market")
            if candidate.get("decision") in {"review_upgrade", "free"}:
                if (
                    gear
                    and candidate.get("staged") != gear
                    or replay
                    and candidate.get("winner") != replay
                ):
                    checks["budget"].update(status="limited", issues=["different_finalist"])
                gear = gear or candidate.get("staged")
                replay = replay or candidate.get("winner")
            if candidate.get("decision") == "review_upgrade":
                key = candidate.get("offersKey")
                price = next(
                    (
                        e
                        for e in reversed(events)
                        if e.tool == "pob_trade_recheck"
                        and e.seq > choices[-1].seq
                        and key
                        and key in e.facts.get("receipts", {})
                    ),
                    None,
                )
                add(
                    "availability",
                    "trade_recheck",
                    [price] if price and price.facts["receipts"][key] > monotonic() else [],
                    "need_fresh_exact_package",
                )
            if not candidate.get("decision"):
                checks["budget"]["status"] = "failed"

    if scope != "equipment":
        phases = [("base", None)] + ([("after", gear)] if gear else [])
        for prefix, stamp in phases:

            def group(name, stamp=stamp):
                return matches(name, staged=stamp, joint=True)

            def key(name, prefix=prefix):
                return prefix + "." + name

            if stamp:
                add(key("equipment"), "analyze_gear", group("analyze_gear"))
            inventory = checks[key("equipment") if stamp else "equipment"].get("facts", {})
            if inventory.get("amulet"):
                for ix, ctx in enumerate(contexts, 1):
                    add(
                        key(f"anoint.{ix}"),
                        "anoints",
                        (
                            e
                            for e in matches("anoints", ctx, stamp)
                            if e.facts.get("metrics") == [digest(goals[ix - 1].metric)]
                        ),
                    )
            for slot, n, ws in inventory.get("sockets", []):
                for ix, (ctx, g) in enumerate(zip(contexts, goals, strict=True), 1):
                    if ws and ws != (g.build.assume_weapons_from or g.build.weapon_set):
                        continue
                    for socket in range(1, n + 1):
                        add(
                            key(f"rune.{slot}.{socket}.{ix}"),
                            "runes",
                            (
                                e
                                for e in matches("runes", ctx, stamp)
                                if e.facts.get("slot") == slot
                                and e.facts.get("socket") == socket
                                and e.facts.get("metrics", [None])[0] == digest(g.metric)
                            ),
                        )
            add(key("jewels"), "optimize_jewels", group("optimize_jewels"))
            add(key("socket_paths"), "optimize_socket_paths", group("optimize_socket_paths"))
            add(
                key("common_tree"),
                "optimize_tree",
                (
                    e
                    for e in group("optimize_tree")
                    if not e.facts.get("metrics")
                    or e.facts["metrics"] == [digest(g.metric) for g in goals]
                ),
            )
            sets = max(
                [g.build.weapon_set or 1 for g in goals]
                + [
                    e.facts.get("sets") or 0
                    for e in matches("weapon_sets", staged=stamp)
                    if set(contexts).intersection(e.contexts)
                ]
            )
            if sets > 1:
                checks[key("weapon_tree")] = weapon_coverage(
                    matches("optimize_weapon_tree", staged=stamp), goals, contexts, rule_hash, sets
                )
            for i, (ctx, g) in enumerate(zip(contexts, goals, strict=True), 1):

                def single(name, ctx=ctx, stamp=stamp):
                    return matches(name, ctx, stamp)

                for label, tool in (
                    ("sets", "weapon_sets"),
                    ("links", "optimize_links"),
                    ("full_dps", "full_dps"),
                ):
                    add(
                        key(f"{label}.{i}"),
                        tool,
                        (
                            e
                            for e in single(tool)
                            if tool != "optimize_links"
                            or not e.facts.get("metrics")
                            or digest(g.metric) == e.facts["metrics"][0]
                        ),
                    )
                for mode in ("allocate", "refund"):
                    add(
                        key(f"{mode}.{i}"),
                        "power_report",
                        (
                            e
                            for e in single("power_report")
                            if e.facts.get("refund") == (mode == "refund")
                            and (
                                not e.facts.get("metrics") or digest(g.metric) == e.facts["metrics"][0]
                            )
                        ),
                    )
                probes = [
                    e
                    for e in single("test_changes")
                    if e.facts.get("gemProbes") and digest(g.metric) in e.facts.get("metrics", [])
                ]
                label = key(f"active_gems.{i}")
                add(label, "test_changes", probes, "test_level_quality_and_both")
                # Only a native result for this exact setup can establish that
                # group[1] isn't editable. Support coverage remains independent.
                links = checks[key(f"links.{i}")]
                grant = links.get("facts", {}).get("activeGrant")
                if grant and not probes:
                    checks[label] = {
                        "seq": links["seq"],
                        "tool": "pob_optimize_links",
                        "status": "checked",
                        "issues": [],
                        "facts": {"activeGrant": grant, "levelQualityApplicable": False},
                    }
                elif probes:
                    observed = set().union(*(e.facts["gemProbes"] for e in probes))
                    checks[label]["facts"]["gemProbes"] = sorted(observed)
                    checks[label]["facts"]["activeGem"] = len(observed) == 3
                    if len(observed) != 3:
                        checks[label].update(status="limited", issues=["test_level_quality_and_both"])
            if rotation_required:
                add(
                    key("rotation"),
                    "simulate_rotation",
                    (
                        e
                        for e in matches("simulate_rotation", staged=stamp)
                        if set(contexts).intersection(e.contexts)
                    ),
                    "supply_timing_and_actions",
                )
    if gear or replay:
        for i, (ctx, g) in enumerate(zip(contexts, goals, strict=True), 1):
            for label, expected in (("gear_only", gear), ("final", replay)):
                if not expected:
                    continue
                add(
                    f"replay.{label}.{i}",
                    "test_changes",
                    (
                        e
                        for e in matches("test_changes", ctx)
                        if expected in e.facts.get("replays", [])
                        and digest(g.metric) in e.facts.get("metrics", [])
                    ),
                    "replay_exact_variant_on_original",
                )
    return checks


def register_audit(server, runtime, read, *, character, live_export):
    @server.tool(annotations=read)
    async def pob_audit(
        goals: Goals,
        scope: Scope = "free",
        rules: Rules | None = None,
        reference: Target | None = None,
        after_equipping: AfterEquipping | None = None,
        character_sha256: Digest | None = None,
        final_changes: Bundle | None = None,
        rotation_required: bool = False,
        since: Cursor | None = None,
        include_log: bool = False,
        budget: Annotated[float, Field(gt=0, allow_inf_nan=False)] | None = None,
        currency: Literal["div", "ex", "c"] = "div",
    ) -> dict[str, Any]:
        """Check evidence automatically collected by this server. Pass pinned pob_context goals.
        Compare requires a reference and runs all seven native sections on the first goal.
        Upgrade needs the actual budget. Supply final_changes to require exact replay for every goal.
        Start with the audit cursor from pob_status. No searches, edits, saves or self-certified steps."""
        if (scope == "upgrade") != (budget is not None):
            raise ValueError("Supply the budget only for upgrade scope.")
        if scope == "compare" and (after_equipping or final_changes):
            raise ValueError(
                "For a staged or final proposal supply free or upgrade scope and reference."
            )
        if any(not g.build.group for g in goals) or len({revision(g.build) for g in goals}) != 1:
            raise ValueError("Use pinned groups from one revision.")
        if len({selection(g.build) for g in goals}) != len(goals):
            raise ValueError("Supply distinct goal contexts.")
        first = goals[0]
        source = revision(first.build)
        journal = server.journal
        journal.read(source, since)
        snapshot, info = await asyncio.to_thread(
            pin_snapshot, runtime, first.build, character, live_export
        )
        if first.build.source == "character":
            if character_sha256 and first.build.sha256 != character_sha256:
                raise ValueError("Cache identity differs from the selected character.")
            character_sha256 = first.build.sha256
        if character_sha256:
            if not character:
                raise ValueError("Character comparison requires --character.")
            ch, _, _ = await asyncio.to_thread(read_cache, runtime, character_sha256)
            loaded = await asyncio.to_thread(runtime.worker, snapshot)
            info["importCoverage"] = passive_coverage(ch, snapshot["xml"], loaded.get("passives", []))
            await asyncio.to_thread(read_cache, runtime, character_sha256)
        comparison = None
        if reference:
            try:
                _, comparison = await server.call_tool(
                    "pob_compare_builds",
                    {
                        "build": first.build.model_dump(exclude_none=True),
                        "target": reference.model_dump(exclude_none=True),
                        "metric": first.metric,
                        "section": "all",
                        "limit": 3,
                    },
                )
            except ToolError:
                comparison = {
                    "complete": False,
                    "errors": {"reference": "invalid_or_unavailable_reference"},
                }
        events, evicted = journal.read(source, since)
        gear = (
            digest([x.model_dump(exclude_none=True) for x in after_equipping])
            if after_equipping
            else None
        )
        replay = (
            digest([x.model_dump(exclude_none=True) for x in final_changes]) if final_changes else None
        )
        checks = coverage(
            events, goals, rules, scope, gear, replay, rotation_required, budget, currency
        )
        if character_sha256:
            imported = info["importCoverage"]["status"]
            checks["import"] = {
                "tool": "pob_character",
                "status": "checked" if imported == "checked" else "limited",
                "issues": [] if imported == "checked" else ["reconcile_imported_passives"],
            }
        if reference or scope == "compare":
            checks["compare"] = {
                "tool": "pob_compare_builds",
                "status": (
                    "missing"
                    if comparison is None
                    else "checked"
                    if comparison["complete"]
                    else "failed"
                ),
                "issues": ["reference_required"]
                if comparison is None
                else list(comparison.get("errors", {})),
            }
        counts = Counter(c["status"] for c in checks.values())
        alerts = []
        if evicted:
            alerts.append("older_events_evicted")
        if journal.errors:
            alerts.append("collection_error")
        if comparison and comparison.get("requiresReview"):
            alerts.append("inspect_config_and_unscored_differences")
        result = {
            **info,
            "scope": scope,
            "audit": journal.status(),
            "checks": checks,
            "counts": dict(counts),
            "gaps": [key for key, check in checks.items() if check["status"] != "checked"],
            "alerts": alerts,
            "reference": comparison,
            "complete": counts["checked"] == len(checks) and not alerts,
            "interpretation": "Evidence for these checks and this revision only. A bounded search is not "
            "a global optimum. Review conditional mechanics, ownership, costs and unscored differences.",
        }
        if include_log:
            result["events"] = [public_event(e) for e in events[-64:]]
            result["olderEvents"] = max(0, len(events) - 64)
        return result
