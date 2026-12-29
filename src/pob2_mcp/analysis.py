"""Bounded read-only reports, always evaluated by a separate local PoB process."""

import asyncio
import base64
import binascii
import zlib
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, Field, StrictBool, StrictInt, model_validator

from .character import inspect_character
from .checks import Rules, violations
from .equipment import AfterEquipping, stage_equipment
from .files import build_path, sha, verify
from .models import Config, Digest, Equip, Index, Name, Operation, Plan, Skill, Tree
from .profiles import Overrides, Profile, ProfileSource
from .rewards import legacy_quest_config, native_quests

Limit = Annotated[int, Field(ge=1, le=50)]
Offset = Annotated[int, Field(ge=0, le=100000)]
Metric = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,63}$")]
Metrics = Annotated[list[Metric], Field(min_length=1, max_length=8)]
Order = Literal["gain", "loss", "absolute"]
GemNames = Annotated[list[Name], Field(min_length=1, max_length=32)]
SupportIndex = Annotated[int, Field(ge=2, le=12)]
Bounds = Annotated[dict[Metric, Annotated[float, Field(allow_inf_nan=False)]], Field(max_length=8)]


def _combat_options(values):
    if "deliriousPercentage" in values:
        percent = values["deliriousPercentage"]
        if type(percent) is not int or percent not in (0, 20, 40, 60, 80, 100):
            raise ValueError(
                "PoB supports Delirious Effect at 0, 20, 40, 60, 80 and 100 only. Do not extrapolate to 200."
            )
    for key, value in values.items():
        if (key == "warcryMode") != isinstance(value, str):
            raise ValueError("Only warcryMode accepts a string. Use MAX or AVERAGE.")
    return values


Combat = Annotated[
    dict[Metric, StrictBool | Annotated[StrictInt, Field(ge=0, le=10000)] | Literal["AVERAGE", "MAX"]],
    Field(min_length=1, max_length=24),
    AfterValidator(_combat_options),
]


class WeaponReplay(Plan):
    """Reuse a zero-net plan in a detached trial. The live editor never accepts this op."""

    op: Literal["weapon_plan"]


def _validate_replay(changes):
    for i, change in enumerate(changes):
        if isinstance(change, WeaponReplay):
            if i or not change.refund or len(change.refund) != len(change.add):
                raise ValueError("Put one equal-cost weapon_plan first. Include every connector.")
            if any(isinstance(c, Tree) and c.action != "attribute" for c in changes):
                raise ValueError("Include all additions and refunds in weapon_plan.")
    return changes


TrialChange = Annotated[Tree | Equip | Skill | Config | WeaponReplay, Field(discriminator="op")]
Bundle = Annotated[
    list[TrialChange], Field(min_length=1, max_length=32), AfterValidator(_validate_replay)
]
FullDPSGroups = Annotated[list[Index], Field(min_length=1, max_length=32)]
MAX_XML = 16 * 1024 * 1024


class ReportBuild(ProfileSource):
    """Override a saved selection on the detached copy only. Positions are one-based."""

    config: Index | None = None
    profile: Profile | None = Field(
        default=None, description="Detached scenario, applied after skill, weapon and config selection."
    )
    overrides: Overrides | None = None
    full_dps_groups: FullDPSGroups | None = Field(
        default=None,
        description=(
            "Replace the checked Full DPS groups for this detached scenario, including all "
            "its alternatives. Use unique, enabled one-based group numbers from the original "
            "snapshot. Omit to keep the build's native selection."
        ),
    )
    combat: Combat | None = Field(
        default=None,
        description=(
            "Explicit PoB combat inputs after config and skill selection. Use boolean combat "
            "checks, bounded counters, enemyDistance in PoB units (10 per metre), "
            "warcryMode (AVERAGE or MAX for a prepared hit), "
            "or deliriousPercentage from the native list (0, 20, 40, 60, 80, 100). "
            "Applied equally to baseline and alternatives. No custom modifiers or quest changes."
        ),
    )
    weapon_set: Literal[1, 2, 3] | None = None
    assume_weapons_from: Literal[1, 2, 3] | None = None
    group_sets: (
        Annotated[
            dict[
                Annotated[str, Field(pattern=r"^[1-9][0-9]{0,3}$")],
                Annotated[list[Literal[1, 2, 3]], Field(min_length=1, max_length=3)],
            ],
            Field(max_length=32),
        ]
        | None
    ) = None
    stat_set: Index | None = None
    part: Index | None = None

    @model_validator(mode="after")
    def check_weapons(self):
        if self.full_dps_groups and len(set(self.full_dps_groups)) != len(self.full_dps_groups):
            raise ValueError("Select each Full DPS group only once.")
        if self.overrides is not None and not self.profile:
            raise ValueError("A flat overrides map requires profile.")
        if set(self.combat or {}).intersection(self.overrides or {}):
            raise ValueError("Set a condition once, in combat or overrides.")
        if self.assume_weapons_from and (
            not self.weapon_set or self.weapon_set == self.assume_weapons_from
        ):
            raise ValueError("Select a different destination weapon_set for the detached simulation.")
        return self


class Target(Operation):
    """A local saved PoB2 name or a complete PoB2 export code. URLs are never fetched."""

    name: Name | None = None
    code: Annotated[str, Field(min_length=4, max_length=2_000_000)] | None = Field(
        default=None, repr=False
    )
    sha256: Digest | None = None
    skill: Name | None = None
    group: Index | None = None

    @model_validator(mode="after")
    def one_target(self):
        if bool(self.name) == bool(self.code):
            raise ValueError("Provide either target.name or target.code.")
        return self


def decode_code(code):
    """The PoB clipboard format is URL-safe base64 of a single zlib stream."""
    try:
        body = code.strip().encode("ascii")
        blob = base64.b64decode(body + b"=" * (-len(body) % 4), altchars=b"-_", validate=True)
        inflater = zlib.decompressobj()
        xml = inflater.decompress(blob, MAX_XML + 1)
    except (UnicodeError, binascii.Error, zlib.error):
        raise ValueError("Invalid PoB2 export code.") from None
    if not inflater.eof or inflater.unused_data or len(xml) > MAX_XML:
        raise ValueError("Expected one complete PoB2 export under 16 MiB.")
    return xml


def target_build(runtime, target):
    raw = (
        build_path(target.name, runtime.builds).read_bytes()
        if target.name
        else decode_code(target.code)
    )
    root = verify(raw)
    digest = sha(raw)
    if target.sha256 and digest != target.sha256:
        raise ValueError("Target changed. Confirm its SHA-256.")
    info = {"source": "saved" if target.name else "code", "sha256": digest}
    if native_quests(runtime.version) and legacy_quest_config(root):
        info["questWarning"] = "Target uses legacy quest settings without active quest nodes."
    return raw.decode("utf-8-sig"), info


def evaluate_report(
    runtime,
    build,
    mode_name,
    *,
    character=False,
    live_export=False,
    target=None,
    bundles=None,
    rules=None,
    after_equipping=None,
    **options,
):
    params = build.model_dump(exclude={"source", "name", "token", "sha256"}, exclude_none=True)
    if mode_name == "full_dps" and options.get("groups") is not None and build.full_dps_groups:
        raise ValueError("Use either groups or build.full_dps_groups.")
    params.update({k: v for k, v in options.items() if v is not None})
    # Keep the caller's slot in the receipt. The calculator equips a copy
    # in the active set and needs to test the copy rather than its inactive source.
    original_slot = None
    if mode_name == "runes" and build.assume_weapons_from:
        suffix = {1: "", 2: " Swap", 3: " Set 3"}
        for hand in ("Weapon 1", "Weapon 2"):
            if params.get("slot") == hand + suffix[build.assume_weapons_from]:
                original_slot = params["slot"]
                params["slot"] = hand + suffix[build.weapon_set]
    params["modeName"] = mode_name
    if target:
        params["xml"], target_info = target_build(runtime, target)
        if target.skill:
            params["targetSkill"] = target.skill
        if target.group:
            params["targetGroup"] = target.group
    args = {"analysis": params}
    staging = stage_equipment(args, [build], after_equipping)
    if bundles:
        args["bundles"] = [
            [change.model_dump(exclude_none=True) for change in changes] for changes in bundles
        ]
    if build.source == "saved":
        result = runtime.evaluate(build.name, expected=build.sha256, **args)
    else:
        if build.source == "character" and character:
            base = inspect_character(runtime, build.sha256, export=True)
        elif build.source == "live" and live_export:
            xml = runtime.live({"mode": "trade_export", "token": build.token})["xml"]
            verify(xml.encode())
            base = {"name": "Live", "xml": xml}
        else:
            raise ValueError("Live export requires --live --trade. Cache access requires --character.")
        result = runtime.worker(dict(base, **args))
        if "error" in result:
            raise ValueError(result["error"])
        result["source"] = build.source
        if build.sha256:
            result["sha256"] = build.sha256
    result.update(staging)
    if original_slot:
        result.update(evaluatedSlot=params["slot"], slot=original_slot)
    if mode_name == "links":
        if not result.get("checked"):
            result["searchStatus"] = "no_comparison"
            result.setdefault("warnings", []).append(
                "No completed comparison. Check sockets, exclusions and max_trials. "
                "Retry with a larger limit or explicit candidates before ruling out improvements."
            )
        elif result.get("truncated"):
            result["searchStatus"] = "partial"
        elif result.get("exhaustive"):
            result["searchStatus"] = "explicit_pool_complete"
        else:
            result["searchStatus"] = "shortlist_only"
    if target:
        result["targetSource"] = target_info
    if build.assume_weapons_from or build.group_sets:
        result["assumptions"] = {
            "weaponSet": build.weapon_set,
            "weaponsFrom": build.assume_weapons_from,
            "assignedGroups": build.group_sets,
        }
    if build.combat:
        result.setdefault("assumptions", {})["combat"] = build.combat
        if "warcryMode" in build.combat:
            result["assumptions"]["warcryModel"] = (
                "MAX models a prepared hit. AVERAGE uses native uptime, which can change with cooldown or attack speed. Neither proves in-game uptime."
            )
        if "deliriousPercentage" in build.combat:
            result["assumptions"]["deliriumModel"] = (
                "Native PoB preset only. Not a calibrated conversion from map Deliriousness or monster Toughness."
            )
    if build.full_dps_groups:
        result.setdefault("assumptions", {})["fullDpsGroups"] = build.full_dps_groups
    if bundles:
        rows = result["rows"]
        if "error" in rows[0]:
            raise ValueError(rows[0]["error"])
        baseline = rows[0]["stats"]
        nodes = rows[0]["nodes"]
        for index, row in enumerate(rows):
            row["index"] = index
            if "error" in row:
                continue
            stats = row["stats"]
            current = row.pop("nodes")
            for label, source, other in (("allocated", current, nodes), ("refunded", nodes, current)):
                row[label] = [
                    {"id": int(k), "set": v} for k, v in sorted(source.items()) if other.get(k) != v
                ]
            row["flags"] = violations(stats, rules, baseline)
            row["stats"] = {m: stats[m] for m in params["metrics"] if m in stats}
            row["delta"] = {k: v - baseline[k] for k, v in row["stats"].items() if k in baseline}
            row["missing"] = [m for m in params["metrics"] if m not in stats]
    return result


def register_analysis(server, runtime, read, *, character, live_export, planner=None):
    async def report(build, mode_name, **options):
        return await asyncio.to_thread(
            evaluate_report,
            runtime,
            build,
            mode_name,
            character=character,
            live_export=live_export,
            **options,
        )

    if planner is not None:
        from .planner import list_plans, read_plan

        @server.tool(annotations=read)
        async def pob_planners(limit: Limit = 20, offset: Offset = 0) -> dict[str, Any]:
            """List local game planner .build files, hashes and entry counts. No XML or ZIP imports."""
            return await asyncio.to_thread(list_plans, planner, limit, offset)

        @server.tool(annotations=read)
        async def pob_compare_planner(
            build: ReportBuild,
            filename: Annotated[str, Field(min_length=7, max_length=226)],
            sha256: Digest,
            section: Literal["overview", "nodes", "skills"] = "overview",
            limit: Limit = 20,
            offset: Offset = 0,
        ) -> dict[str, Any]:
            """Compare a game plan's passives, skills and supports with a detached PoB build.
            Use filename and SHA-256 from pob_planners. Check unknown, duplicate and disconnected nodes.
            Planner data cannot establish target DPS, gear rolls, gem levels or combat conditions.
            """
            plan, info = await asyncio.to_thread(read_plan, planner, filename, sha256)
            result = await report(
                build, "planner", plan=plan, section=section, limit=limit, offset=offset
            )
            result["targetSource"] = info
            if info.get("manualSet3Hints"):
                result.setdefault("warnings", []).append(
                    "Some passive notes refer to set III without encoding set III. "
                    "Verify manualSet3Ids against the in-game assignments."
                )
            return result

    @server.tool(annotations=read)
    async def pob_support_gems(
        build: ReportBuild,
        metrics: Metrics,
        socket: Annotated[int, Field(ge=2, le=12)] | None = None,
        query: Name | None = None,
        sort: Order = "gain",
        limit: Limit = 12,
        offset: Offset = 0,
        after_equipping: AfterEquipping | None = None,
    ) -> dict[str, Any]:
        """Rank support gems in the selected main group. First metric orders the results.
        Set socket to the one-based gem index to replace (2 is first support).
        Omit only to simulate an unlocked free socket. Inspect flags and test the final combo.
        """
        return await report(
            build,
            "supports",
            after_equipping=after_equipping,
            metrics=metrics,
            socket=socket,
            query=query,
            sort=sort,
            limit=limit,
            offset=offset,
        )

    @server.tool(annotations=read)
    async def pob_optimize_links(
        build: ReportBuild,
        metrics: Metrics,
        candidates: GemNames | None = None,
        sockets: Annotated[list[SupportIndex], Field(min_length=1, max_length=5)] | None = None,
        exclude: GemNames | None = None,
        max_changes: Annotated[int, Field(ge=1, le=5)] = 5,
        allow_tradeoffs: bool = False,
        minimum: Bounds | None = None,
        maximum: Bounds | None = None,
        max_trials: Annotated[int, Field(ge=1, le=3000)] = 1500,
        limit: Annotated[int, Field(ge=1, le=16)] = 5,
        after_equipping: AfterEquipping | None = None,
    ) -> dict[str, Any]:
        """Optimize an entire support group with PoB. Rank by first metric, higher is better.
        Default screens the catalogue, then tests combinations of shortlisted gems. Supply exact
        additional English names in candidates to enumerate that pool plus the current links.
        sockets are replaceable gem indices (2 is first support). Omit to use all enabled supports.
        exclude only blocks new gems. By default protect cooldown, duration and radius.
        Bounds may use requested metrics or costs. Check exhaustive, exclusions and constraints.
        Replay row.changes as one pob_test_changes variant before recommending a swap.
        """
        for values in (candidates, exclude, sockets, metrics):
            if values and len(set(values)) != len(values):
                raise ValueError("Duplicate gem, metric or socket.")
        if set(candidates or ()) & set(exclude or ()):
            raise ValueError("A candidate cannot also be excluded.")
        if any(value > (maximum or {}).get(key, value) for key, value in (minimum or {}).items()):
            raise ValueError("A minimum exceeds the corresponding maximum.")
        return await report(
            build,
            "links",
            after_equipping=after_equipping,
            metrics=metrics,
            candidates=candidates,
            sockets=sockets,
            exclude=exclude,
            maxChanges=max_changes,
            allowTradeoffs=allow_tradeoffs,
            minimum=minimum,
            maximum=maximum,
            maxTrials=max_trials,
            limit=limit,
        )

    @server.tool(annotations=read)
    async def pob_runes(
        build: ReportBuild,
        slot: Name,
        socket: Annotated[int, Field(ge=1, le=12)],
        metrics: Metrics,
        query: Name | None = None,
        sort: Order = "gain",
        kind: Literal["runes", "Rune", "SoulCore", "all"] = "runes",
        limit: Limit = 12,
        offset: Offset = 0,
        after_equipping: AfterEquipping | None = None,
    ) -> dict[str, Any]:
        """Rank rune and soul core replacements at a one-based socket in an equipped item.
        Use the exact English PoB slot name. Results model the item, never spend or socket anything.
        """
        return await report(
            build,
            "runes",
            after_equipping=after_equipping,
            slot=slot,
            socket=socket,
            metrics=metrics,
            query=query,
            kind=kind,
            sort=sort,
            limit=limit,
            offset=offset,
        )

    @server.tool(annotations=read)
    async def pob_full_dps(
        build: ReportBuild,
        groups: FullDPSGroups | None = None,
        after_equipping: AfterEquipping | None = None,
    ) -> dict[str, Any]:
        """Read PoB Full DPS contributions and resource warnings. Uses the build's checked groups.
        Set build.full_dps_groups to reuse this selection in other reports, or groups here only.
        Counts and simultaneous uptime are assumptions.
        """
        if groups and len(set(groups)) != len(groups):
            raise ValueError("Select each group only once.")
        return await report(build, "full_dps", after_equipping=after_equipping, groups=groups)

    @server.tool(annotations=read)
    async def pob_uniques(
        build: ReportBuild,
        slot: Name,
        metrics: Metrics,
        query: Name | None = None,
        sort: Order = "gain",
        limit: Limit = 12,
        offset: Offset = 0,
    ) -> dict[str, Any]:
        """Preview PoB unique database defaults in a single active equipment slot.
        Ranking uses the first metric. Inspect trade rolls, requirements and lost sockets separately.
        This report has no prices or listings.
        """
        return await report(
            build,
            "uniques",
            slot=slot,
            metrics=metrics,
            query=query,
            sort=sort,
            limit=limit,
            offset=offset,
        )

    @server.tool(annotations=read)
    async def pob_power_report(
        build: ReportBuild,
        metrics: Metrics,
        mode: Literal["unallocated", "allocated"] = "unallocated",
        distance: Annotated[int, Field(ge=1, le=10)] = 3,
        scope: Literal["active", "common", "weapon"] = "common",
        sort: Literal["gain", "loss", "per_point", "absolute"] = "per_point",
        query: Name | None = None,
        notable_only: bool = False,
        limit: Limit = 15,
        offset: Offset = 0,
        after_equipping: AfterEquipping | None = None,
    ) -> dict[str, Any]:
        """Rank passive paths or refunds by first metric, including multiple stat deltas.
        Positive delta is a gain after the action. Compare the node alone to its whole path.
        Use common for shared points, weapon for specialized paths only, active for both.
        Check exact swaps separately with pob_optimize_weapon_tree.
        """
        return await report(
            build,
            "power",
            after_equipping=after_equipping,
            metrics=metrics,
            mode=mode,
            distance=distance,
            scope=scope,
            sort=sort,
            query=query,
            notableOnly=notable_only,
            limit=limit,
            offset=offset,
        )

    @server.tool(annotations=read)
    async def pob_compare_builds(
        build: ReportBuild,
        target: Target,
        section: Literal[
            "overview", "items", "jewels", "nodes", "skills", "supports", "config", "all"
        ] = "overview",
        metric: Metric = "TotalDPS",
        sort: Order = "absolute",
        limit: Limit = 15,
        offset: Offset = 0,
    ) -> dict[str, Any]:
        """Compare two builds using PoB Compare. Inspect overview and selections before drill-down.
        Set section=all for every section, with full counts and a bounded preview per section.
        Individual impacts on the base are independent. Never sum them or treat a raw gap as an upgrade.
        Supply a local saved target name or a PoB2 clipboard code, not a game planner file or URL.
        """
        if section == "all":
            from .audit_reference import compare_all

            if offset:
                raise ValueError("Page a single Compare section by offset.")
            _, identity = await asyncio.to_thread(target_build, runtime, target)
            return await compare_all(server, identity, build, target, metric, sort, min(limit, 5))
        return await report(
            build,
            "compare",
            target=target,
            section=section,
            metric=metric,
            sort=sort,
            limit=limit,
            offset=offset,
        )

    @server.tool(annotations=read)
    async def pob_breakdown(
        build: ReportBuild,
        key: Name | None = None,
        actor: Literal["player", "minion"] = "player",
        limit: Limit = 30,
        offset: Offset = 0,
    ) -> dict[str, Any]:
        """Inspect PoB Calcs explanations. Omit key for the list, then request e.g. Life or MainHand.Physical.
        CALCS may use a different mode than sidebar MAIN. Verify the reported skill and part.
        """
        return await report(build, "breakdown", key=key, actor=actor, limit=limit, offset=offset)

    @server.tool(annotations=read)
    async def pob_weapon_sets(
        build: ReportBuild, after_equipping: AfterEquipping | None = None
    ) -> dict[str, Any]:
        """Audit enabled skill groups, their set assignments and PoB weapon validity on a detached copy.
        Unknown means PoB could not verify the pairing. This does not inspect in-game keybinds.
        """
        return await report(build, "weapons", after_equipping=after_equipping)

    @server.tool(annotations=read)
    async def pob_anoints(
        build: ReportBuild,
        metric: Metric = "TotalDPS",
        query: Name | None = None,
        sort: Order = "gain",
        limit: Limit = 15,
        offset: Offset = 0,
        after_equipping: AfterEquipping | None = None,
    ) -> dict[str, Any]:
        """Rank amulet anoint replacements in PoB against the equipped amulet. Search by name or node ID.
        Review the recipe and limitations. No market prices or actual crafting.
        """
        return await report(
            build,
            "anoints",
            after_equipping=after_equipping,
            metric=metric,
            query=query,
            sort=sort,
            limit=limit,
            offset=offset,
        )

    @server.tool(annotations=read)
    async def pob_test_changes(
        build: ReportBuild,
        metrics: Metrics,
        variants: Annotated[list[Bundle], Field(min_length=1, max_length=16)],
        rules: Rules | None = None,
        after_equipping: AfterEquipping | None = None,
    ) -> dict[str, Any]:
        """Test independent bundles of changes on the same base. Row 0 is unchanged.
        For a verified equal-cost weapon plan, prepend {op: weapon_plan, refund, add}.
        Staged controls are relative to after_equipping. Replay final changes on the original.
        A row with issues or unparsed modifier positions is diagnostic only.
        Read metric deltas, warnings and actual tree additions/refunds. No live edits or saves.
        """
        if after_equipping and any(isinstance(c, Equip) for row in variants for c in row):
            raise ValueError("Use a single loadout. Replay equipment changes on the original.")
        return await report(
            build,
            "bundles",
            metrics=metrics,
            bundles=variants,
            rules=rules,
            after_equipping=after_equipping,
        )
