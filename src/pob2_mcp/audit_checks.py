"""Small non-identifying coverage facts, never scores guessed from tool presence."""

import re

from .optimization import is_number

_SLOT = re.compile(
    r"(?:Weapon [12](?: Set [23]| Swap)?|Helmet|Body Armour|Gloves|Boots|Amulet|"
    r"Ring [123]|Belt|Charm [1-6]|Flask [12]|Quiver|Relic|Arm [12]|Leg [12]|Prospero's Coin [12])\Z"
)


def slots(values):
    return [s if isinstance(s, str) and _SLOT.fullmatch(s) else "other" for s in values][:40]


def common_checks(out, facts, issues):
    for key in ("total", "checked", "verified", "screened", "planned", "evaluated", "skipped"):
        if is_number(out.get(key)):
            facts[key] = out[key]
    if out.get("truncated"):
        issues.append("truncated")
    if out.get("partialSearch") or out.get("exhaustive") is False:
        facts["bounded"] = True
    if out.get("flags"):
        issues.append("constraints")
    if out.get("missing"):
        issues.append("missing_metrics")
    if out.get("unparsed") or out.get("unknownCount"):
        issues.append("unparsed_mods")
    points = out.get("pointBudget") or out.get("budget") or {}
    if isinstance(points, dict) and is_number(points.get("free")):
        facts["sets"] = points.get("unlockedSets", 0)
        facts["freePoints"] = points["free"]
        if points["free"] < 0:
            issues.append("point_budget")
    if any(
        row.get("unparsedSocketMods") or row.get("unparsed")
        for row in out.get("rows") or []
        if isinstance(row, dict)
    ):
        issues.append("unparsed_mods")
    if out.get("decision") in {"incomplete", "manual_review", "replay_only"}:
        issues.append("incomplete_decision")


def gear_checks(args, out, facts, issues):
    coverage = out.get("coverage") or {}
    stage = out.get("stage", args.get("stage", "searches"))
    facts["stage"] = stage if stage in ("inventory", "owned", "affixes", "searches") else "unknown"
    if args.get("slots"):
        issues.append("restricted_slots")
    if not coverage.get("slots"):
        issues.append("missing_coverage")
    if stage not in ("searches", "affixes"):
        issues.append("no_affix_analysis")
    for key in ("eligible", "measured", "directions"):
        if is_number(coverage.get(key)):
            facts[key] = coverage[key]
    incomplete = list(coverage.get("incompleteSlots") or [])
    facts["sockets"] = []
    facts["amulet"] = False
    for row in (out.get("inventory") or {}).get("slots", []):
        if row.get("state") != "equipped":
            continue
        if row["slot"] == "Amulet":
            facts["amulet"] = True
        if not args.get("after_equipping") or row.get("staged"):
            count = (row.get("sockets") or []).count("S")
            if count:
                facts["sockets"].append([slots([row["slot"]])[0], count, row.get("weaponSet")])
    unparsed = []
    for row in coverage.get("slots") or []:
        if row.get("state") == "empty":
            continue
        gaps = set(row.get("gaps") or [])
        if not args.get("budget") and "no_budget" in gaps:
            gaps.discard("no_budget")
            if not gaps and row["slot"] in incomplete:
                incomplete.remove(row["slot"])
        if (gaps or row.get("requested") is False) and row["slot"] not in incomplete:
            incomplete.append(row["slot"])
        if any("unparsed" in gap for gap in row.get("gaps") or []):
            unparsed.append(row["slot"])
    for row in (out.get("inventory") or {}).get("slots", []):
        if row.get("unparsed") and row["slot"] not in unparsed:
            unparsed.append(row["slot"])
    if incomplete:
        issues.append("incomplete_slots")
        facts["incompleteSlots"] = slots(incomplete)
    if unparsed:
        issues.append("unparsed_mods")
        facts["unparsedSlots"] = slots(unparsed)
    if stage in ("affixes", "searches"):
        if not facts.get("eligible") or facts.get("measured", 0) < facts.get("eligible", 0):
            issues.append("partial_measurement")
        owned = out.get("owned") or {}
        facts["layouts"] = owned.get("checked", 0)
        if not facts["layouts"] or not out.get("bestFree"):
            issues.append("missing_free_layout")
        if owned.get("capped"):
            issues.append("capped_layouts")
        if any(row.get("error") for row in owned.get("rows", [])):
            issues.append("unverified_layouts")


def check_report(name, args, out):
    facts, issues = {}, []
    common_checks(out, facts, issues)
    coverage = out.get("coverage") or {}
    if name == "pob_analyze_gear":
        gear_checks(args, out, facts, issues)
    elif name == "pob_compare_builds":
        facts["section"] = args.get("section", "overview")
        if facts["section"] == "all":
            facts["sections"] = len(out.get("sections", {}))
            if not out.get("complete") or facts["sections"] != 7:
                issues.append("missing_compare_sections")
            facts["unscored"] = sum(p["unscored"] for p in out.get("sections", {}).values())
            facts["requiresReview"] = bool(out.get("requiresReview"))
        else:
            facts["unscored"] = out.get("unscored", 0)
    elif name == "pob_context":
        if not out.get("contextId") or not out.get("metrics"):
            issues.append("no_baseline")
        facts["warnings"] = len(out.get("warnings") or [])
    elif name == "pob_optimize_links":
        if out.get("activeGrant") in ("tree", "item", "other"):
            facts["activeGrant"] = out["activeGrant"]
        if not out.get("checked") or out.get("searchStatus") == "no_comparison":
            issues.append("zero_comparisons")
        if not out.get("total"):
            issues.append("no_valid_links")
        if out.get("searchStatus") == "shortlist_only":
            facts["bounded"] = True
    elif name in ("pob_optimize_tree", "pob_optimize_weapon_tree"):
        if not out.get("verified"):
            issues.append("zero_comparisons")
        if args.get("plans"):
            issues.append("preset_plans_only")
        if out.get("needsReview") and not out.get("rows"):
            issues.append("unconfirmed_points_or_losses")
    elif name in ("pob_optimize_jewels", "pob_optimize_socket_paths"):
        if not out.get("checked"):
            issues.append("zero_comparisons")
        if name == "pob_optimize_jewels":
            facts["probes"] = coverage.get("probes", 0)
            if not facts["probes"]:
                issues.append("no_jewel_probes")
            if any(s.get("unparsed") for s in out.get("sockets", [])):
                issues.append("unparsed_mods")
        else:
            for k in ("socketFinalists", "branchFinalists"):
                facts[k] = coverage.get(k, 0)
                if not facts[k]:
                    issues.append("missing_socket_or_branch")
    elif name == "pob_optimize_budget":
        if coverage.get("finalistsCapped"):
            issues.append("capped_finalists")
        if out.get("decision") in (
            "keep",
            "free",
            "save",
            "review_upgrade",
            "incomplete",
            "manual_review",
            "replay_only",
        ):
            facts["decision"] = out["decision"]
        else:
            issues.append("missing_decision")
        if out.get("manualReview"):
            issues.append("manual_review")
        for kind in ("slots", "pairs"):
            items = coverage.get(kind) or {}
            if isinstance(items, dict):
                missing = [
                    k
                    for k, v in items.items()
                    if isinstance(v, dict)
                    and v.get("equipped")
                    and not v.get("searched")
                    and not v.get("supplied")
                ]
                if missing:
                    facts["unsupplied" + kind.title()] = slots(missing)
    elif name == "pob_test_changes":
        rows = (out.get("rows") or [])[1:]
        for code in (
            "unverified_limited_augment",
            "augmentLimitWarning",
            "jewelLimitWarning",
            "socketLimitWarning",
            "item_level_requirement",
            "inactive_slot",
        ):
            if any(code in (r.get("issues") or ()) for r in rows):
                issues.append(code)
        valid = [
            r
            for r in rows
            if not any(r.get(k) for k in ("error", "flags", "issues", "missing")) and r.get("stats")
        ]
        facts["valid"] = len(valid)
        if any(r.get("flags") for r in rows):
            issues.append("constraints")
        if not valid:
            issues.append("no_valid_replay")
        if len(valid) != len(args.get("variants", [])):
            issues.append("rejected_variants")
        probes = set()
        for row in valid:
            changes = args["variants"][row["index"] - 1]
            if len(changes) != 1:
                continue
            c = changes[0]
            if (
                c.get("op") == "skill"
                and c.get("gem") == 1
                and c.get("group") == args["build"].get("group")
                and not (set(c) - {"op", "group", "gem", "level", "quality"})
            ):
                fields = "+".join(k for k in ("level", "quality") if c.get(k) is not None)
                if fields:
                    probes.add(fields)
        facts["gemProbes"] = sorted(probes)
        facts["activeGem"] = len(probes) == 3
    elif name in ("pob_support_gems", "pob_power_report", "pob_runes", "pob_anoints", "pob_full_dps"):
        if name == "pob_runes" and out.get("blocked") == "socket_bound":
            facts["notApplicable"] = "socket_bound"
        elif not out.get("total"):
            issues.append("no_results")
        if name == "pob_power_report":
            facts["refund"] = args.get("mode") == "allocated"
        if name == "pob_runes":
            facts["slot"] = slots([args.get("slot")])[0]
            facts["socket"] = args.get("socket")
    elif name == "pob_weapon_sets":
        if not out.get("rows"):
            issues.append("no_sets")
        if any(
            x.get("assigned") and x.get("validity") != "valid"
            for row in out.get("rows", [])
            if row.get("enabled")
            for x in row.get("sets", [])
        ):
            issues.append("invalid_assignment")
    elif name == "pob_simulate_rotation":
        if not out.get("rows"):
            issues.append("no_rotation")
        facts["assumed"] = args.get("evidence") != "observed"
        if any(row.get("blocked") or row.get("truncated") for row in out.get("rows") or []):
            issues.append("rotation_limits")
    elif name == "pob_encounter":
        if not out.get("phases") or not is_number(out.get("damage")):
            issues.append("missing_windows")
        facts["assumed"] = args.get("evidence") != "observed"
    return tuple(dict.fromkeys(issues)), facts
