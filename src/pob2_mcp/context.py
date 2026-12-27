"""One explicit source revision and selection for reports, scoring and native price discovery."""

import asyncio
import json
from typing import Any

from .analysis import Metrics, ReportBuild
from .checks import Rules, violations
from .files import sha
from .mechanics_report import summarize_mechanics
from .optimization import SOURCE_FIELDS, pin_snapshot

DEFAULT_METRICS = ["TotalDPS", "AverageDamage", "FullDPS", "TotalEHP", "SpiritUnreserved"]


def context_id(build, snapshot_sha, rules=None):
    data = {
        "build": build.model_dump(exclude_none=True),
        "snapshot": snapshot_sha,
        "rules": (rules or Rules()).model_dump(),
    }
    return sha(json.dumps(data, sort_keys=True, separators=(",", ":")).encode())


def describe(runtime, build, character, live_export, metrics=None, rules=None):
    snapshot, info = pin_snapshot(runtime, build, character, live_export)
    opts = build.model_dump(exclude=SOURCE_FIELDS, exclude_none=True)
    data = runtime.worker(dict(snapshot, analysis=dict(opts, modeName="context")))
    if "error" in data:
        raise ValueError(data["error"])
    selected = data["selection"]
    stats = data["stats"]
    # Return the explicit positions used, never a live token or the exported XML.
    spec = build.model_dump(exclude_none=True)
    # Keep an explicit secondary effect (e.g. Doom Blast) within its group.
    if build.source == "saved":
        spec["sha256"] = info["sha256"]
    for key, name in (("group", "group"), ("config", "config"), ("weapon_set", "weaponSet")):
        if selected.get(name):
            spec[key] = selected[name]
    resolved = ReportBuild.model_validate(spec)
    rules = rules or Rules()
    key = context_id(resolved, info["snapshotSha256"], rules)
    names = metrics or DEFAULT_METRICS
    warnings = list(data.get("buildWarnings", []))
    if "TotalDPS" not in stats:
        warnings.append("PoB supplied no TotalDPS. Inspect proxy or secondary contributions.")
    elif stats["TotalDPS"] == 0:
        warnings.append(
            "Zero TotalDPS. Inspect skill parts, proxy effects and explicit Full DPS groups."
        )
    if not stats.get("FullDPS"):
        warnings.append("Check included groups with pob_full_dps before optimizing FullDPS.")
    if build.source == "saved":
        warnings.append("Offline source. Never substitute the open editor for market planning.")
    points = data.get("pointBudget")
    if points and points["free"] < 0:
        warnings.append(
            "Passive estimate is already negative. Reconcile earned points and weapon sets "
            "before recommending tree or socket changes. Do not invent bonus points."
        )
    return {
        **info,
        "contextId": key,
        "rules": rules.model_dump(),
        "build": resolved.model_dump(exclude={"token"}, exclude_none=True),
        "needsLiveToken": build.source == "live",
        "hero": data.get("hero"),
        "selection": selected,
        "target": {k: data.get(k) for k in ("enemyLevel", "enemyIsBoss")},
        "profile": data.get("profile"),
        "metrics": {k: stats[k] for k in names if k in stats},
        "mechanics": summarize_mechanics(data),
        "pointBudget": points,
        "missing": [k for k in names if k not in stats],
        "flags": violations(stats, rules),
        "warnings": warnings,
        "marketSource": live_export and build.source in {"live", "character"},
        "marketCheck": (
            "Source eligibility only. Verify pob_status.onboarding.capabilities.trade, "
            "matching hero, league and explicit market request before submission."
        ),
    }


def register_context(server, runtime, read, *, character, live_export):
    @server.tool(annotations=read)
    async def pob_context(
        build: ReportBuild, metrics: Metrics | None = None, rules: Rules | None = None
    ) -> dict[str, Any]:
        """Resolve one detached scenario per goal. Reuse returned build across all optimizers.
        For live only, put back the same current token. Never copy a token across revisions.
        Inspect target, warnings, group, stat set, weapon and baseline before using contextId on trade.
        """
        return await asyncio.to_thread(describe, runtime, build, character, live_export, metrics, rules)
