"""Read-only capability discovery. Never inspect a character cache or contact trade here."""

import hashlib

from .runtime import PACKAGE

URI = "pob2://guides/gear"
ROOT = PACKAGE / "gear_guide"
if PACKAGE.parent.name == "src" and not (ROOT / "SKILL.md").is_file():
    ROOT = PACKAGE.parent.parent / "skills" / "pob2-gear"


def topics():
    return ["start", *sorted(p.stem for p in (ROOT / "references").glob("*.md") if p.is_file())]


def guide(topic="start"):
    if topic not in topics():
        raise ValueError(f"Unknown guide topic. Choose one of {topics()}.")
    file = ROOT / ("SKILL.md" if topic == "start" else f"references/{topic}.md")
    text = file.read_text(encoding="utf-8")
    return {
        "topic": topic,
        "topics": topics(),
        "text": text,
        "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
    }


def diagnose(runtime, status, tools):
    live = status.get("live") or {}
    sources = status["reports"]["sources"]
    ready = bool(live.get("token")) and not live.get("error")
    trade = ready and status["tradeEnabled"] and live.get("trade") == "ready"
    caps = {
        "saved": runtime.builds.is_dir(),
        "character": "character" in sources,
        "liveSnapshot": ready,
        "liveReports": ready and "live" in sources and bool(live.get("trade")),
        "trade": trade and bool(live.get("lastLeague")),
        "tradeItems": status["tradeEnabled"] and live.get("itemTrade") == "ready",
        "profiles": status["profilesEnabled"],
        "planner": status["reports"]["plannerEnabled"],
    }
    issues, steps = [], []

    def issue(code, suggestion):
        issues.append(code)
        steps.append(suggestion)

    if status["version"] not in status["testedVersions"]:
        issue("untested_version", "Check native compatibility before relying on calculations.")
    if not caps["saved"]:
        issue("missing_builds", "Check --builds in the serve command.")
    if status["liveEnabled"] and not ready:
        issue("live_unavailable", "Inspect live.error and bridge state. Keep unsaved work intact.")
    if status["liveEnabled"] and "live" not in sources:
        steps.append("Snapshot only. Live reports require --live --trade and a trade-enabled bridge.")
    if status["tradeEnabled"] and ready and not trade:
        if live.get("trade") in {"busy", "review_previous_run"} and live.get("tradeRun"):
            issue(
                "trade_not_ready",
                "No new search. If live.tradeRun matches your authorized search, use "
                "pob_trade_review with that run_id, even when capabilities.trade is false. "
                "For standalone listings use pob_trade_items_review instead. "
                "For a recheck, poll pob_trade_recheck with the original check_id. "
                "Never submit a second time.",
            )
        else:
            issue(
                "trade_not_ready", "Inspect live.trade. Do not retry or enable searches automatically."
            )
    elif trade and not live.get("lastLeague"):
        issue("missing_league", "Confirm the imported league before price checks.")
    if status.get("autoRestore", {}).get("state") == "blocked":
        issue("restore_blocked", "Review autoRestore before changing the local installation.")
    steps.append(
        "Match the requested hero and revision before selecting a source. "
        "Only live or its matching character cache can anchor gear comparisons. "
        "For standalone items use pob_trade_items with an explicit league and no build."
    )
    if caps["saved"]:
        steps.append("Use pob_builds to identify saved XML. Never silently substitute the open editor.")
    try:
        index = guide()
        hint = {
            "uri": URI,
            "topics": index["topics"],
            "sha256": index["sha256"],
            "optimization": {"topic": "optimize"},
            "exampleLookup": {"tool": "pob_optimize_links"},
        }
    except (OSError, UnicodeError):
        hint = {"uri": URI, "topics": [], "sha256": None}
        issue("guide_missing", "Check the installed wheel and client skill.")
    return {
        "guide": hint,
        "availableTools": sorted(t.name for t in tools),
        "capabilities": caps,
        "issues": issues,
        "nextSteps": steps,
    }
