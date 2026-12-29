"""Stateless gap check for a broad player question. Never stores or certifies caller evidence."""

from typing import Annotated, Literal

from pydantic import Field

from .models import Operation

Step = Literal[
    "identity",
    "boss",
    "mapping",
    "mechanics",
    "tree",
    "weapon_sets",
    "active_gems",
    "supports",
    "jewels",
    "socket_paths",
    "equipment",
    "market",
    "budget",
    "second_pass",
    "replay",
    "availability",
]
Outcome = Literal["checked", "limited", "blocked", "not_applicable"]
Decision = Literal[
    "free", "save", "keep", "manual_review", "review_upgrade", "incomplete", "replay_only"
]
STEPS = {
    "identity": "pob_status and pob_builds, pob_snapshot or pob_character",
    "boss": "pob_context for single target",
    "mapping": "pob_context for clear",
    "mechanics": "pob_full_dps or pob_simulate_rotation, including startup and sustain",
    "tree": "pob_optimize_tree including refunds and earned points",
    "weapon_sets": "pob_weapon_sets and pob_optimize_weapon_tree for each unlocked set",
    "active_gems": "pob_test_changes for level and quality in actual active positions",
    "supports": "pob_optimize_links on replaceable supports",
    "jewels": "pob_optimize_jewels for owned placements first",
    "socket_paths": "pob_optimize_socket_paths at equal net points",
    "equipment": "pob_analyze_gear for every slot, free layouts, affixes, directions and coverage",
    "market": "Check permission, readiness and source before any trade. Otherwise mark blocked.",
    "budget": "pob_optimize_budget with free and paid options, fees and savings",
    "second_pass": "Recheck sets, tree, supports, jewels and timing with after_equipping",
    "replay": "pob_test_changes on the original for each goal and the entire package",
    "availability": "pob_trade_recheck for finalists only within an authorized request",
}


class Progress(Operation):
    """Report observed coverage. Omit untried steps. Explain limitations to the player."""

    steps: dict[Step, Outcome]
    links_checked: Annotated[int, Field(ge=0)] | None = None
    free_points: int | None = None
    decision: Decision | None = None
    gear_changed: bool = False
    paid_recommendation: bool = False


def review(progress, tools):
    steps = dict(progress.steps)
    available = {t.name for t in tools}
    # These are capability ceilings, never evidence of readiness or consent.
    for step, tool in (("market", "pob_trade_search"), ("availability", "pob_trade_recheck")):
        if tool not in available and steps.get(step) != "not_applicable":
            steps[step] = "blocked"
    if not progress.gear_changed:
        steps.setdefault("second_pass", "not_applicable")
    if not progress.paid_recommendation:
        steps.setdefault("availability", "not_applicable")
    alerts = []
    if progress.links_checked == 0:
        steps["supports"] = "limited"
        alerts.append("Zero completed link comparisons. Expand max_trials or use an explicit pool.")
    if progress.free_points is not None and progress.free_points < 0:
        alerts.append("Reconcile earned points and all sets. Tree and socket routes are projections.")
        for step in ("tree", "socket_paths"):
            if steps.get(step) == "checked":
                steps[step] = "limited"
    if progress.decision in {"incomplete", "manual_review", "replay_only"}:
        steps["budget"] = "limited"
        alerts.append("Do not price a recommendation from an incomplete, manual or historical result.")
    required = {"identity", "boss", "mapping", "mechanics", "replay"}
    if progress.gear_changed:
        required.add("second_pass")
    if progress.paid_recommendation:
        required.update(("market", "budget", "availability"))
        if progress.decision != "review_upgrade":
            alerts.append("Withhold spending advice. current.best alone is insufficient.")
    for step in STEPS:
        if step in required and steps.get(step) in {"blocked", "not_applicable", "limited"}:
            alerts.append(f"Unresolved {step}. Give conditional findings only for affected options.")
    missing = [k for k in STEPS if k not in steps]
    return {
        "basis": "Caller-reported checklist only. No calculation, price verification or permission. Use pob_audit for actual evidence.",
        "missing": missing,
        "next": {k: STEPS[k] for k in missing},
        "limited": [k for k, v in steps.items() if v == "limited"],
        "blocked": [k for k, v in steps.items() if v == "blocked"],
        "notApplicable": [k for k, v in steps.items() if v == "not_applicable"],
        "alerts": alerts,
    }
