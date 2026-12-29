"""One pinned reference, all native Compare categories, bounded previews."""

from mcp.server.fastmcp.exceptions import ToolError

SECTIONS = ("overview", "config", "nodes", "items", "jewels", "skills", "supports")


async def compare_all(server, identity, build, target, metric, sort, limit):
    if not (build.sha256 or build.token):
        raise ValueError("Pin the source SHA or live token before comparing all sections.")
    if build.source == "saved" and build.sha256 == identity["sha256"]:
        raise ValueError("Reference and source are the same export. Supply a different target.")
    target_args = target.model_dump(exclude_none=True)
    target_args["sha256"] = identity["sha256"]
    result = {
        "section": "all",
        "metric": metric,
        "targetSource": identity,
        "sections": {},
        "errors": {},
        "notes": [],
        "complete": False,
        "interpretation": "Native differences in two independent setups. Impacts are not additive. "
        "Page a single section for details. Unscored does not mean zero.",
    }
    fingerprint = None
    for section in SECTIONS:
        try:
            _, page = await server.call_tool(
                "pob_compare_builds",
                {
                    "build": build.model_dump(exclude_none=True),
                    "target": target_args,
                    "metric": metric,
                    "sort": sort,
                    "section": section,
                    "limit": limit,
                },
            )
        except ToolError:
            # Target codes and local paths must not appear in error messages here.
            result["errors"][section] = "compare_failed"
            continue
        if (
            page.get("section") != section
            or page.get("targetSource") != identity
            or page.get("metric") != metric
            or not page.get("base")
            or not page.get("target")
            or (build.sha256 and page.get("sha256") != build.sha256)
        ):
            result["errors"][section] = "different_source_or_selection"
            continue
        sig = (page["base"], page["target"])
        if fingerprint is not None and sig != fingerprint:
            result["errors"][section] = "selection_changed"
            continue
        fingerprint = sig
        total, unscored = page.get("total"), page.get("unscored")
        if (
            type(total) is not int
            or type(unscored) is not int
            or not 0 <= unscored <= total
            or len(page.get("rows", [])) != min(limit, total)
        ):
            result["errors"][section] = "missing_counts"
            continue
        if section == "overview":
            for k in (
                "base",
                "target",
                "configDifferences",
                "customModifiersDiffer",
                "sha256",
                "source",
            ):
                if k in page:
                    result[k] = page[k]
        for message in page.get("notes", []):
            if message not in result["notes"]:
                result["notes"].append(message)
        result["sections"][section] = {
            "total": total,
            "scored": total - unscored,
            "unscored": unscored,
            "preview": page["rows"],
            "nextOffset": limit if total > limit else None,
        }
    result["complete"] = len(result["sections"]) == len(SECTIONS)
    result["requiresReview"] = bool(
        not result["complete"]
        or result.get("customModifiersDiffer")
        or result.get("configDifferences")
        or any(p["unscored"] for p in result["sections"].values())
    )
    return result
