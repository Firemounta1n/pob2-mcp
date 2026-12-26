"""Opt-in local game planner inputs, independent of PoB XML and account imports."""

import json
import re
from pathlib import Path

from .files import sha

MAX_PLAN = 2 * 1024 * 1024
ATTRIBUTE_HINTS = {"Сила +5": "Strength", "Ловкость +5": "Dexterity", "Интеллект +5": "Intelligence"}


def planner_folder(folder):
    root = Path(folder)
    if not root.is_absolute() or root.is_symlink() or root.is_junction() or not root.is_dir():
        raise ValueError("Select an existing, absolute, unlinked game planner directory.")
    return root.resolve()


def _text(value, maximum):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum or "\x00" in value:
        raise ValueError("Invalid game planner field.")
    value.encode("utf-8")
    return value


def _entries(entries, kind, maximum):
    if not isinstance(entries, list) or len(entries) > maximum:
        raise ValueError("Invalid or oversized game planner list.")
    result = []
    for value in entries:
        if isinstance(value, str):
            value = {"id": value}
        if not isinstance(value, dict):
            raise ValueError("Invalid game planner entry.")  # noqa: TRY004 - invalid JSON content
        row = {"id": _text(value.get("id"), 512)}
        if "weapon_set" in value:
            number = value["weapon_set"]
            if type(number) is not int or number not in range(4):
                raise ValueError("Invalid planner weapon set.")
            row["weapon_set"] = number
        if "level_interval" in value:
            interval = value["level_interval"]
            if (
                not isinstance(interval, list)
                or len(interval) != 2
                or not all(type(v) is int and 0 <= v <= 100 for v in interval)
                or interval[1] < interval[0]
            ):
                raise ValueError("Invalid planner level interval.")
            row["level_interval"] = interval
        if kind == "skills":
            row["support_skills"] = _entries(value.get("support_skills", []), "supports", 12)
        if kind == "passives" and value.get("additional_text"):
            # Native ImportTree reads attribute selections from passive notes.
            row["additional_text"] = _text(value["additional_text"], 4096)
            parts = row["additional_text"].split(" · ")
            if parts[:2] == ["Только III", "вручную"] and not row.get("weapon_set"):
                row["manualSet"] = 3
                parts = parts[2:]
            elif parts[0] in ("I", "II", "III"):
                parts = parts[1:]
            if parts and parts[0] in ATTRIBUTE_HINTS:
                row["manualAttribute"] = ATTRIBUTE_HINTS[parts[0]]
        result.append(row)
    return result


def read_plan(folder, filename, expected=None):
    root = planner_folder(folder)
    if (
        not re.fullmatch(r'[^<>:"/\\|?*\x00-\x1f]{1,220}\.build', filename, re.IGNORECASE)
        or filename.startswith((" ", "."))
        or re.match(r"^(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]) *\.", filename, re.IGNORECASE)
    ):
        raise ValueError("Use a .build filename from pob_planners, without a path.")
    path = root / filename
    if path.is_symlink() or not path.is_file() or path.resolve().parent != root:
        raise ValueError("Expected a regular local game planner file.")
    with path.open("rb") as stream:
        raw = stream.read(MAX_PLAN + 1)
    if len(raw) > MAX_PLAN:
        raise ValueError("Planner file exceeds 2 MiB.")
    digest = sha(raw)
    if expected and digest != expected:
        raise ValueError("Game planner file changed. Refresh pob_planners.")
    try:
        doc = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, RecursionError):
        raise ValueError("Malformed game planner JSON.") from None
    if not isinstance(doc, dict):
        raise ValueError("Expected a game planner object.")  # noqa: TRY004 - invalid JSON content
    plan = {
        "passives": _entries(doc.get("passives", []), "passives", 1024),
        "skills": _entries(doc.get("skills", []), "skills", 100),
    }
    if not plan["passives"] and not plan["skills"]:
        raise ValueError("Expected at least one passive or skill.")
    if doc.get("ascendancy"):
        plan["ascendancy"] = _text(doc["ascendancy"], 128)
    info = {
        "filename": filename,
        "sha256": digest,
        "ascendancy": plan.get("ascendancy"),
        "passiveEntries": len(plan["passives"]),
        "skillEntries": len(plan["skills"]),
    }
    # Older local exports represent a third set only as a manual hint. Never
    # silently convert plain notes to assignments or send them back as advice.
    hints = [v["id"] for v in plan["passives"] if v.get("manualSet") == 3]
    if hints:
        info["manualSet3Hints"] = len(hints)
        info["manualSet3Ids"] = hints[:32]
    return plan, info


def list_plans(folder, limit, offset):
    root = planner_folder(folder)
    paths = sorted(
        (p for p in root.iterdir() if p.suffix.lower() == ".build"), key=lambda p: p.name.casefold()
    )
    rows = []
    for path in paths[offset : offset + limit]:
        try:
            _, info = read_plan(root, path.name)
        except (ValueError, OSError):
            info = {"filename": path.name, "error": "invalid_or_unavailable"}
        rows.append(info)
    return {"total": len(paths), "rows": rows, "offset": offset}
