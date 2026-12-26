"""Inputs shared by detached, multi-goal optimization reports."""

import math
from typing import Annotated

from pydantic import Field

from .analysis import Metric, ReportBuild
from .character import inspect_character
from .checks import ELEMENTS, Rules
from .files import build_path, sha, verify
from .models import Operation
from .rewards import legacy_quest_config, native_quests

Weight = Annotated[float, Field(gt=0, le=10000, allow_inf_nan=False)]
SOURCE_FIELDS = {"source", "name", "token", "sha256"}


class Goal(Operation):
    """Reuse the exact source identity. The selection, objective and weight can differ."""

    build: ReportBuild
    metric: Metric = "TotalDPS"
    weight: Weight = 1.0


def pin_snapshot(runtime, build, character, live_export):
    if build.source == "saved":
        raw = build_path(build.name, runtime.builds).read_bytes()
        if build.sha256 and sha(raw) != build.sha256:
            raise ValueError("Source changed. Refresh pob_builds.")
    elif build.source == "live" and live_export:
        raw = runtime.live({"mode": "trade_export", "token": build.token})["xml"].encode()
    elif build.source == "character" and character:
        raw = inspect_character(runtime, build.sha256, export=True)["xml"].encode()
    else:
        raise ValueError("Live export requires --live --trade. Cache access requires --character.")
    root = verify(raw)
    info = {"source": build.source, "snapshotSha256": sha(raw)}
    if build.source != "live":
        info["sha256"] = build.sha256 or info["snapshotSha256"]
    if native_quests(runtime.version) and legacy_quest_config(root):
        info["questWarning"] = (
            "Legacy campaign settings. Check the active tree before relying on totals."
        )
    return {"name": build.name or "Upgrade Analysis", "xml": raw.decode("utf-8-sig")}, info


def is_number(value):
    return type(value) in (float, int) and math.isfinite(value)


def preserve_caps(stats):
    # Keep existing caps and preserve pre-existing deficits, without inventing
    # an elemental cap when the build already falls short of its own cap.
    floors = {}
    for elem in ELEMENTS:
        total = stats.get(elem + "ResistTotal")
        if stats.get("Missing" + elem + "Resist", 0) > 0 and is_number(total):
            floors[elem] = total
    return Rules(resists=floors)
