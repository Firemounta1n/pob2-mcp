"""One small lookup per registered tool. Examples are templates and are never dispatched."""

from copy import deepcopy
from difflib import get_close_matches

_DIGEST = "a" * 64
_TOKEN = "b" * 32
_RUN = "c" * 24
_SAVED = {"source": "saved", "name": "Example", "sha256": _DIGEST, "group": 1}
_BOSS = dict(_SAVED, config=2, weapon_set=1, profile="boss")
_MAPS = dict(_BOSS, profile="mapping")
_LIVE = {"source": "live", "token": _TOKEN, "group": 1, "profile": "boss", "weapon_set": 1}
_METRICS = ["TotalDPS", "Life", "TotalEHP"]
_GOALS = [{"build": b, "metric": "TotalDPS", "weight": 1} for b in (_BOSS, _MAPS)]
_LEVEL = {"op": "skill", "group": 1, "gem": 1, "level": 10}
_SUPPORT = {"op": "skill", "group": 1, "gem": 2, "name": "Rapid Casting I"}
_ITEM = {
    "op": "equip",
    "slot": "Helmet",
    "text": "Rarity: RARE\nTest Cap\nSoldier Greathelm\nItem Level: 80\nImplicits: 0\n+50 to maximum Life",
}
_OPTIONS = [
    {"key": "level", "cost": 5, "changes": [_LEVEL]},
    {"key": "helmet", "cost": 10, "changes": [_ITEM]},
]
_MARKET = {
    "build": _LIVE,
    "context_id": "d" * 64,
    "currency": "div",
    "budget": 20,
    "weights": {"TotalDPS": 1},
    "rules": {},
}

# Topic, sample arguments and what to do with the result. The public purpose and
# effects come from the actual registered tool, so disabled tools cannot be invoked here.
_TEMPLATES = {
    "audit": (
        "audit",
        {"goals": _GOALS, "scope": "free", "rules": {}, "include_log": True},
        (
            "Pass the starting audit cursor as since. Inspect gaps and alerts. "
            "Supply the target build as reference for comparisons. "
            "A guide request or a manually filled checklist never counts as a calculation."
        ),
    ),
    "reoptimize": (
        "second-pass",
        {
            "goals": _GOALS,
            "after_equipping": [_ITEM],
            "rules": {},
            "options": {"max_steps": 4, "areas": ["sets", "gems", "tree"]},
        },
        "Continue with nextOffset as options.offset and planId as options.expected_plan_id. Replay on the original.",
    ),
    "analyze_gear": (
        "equipment",
        {"goals": _GOALS, "budget": 25, "rules": {}, "currency": "div", "summary_only": True},
        (
            "Start with inventory and bestFree. Check effects, search directions and every omitted slot. "
            "Plans do not send searches. Price completed runs with pob_optimize_budget."
        ),
    ),
    "status": (
        "onboarding",
        {},
        "Check onboarding.issues, capabilities, availableTools and reports.sources first.",
    ),
    "guide": (
        "optimize",
        {"topic": "optimize"},
        "For one concrete example request tool='pob_…'. Use progress for a final gap check.",
    ),
    "builds": (
        "onboarding",
        {},
        "Match the hero and pin the exact name and sha256. Ask only if ambiguous.",
    ),
    "snapshot": (
        "onboarding",
        {"source": "saved", "name": "Example", "section": "skills"},
        "Check the revision, active group, enabled gems and equipment grants before choosing positions.",
    ),
    "context": (
        "combat-profiles",
        {"build": _BOSS, "metrics": _METRICS, "rules": {}},
        "Reuse build, rules and contextId. Inspect mechanics, pointBudget, selection, target and missing. Restore the original live token only for that revision.",
    ),
    "character": (
        "onboarding",
        {"section": "skills"},
        "Match the cached hero and digest. Select a group before reading stats. Cache age matters.",
    ),
    "character_refresh": (
        "onboarding",
        {"token": _TOKEN},
        "Only on an explicit refresh request. Poll live.characterRefresh and read the new digest.",
    ),
    "update_status": (
        "troubleshooting",
        {},
        "Compare installed, manifestVersion, stagedVersion and overwrittenExtensions. Never apply a repair implicitly.",
    ),
    "calculate": (
        "build-analysis",
        {"name": "Example", "changes": [_LEVEL], "rules": {}},
        "Check the saved selection and flags. This stat projection does not establish a rotation.",
    ),
    "compare": (
        "build-analysis",
        {"name": "Example", "metric": "Life", "variants": [[_ITEM]]},
        "Index 0 is unchanged. Check invalid rows before interpreting bestIndex.",
    ),
    "compare_builds": (
        "build-analysis",
        {"build": _BOSS, "target": {"name": "Target"}, "section": "all"},
        "Match both selections, then inspect items, nodes and skills. Test transfers together on the player.",
    ),
    "planners": (
        "passive-tree",
        {"limit": 5},
        "Take filename and sha256 from the desired game plan. Confirm the plan belongs to the player.",
    ),
    "compare_planner": (
        "passive-tree",
        {"build": _BOSS, "filename": "Example.build", "sha256": "e" * 64},
        "Check targetSource and warnings. Resolve unknown nodes and manual set choices before suggesting refunds.",
    ),
    "config_analyze": (
        "combat-profiles",
        {"build": _SAVED},
        "Check providers, unmet requirements and available conditions before enabling effects.",
    ),
    "config_suggest": (
        "combat-profiles",
        {"build": _SAVED},
        "Independent deltas indicate sensitivity. Confirm actual uptime before combining effects.",
    ),
    "config_compare": (
        "combat-profiles",
        {"build": _SAVED, "rules": {}},
        "Verify each profile's target, conditions, costs and warnings against the same group.",
    ),
    "config_apply": (
        "edits",
        {"build": _SAVED, "new_name": "Example profiles"},
        "Only with permission for a new file. Inspect the saved copy and confirm the selected config separately.",
    ),
    "breakdown": (
        "damage-mechanics",
        {"build": _BOSS, "key": "Life"},
        "Confirm the actor, skill part and stat set. CALCS and the sidebar can differ.",
    ),
    "modifier_sources": (
        "damage-mechanics",
        {"build": _BOSS, "query": "Damage", "limit": 5},
        "Use a returned exact key for stat. Check conditions and source before attributing an increase.",
    ),
    "full_dps": (
        "damage-mechanics",
        {"build": _BOSS, "groups": [1]},
        "Inspect groups and fullDPS. Transfer confirmed positions to build.full_dps_groups, then resolve context again.",
    ),
    "encounter": (
        "rotation",
        {
            "phases": [
                {
                    "name": "Contact",
                    "seconds": 3,
                    "actions": [{"build": _BOSS, "mode": "hit", "paid_uses": 2, "events": 2}],
                }
            ]
        },
        "Read contact, total damage and resource deficits. Paid uses and hits are independent assumptions.",
    ),
    "simulate_rotation": (
        "rotation",
        {
            "seconds": 5,
            "actions": {"cast": {"build": _BOSS, "mode": "hit"}},
            "rotations": [
                {"name": "Start empty", "opening": ["cast"], "loop": ["cast"], "on_block": "stop"}
            ],
        },
        "Read completed actions, blocked steps, resource minima and elapsed time. Compare the same window and initial state.",
    ),
    "nodes": (
        "passive-tree",
        {"name": "Example", "query": "Damage"},
        "Match exact ID, path, allocated state and stats. Names alone may be ambiguous.",
    ),
    "power_report": (
        "passive-tree",
        {"build": _BOSS, "metrics": _METRICS, "distance": 2, "scope": "common"},
        "Compare path against node gain, including travel. Repeat with mode='allocated' for refunds.",
    ),
    "weapon_sets": (
        "passive-tree",
        {"build": _BOSS},
        "Check rows, weapon compatibility and pointBudget for every unlocked set.",
    ),
    "optimize_tree": (
        "passive-tree",
        {
            "build": _BOSS,
            "metric": "TotalDPS",
            "additional": [_GOALS[1]],
            "points": 0,
            "max_refund": 1,
            "rules": {},
        },
        "Inspect projected, pointBudget, verified, partialSearch and rejected. Replay rows[i].changes on both goals.",
    ),
    "optimize_weapon_tree": (
        "passive-tree",
        {
            "goals": [_GOALS[0], {"build": dict(_BOSS, weapon_set=2, group=2), "metric": "TotalEHP"}],
            "points": 0,
            "max_refund": 1,
        },
        "Use one goal per unlocked set. Compare budget, review and rejected. Replay a complete plan via plans on identical goals.",
    ),
    "anoints": (
        "passive-tree",
        {"build": _BOSS, "metric": "TotalDPS", "limit": 5},
        "Check the equipped amulet, recipe and opportunity cost. Verify price separately.",
    ),
    "optimize_jewels": (
        "passive-tree",
        {"goals": _GOALS, "rules": {}},
        "Start with free moves. Check locked sockets, assignment, manualReview and coverage. Replay the entire changes list in order.",
    ),
    "optimize_socket_paths": (
        "passive-tree",
        {"goals": _GOALS, "points": 0, "max_refund": 2, "rules": {}},
        "Compare bestByKind with equal net points. Check projected, native.free, nearMissing and all travel nodes.",
    ),
    "support_gems": (
        "gems-and-supports",
        {"build": _BOSS, "metrics": _METRICS, "socket": 2, "limit": 5},
        "Use only an actual support position. Read exclusions and costs. Preserve activation and sustain.",
    ),
    "optimize_links": (
        "gems-and-supports",
        {"build": _BOSS, "metrics": _METRICS, "sockets": [2], "max_changes": 1, "limit": 3},
        "Check searchStatus and checked. With zero trials expand or narrow the search. Replay rows[i].changes together on all goals.",
    ),
    "runes": (
        "gems-and-supports",
        {"build": _BOSS, "slot": "Helmet", "socket": 1, "metrics": _METRICS},
        "Check the existing rune, actual item sockets, skipped options and replacement cost.",
    ),
    "uniques": (
        "gems-and-supports",
        {"build": _BOSS, "slot": "Helmet", "metrics": _METRICS, "limit": 3},
        "Default rolls are hypothetical. Test exact item text with all required changes.",
    ),
    "test_changes": (
        "optimize",
        {
            "build": _BOSS,
            "metrics": _METRICS,
            "rules": {},
            "variants": [[_LEVEL], [_ITEM], [_LEVEL, _ITEM]],
        },
        "Row 0 is baseline. Check errors, flags, missing, allocated and refunded. Repeat whole variants on each goal.",
    ),
    "plan_upgrades": (
        "budget",
        {
            "goals": _GOALS,
            "budget": 20,
            "currency": "div",
            "rules": {},
            "options": [{"key": "support", "cost": 5, "changes": [_SUPPORT]}, _OPTIONS[1]],
        },
        "Compare single and paired costs, per-goal deltas, rejected and frontier. Active levels and tree paths go to pob_optimize_budget.",
    ),
    "optimize_budget": (
        "budget",
        {
            "goals": _GOALS,
            "budget": 20,
            "currency": "div",
            "tiers": [0, 10, 20, 30],
            "options": _OPTIONS,
            "rules": {},
        },
        "Read decision, decisionBasis, bestFree, current.replay, manualReview and nextStep. Verify every fee. An affordable candidate may be below threshold.",
    ),
    "trade_catalog": (
        "trade",
        {"query": "maximum life", "category": "accessory.ring", "prefix": "explicit", "limit": 3},
        "Inspect numericFilter, category evidence and ambiguity. Local IDs do not establish availability.",
    ),
    "trade_items": (
        "trade",
        {
            "league": "Conquerors of Wraeclast",
            "filters": {
                "base": "Breach Tablet",
                "uses_remaining": 10,
                "stats": {"explicit.stat_2065500219": {"min": 10}},
            },
            "currency": "div",
            "budget": 2,
            "pages": 2,
            "link_locale": {"language": "ru", "bases": {"Breach Tablet": "Плитка Разлома"}},
        },
        "Verify submitted=false, league, query, price per listing and tradeUrl. Keep plan_id. No build or context is needed.",
    ),
    "trade_items_search": (
        "trade",
        {"plan_id": _DIGEST, "wait_seconds": 20},
        "Submit once only with explicit permission. Check state and keep run_id for pob_trade_items_review.",
    ),
    "trade_items_review": (
        "trade",
        {"run_id": _RUN, "top": 10, "sort_by": "price_per_use", "wait_seconds": 0},
        "Check state, offers[].price, raw, usesRemaining and pricePerUse. Null means unknown. Links reopen filters and may match several listings.",
    ),
    "trade_filters": (
        "trade",
        dict(
            _MARKET,
            filters={
                "Ring 1": {
                    "category": "accessory.ring",
                    "stats": {"explicit.stat_3299347043": {"min": 60}},
                }
            },
        ),
        "Verify submitted=false, source, league, pages, mandatory ranges and budget. Keep plan_id with its context_id.",
    ),
    "trade_weights": (
        "trade",
        dict(_MARKET, slots=["Ring 1", "Helmet"]),
        "Check the dry plan, objective, budget and league before any authorized submission.",
    ),
    "trade_search": (
        "trade",
        {"plan_id": "f" * 64, "context_id": "d" * 64},
        "Submit once, only for an explicitly authorized search. On timeout follow the receipt via pob_trade_review.",
    ),
    "trade_review": (
        "trade",
        {"run_id": _RUN, "budget": 20},
        "Check coverage.slots and coverage.pairs. Use offers for exact item links. Only pair slots present in the same run.",
    ),
    "trade_recheck": (
        "trade",
        {
            "token": _TOKEN,
            "currency": "div",
            "budget": 20,
            "packages": [
                {"offers": [{"run_id": _RUN, "slot": "Ring 1", "key": "e" * 40}], "extra_cost": 0}
            ],
        },
        "Prepare first. Submit only within search permission. Poll check_id and recalculate any changed price.",
    ),
    "optimize_trade": (
        "budget",
        {
            "run_ids": [_RUN],
            "goals": [{"build": _LIVE, "metric": "TotalDPS"}],
            "budget": 20,
            "currency": "div",
        },
        "Only completed receipts. Inspect cache, coverage, manualReview and decision. Recheck availability before spending.",
    ),
    "save_copy": (
        "edits",
        {"name": "Example", "sha256": _DIGEST, "new_name": "Example copy", "changes": [_LEVEL]},
        "Permission for a new file only. Verify its digest and original separately.",
    ),
    "preview": (
        "edits",
        {"token": _TOKEN, "title": "Trial", "changes": []},
        "This changes live sets in memory. Confirm the new selection and fresh token.",
    ),
    "edit": (
        "edits",
        {"token": _TOKEN, "changes": [_LEVEL]},
        "Explicit in-memory change only. Inspect the new token and stats. Never retry a write blindly.",
    ),
    "view": (
        "edits",
        {"token": _TOKEN, "view": "TREE"},
        "Switch a tab only as requested. Verify live.view.",
    ),
    "undo": (
        "edits",
        {"token": _TOKEN, "direction": "undo"},
        "Check history and revision first. An in-memory undo cannot restore a file.",
    ),
    "open": (
        "edits",
        {"token": _TOKEN, "name": "Example", "sha256": _DIGEST},
        "Only on request and with a clean editor. Confirm the new build and token with pob_status.",
    ),
    "save": (
        "edits",
        {"token": _TOKEN, "name": "Example copy"},
        "Only on explicit save request. Verify the file. Overwrite requires separate approval and a current digest.",
    ),
}


CARDS = {"pob_" + name: card for name, card in _TEMPLATES.items()}


def tool_card(tool, tools):
    if tool not in CARDS:
        matches = get_close_matches(tool, CARDS, n=3)
        raise ValueError(f"Unknown tool. Check onboarding.availableTools. Similar names: {matches}")
    topic, args, inspect = CARDS[tool]
    registered = next((t for t in tools if t.name == tool), None)
    card = {
        "tool": tool,
        "registered": registered is not None,
        "topic": topic,
        "example": {"tool": tool, "arguments": deepcopy(args)},
        "inspect": inspect,
        "notice": (
            "Example only. Replace identifiers, selection, prices and assumptions. "
            "Check pob_status for live readiness. A template grants no permission."
        ),
    }
    if registered:
        card.update(
            purpose=registered.description,
            readOnly=registered.annotations.readOnlyHint,
            openWorld=registered.annotations.openWorldHint,
        )
    else:
        card["notice"] = (
            "Unavailable on this connection. Do not execute. Check pob_status and onboarding."
        )
    return card
