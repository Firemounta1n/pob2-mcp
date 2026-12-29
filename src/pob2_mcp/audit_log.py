"""Bounded evidence collected by the same stdio dispatch as public MCP calls.

One stdio server per client, one in-memory window. Never keep raw arguments, XML,
build names, item text, character IDs, tokens, target codes, exceptions or responses.
"""

import json
from collections import deque
from dataclasses import dataclass, field
from hashlib import sha256
from secrets import token_hex
from time import monotonic

from mcp.server.fastmcp import FastMCP

from .analysis import ReportBuild
from .audit_checks import check_report
from .checks import Rules

# Only calls which can provide evidence. In particular help, edited files,
# planner templates and hand-filled progress never count as a calculation.
TRACKED = frozenset(
    "pob_" + name
    for name in (
        "context",
        "config_analyze",
        "config_compare",
        "breakdown",
        "modifier_sources",
        "weapon_sets",
        "power_report",
        "anoints",
        "runes",
        "support_gems",
        "optimize_links",
        "full_dps",
        "encounter",
        "simulate_rotation",
        "test_changes",
        "compare_builds",
        "optimize_tree",
        "optimize_weapon_tree",
        "optimize_socket_paths",
        "optimize_jewels",
        "analyze_gear",
        "optimize_budget",
        "plan_upgrades",
        "optimize_trade",
        "trade_recheck",
    )
)


def digest(value):
    return sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def revision(build):
    # A name alone is not a revision. Use the actual token on live and never expose its digest.
    if not (build.token or build.sha256):
        raise ValueError("Pin every saved/character SHA or live token for the audit.")
    return digest([build.source, build.name, build.sha256, build.token])


def selection(build):
    return digest(build.model_dump(exclude_none=True))


def rules_key(rules):
    return digest(Rules.model_validate(rules or {}).model_dump())


def offers_key(offers, extra, currency):
    if not offers:
        return None
    return digest(
        [
            currency,
            float(extra),
            sorted([v.get("original_run_id", v.get("run_id")), v["slot"], v["key"]] for v in offers),
        ]
    )


def objectives_key(goals):
    return digest(
        [
            [
                selection(ReportBuild.model_validate(g["build"])),
                g.get("metric", "TotalDPS"),
                float(g.get("weight", 1)),
                float(g.get("max_loss_percent", 0)),
            ]
            for g in goals
        ]
    )


def builds_for(args, output):
    if args.get("token") and not args.get("build"):
        return [{"source": "live", "token": args["token"]}]
    if args.get("goals"):
        return [g["build"] for g in args["goals"]]
    if "actions" in args:
        return [a["build"] for a in args["actions"].values()]
    if "phases" in args:
        return [a["build"] for p in args["phases"] for a in p["actions"]]
    if args.get("build"):
        b = args["build"]
        # Context fills implicit group, config, weapon and the SHA of a saved build.
        if output.get("contextId") and output.get("build"):
            return [dict(output["build"], token=b.get("token"))]
        return [b, *(g["build"] for g in args.get("additional") or [])]
    return []


@dataclass(frozen=True)
class Event:
    seq: int
    tool: str
    source: str
    contexts: tuple[str, ...]
    equipment: str | None
    outcome: str
    issues: tuple[str, ...] = ()
    facts: dict = field(default_factory=dict)


class Journal:
    def __init__(self, capacity=512):
        self.events = deque(maxlen=capacity)
        self.session = token_hex(8)
        self.seq = self.unbound = self.errors = 0

    @property
    def cursor(self):
        return f"{self.session}:{self.seq}"

    def status(self):
        return {
            "cursor": self.cursor,
            "retained": len(self.events),
            "dropped": self.seq - len(self.events),
            "unbound": self.unbound,
            "collectionErrors": self.errors,
            "scope": "stdio_process_memory",
        }

    def read(self, source, since=None):
        start = 0
        if since:
            session, _, seq = since.partition(":")
            if session != self.session or not seq.isdecimal() or int(seq) > self.seq:
                raise ValueError("Unknown audit cursor. Read pob_status in this server.")
            start = int(seq)
        return (
            [e for e in self.events if e.seq > start and e.source == source],
            start < self.seq - len(self.events),
        )

    def observe(self, name, args, data=None):
        if name not in TRACKED:
            return
        try:
            self._collect(name, args, data)
        except Exception:  # noqa: BLE001 -- metrics must not mask a successful tool dispatch
            # Evidence collection must never change a tool's return or raise after a calculation.
            # Do not log exceptions or input data. Surface a fail-closed signal in every report.
            self.errors += 1

    def _collect(self, name, args, data):
        out = data if isinstance(data, dict) else {}
        try:
            builds = [ReportBuild.model_validate(b) for b in builds_for(args, out)]
            ids = {revision(b) for b in builds}
        except (ValueError, KeyError, TypeError, AttributeError):
            ids = set()
        if len(ids) != 1:
            self.unbound += 1
            return
        source = ids.pop()
        contexts = tuple(dict.fromkeys(selection(b) for b in builds))
        equipment = None
        if args.get("after_equipping"):
            equipment = digest(
                [{k: v for k, v in item.items() if v is not None} for item in args["after_equipping"]]
            )
        issues, facts = [], {}
        if not out or out.get("error"):
            issues.append("tool_error")
        else:
            if out.get("afterEquipping", {}).get("equipmentSha256") != equipment:
                issues.append("wrong_equipment")
            if builds[0].sha256 and out.get("sha256") and builds[0].sha256 != out["sha256"]:
                issues.append("revision_mismatch")
        outcome = "failed" if issues else "checked"
        if not issues:
            issues, facts = check_report(name, args, out)
            if issues:
                outcome = "limited"
            if name in {
                "pob_context",
                "pob_test_changes",
                "pob_analyze_gear",
                "pob_optimize_budget",
                "pob_optimize_tree",
                "pob_optimize_socket_paths",
                "pob_optimize_jewels",
            }:
                facts["rulesKey"] = (
                    rules_key(args.get("rules"))
                    if args.get("rules") is not None or name == "pob_context"
                    else "implicit"
                )
            if args.get("goals"):
                facts["objectivesKey"] = objectives_key(args["goals"])
                if name == "pob_optimize_weapon_tree":
                    facts["weaponObjectives"] = {
                        selection(ReportBuild.model_validate(g["build"])): [
                            digest(g.get("metric", "TotalDPS")),
                            rules_key(g.get("rules")) if g.get("rules") is not None else "implicit",
                        ]
                        for g in args["goals"]
                    }
            if name == "pob_context":
                facts["metrics"] = sorted(digest(m) for m in out.get("metrics", {}))
            if name == "pob_anoints":
                facts["metrics"] = [digest(args.get("metric", "TotalDPS"))]
            if name == "pob_trade_recheck":
                receipts = {}
                if out.get("state") == "complete" and out.get("availabilityVerified"):
                    for row in out.get("rows", []):
                        offers = row.get("offers") or []
                        if (
                            offers
                            and row.get("withinBudget")
                            and row.get("availabilityVerified")
                            and all(v.get("status") == "same" for v in offers)
                        ):
                            key = offers_key(offers, row.get("extra_cost", 0), out.get("currency"))
                            receipts[key] = (
                                monotonic()
                                + out["maxAgeSeconds"]
                                - max(v["ageSeconds"] for v in offers)
                            )
                facts["receipts"] = receipts
            if name == "pob_test_changes":
                facts["replays"] = [
                    digest(args["variants"][r["index"] - 1])
                    for r in out["rows"][1:]
                    if not any(r.get(k) for k in ("error", "flags", "issues", "missing"))
                    and r.get("stats")
                ]
            if name == "pob_optimize_budget":
                replay = (out.get("current") or {}).get("replay") or {}
                best = (out.get("current") or {}).get("best") or {}
                refs = best.get("recheck") or {}
                facts["offersKey"] = offers_key(
                    refs.get("offers"), refs.get("extra_cost", 0), out.get("currency")
                )
                facts["marketPartial"] = bool(out.get("coverage", {}).get("partial"))
                facts["budget"] = out.get("budget", args.get("budget"))
                facts["currency"] = out.get("currency", args.get("currency", "div"))
                if replay.get("changes"):
                    facts["winner"] = digest(replay["changes"])
                if replay.get("after_equipping"):
                    facts["staged"] = digest(replay["after_equipping"])
            if name in {"pob_power_report", "pob_optimize_links", "pob_runes", "pob_test_changes"}:
                facts["metrics"] = [digest(m) for m in args.get("metrics", [])]
            if name == "pob_optimize_tree":
                facts["metrics"] = [
                    digest(x.get("metric", "TotalDPS")) for x in [args, *(args.get("additional") or [])]
                ]
        self.seq += 1
        self.events.append(
            Event(self.seq, name, source, contexts, equipment, outcome, tuple(issues), facts)
        )


class AuditServer(FastMCP):
    """Use FastMCP's public call_tool entry point for stdio AND in-process clients."""

    def __init__(self, *args, **kwargs):
        self.journal = Journal()
        super().__init__(*args, **kwargs)

    async def call_tool(self, name, arguments):
        try:
            result = await super().call_tool(name, arguments)
        except Exception:
            self.journal.observe(name, arguments)
            raise
        structured = result[1] if isinstance(result, tuple) and len(result) == 2 else result
        self.journal.observe(name, arguments, structured)
        return result
