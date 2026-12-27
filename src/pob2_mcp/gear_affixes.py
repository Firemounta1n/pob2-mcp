"""Generate paired, detached PoB measurements. Never turn these probes into purchases."""

import re
from itertools import zip_longest

_HEADER = re.compile(r"Implicits: (\d{1,4})$")
_TAG = re.compile(r"\{([^{}:]+)(?::[^{}]*)?\}")
_ROLL = re.compile(r"\{range:(0(?:\.\d+)?|1(?:\.0+)?)\}")
_BOUNDS = re.compile(r"\((-?\d+(?:\.\d+)?)-(-?\d+(?:\.\d+)?)\)")
_HIT_RANGE = re.compile(
    r"Adds \((\d{1,6})-(\d{1,6})\) to \((\d{1,6})-(\d{1,6})\) "
    r"((?:Physical|Fire|Cold|Lightning|Chaos) [Dd]amage(?: to Attacks)?)"
)
_END = {"Corrupted", "Twice Corrupted", "Sanctified", "Mirrored", "Unidentified", "Split"}
_FLAGS = ("fractured", "desecrated", "crafted", "custom", "corrupted", "prefix", "suffix")


def _upper_bound(line):
    """Only vary an actual serialized roll, never an inferred tier or numeric constant."""
    matches = _ROLL.findall(line)
    if len(matches) != 1 or float(matches[0]) >= 1 or "{corruptedRange:" in line:
        return None
    bounds = _BOUNDS.findall(line)
    if not bounds or not all(float(lo) < float(hi) for lo, hi in bounds):
        return None
    return _ROLL.sub("{range:1}", line, count=1)


def _damage_caps(lines, affixes):
    """BuildRaw stores dual rolls as flat values, with the ranges in a separate recipe."""
    caps = {}
    source = set()
    for line in lines:
        kind, _, value = line.partition(": ")
        if kind in ("Prefix", "Suffix"):
            source.add((kind, _TAG.sub("", value)))
    for affix in affixes:
        ranges, rolls = affix.get("ranges", []), affix.get("rollFractions", [])
        if (
            not affix.get("tier")
            or len(ranges) != 1
            or len(rolls) != 2
            or (affix.get("kind"), affix.get("id")) not in source
        ):
            continue
        match = _HIT_RANGE.fullmatch(ranges[0])
        if not match:
            continue
        a, b, c, d = (int(s) for s in match.groups()[:4])
        x, y = a + rolls[0] * (b - a), c + rolls[1] * (d - c)
        if not a <= x <= b or not c <= y <= d or max(abs(x - round(x)), abs(y - round(y))) > 0.01:
            continue
        label = f"Adds {round(x)} to {round(y)} {match[5]}"
        key = (affix["kind"].lower(), label)
        target = f"Adds {b} to {d} {match[5]}"
        if label == target or sum(_TAG.sub("", s) == label for s in lines) != 1:
            continue
        caps[key] = target if key not in caps else None
    return caps


def _probes(slot, raw, skipped, affixes):
    def skip(reason, index=None):
        entry = {"slot": slot, "reason": reason}
        if index is not None:
            entry["line"] = index + 1
        skipped.append(entry)

    if not raw:
        skip("empty_slot")
        return []
    if len(raw.encode()) > 32768 or "\x00" in raw or not raw.startswith("Rarity: "):
        skip("invalid_item_text")
        return []
    lines = [line.strip() for line in raw.splitlines()]
    headers = [i for i, line in enumerate(lines) if _HEADER.fullmatch(line)]
    if len(headers) != 1 or headers[0] < 2:
        skip("missing_or_ambiguous_implicits")
        return []
    header = headers[0]
    count = int(lines[header].split(": ")[1])
    # BuildRaw includes rune and enchant lines in Implicits. Class requirements
    # are emitted in the same section but excluded from that count.
    indexes = [
        i
        for i in range(header + 1, len(lines))
        if lines[i]
        and lines[i] not in _END
        and not _TAG.sub("", lines[i]).startswith("Requires Class ")
    ]
    if count > len(indexes) or len(indexes) > 256:
        skip("invalid_modifier_count")
        return []
    if any(
        line.startswith(("Variant:", "Selected Variant", "Base Variant:", "Version:"))
        or "{variant:" in line
        or "{version:" in line
        for line in lines
    ):
        skip("variant_selection")
        return []
    implicit = set(indexes[:count])
    # Keep Crafted: true so PoB retains magnitude/catalyst handling. Discard
    # the recipe fields on BOTH sides to prevent regenerating removed lines.
    fields = {
        i
        for i, line in enumerate(lines[:header])
        if line.startswith(("Prefix:", "Suffix:", "Unique ID:"))
    }
    if any(line.startswith("Unique ID:") for line in lines[header:]):
        skip("invalid_item_text")
        return []
    control = "\n".join(line for i, line in enumerate(lines) if i not in fields)
    runes = [i for i in indexes if "{rune}" in lines[i]]
    rune_fields = {i for i, line in enumerate(lines[:header]) if line.startswith("Rune:")}
    if not indexes:
        skip("no_modifiers")
    caps = _damage_caps(lines, affixes)
    candidates = []
    for i in indexes:
        line = lines[i]
        tags = set(_TAG.findall(line))
        label = _TAG.sub("", line).strip()
        if i in runes and i != runes[0]:
            continue
        if not label or "disabled" in tags:
            skip("inactive_modifier", i)
            continue
        if label.startswith(("Grants Skill:", "Grants Skill ")) or (
            label.startswith("Has ") and "Charm Slot" in label
        ):
            skip("granted_skill_or_slot", i)
            continue
        group = [i]
        omit = fields
        if i in runes:
            # PoB reconstructs rune lines from Rune: and can infer missing
            # lines from sibling effects. Measure the socket effects together.
            if any("{disabled}" in lines[j] for j in runes):
                skip("inactive_rune_group", i)
                continue
            group = runes
            omit = fields | rune_fields
            kind = "rune_set"
            label = " / ".join(_TAG.sub("", lines[j]) for j in group)
        elif "enchant" in tags:
            kind = "enchant"
        elif i in implicit:
            kind = "implicit"
        else:
            kind = next((flag for flag in ("prefix", "suffix") if flag in tags), "explicit")
        spec = {
            "slot": slot,
            "line": i + 1,
            "lines": [j + 1 for j in group],
            "label": label,
            "kind": kind,
            "flags": [flag for flag in _FLAGS if flag in tags],
            "controlRaw": control,
        }
        minus = omit | set(group)
        remaining = count - len(implicit.intersection(group))
        removed = "\n".join(
            f"Implicits: {remaining}" if j == header else part
            for j, part in enumerate(lines)
            if j not in minus
        )
        candidates.append(dict(spec, variant="without", raw=removed))
        upper = None if kind == "rune_set" else _upper_bound(line)
        target = caps.get((kind, label))
        if target and "custom" not in tags and line.endswith(label):
            upper = line.removesuffix(label) + target
        if upper is not None:
            maximum = "\n".join(
                upper if j == i else part for j, part in enumerate(lines) if j not in fields
            )
            candidates.append(
                dict(
                    spec,
                    variant="max_roll",
                    raw=maximum,
                    upperLabel=target or _BOUNDS.sub(r"\2", label),
                    rollSource="verified_recipe" if target else "serialized_range",
                )
            )
    return candidates


def affix_trials(
    texts: dict[str, str], slots: list[str], limit: int, inventory: dict | None = None
) -> tuple[list[dict], dict]:
    """Round-robin by slot, prioritizing removals. Line numbers refer to input texts."""
    if type(limit) is not int or limit < 0:
        raise ValueError("Use a nonnegative affix trial limit.")
    skipped = []
    recipes = {row["slot"]: row.get("affixes", []) for row in (inventory or {}).get("slots", [])}
    probes = {
        slot: _probes(slot, texts.get(slot), skipped, recipes.get(slot, []))
        for slot in dict.fromkeys(slots)
    }
    details = {slot: {"eligible": len(rows), "generated": 0} for slot, rows in probes.items()}
    eligible = sum(len(rows) for rows in probes.values())
    generated = []
    for variant in ("without", "max_roll"):
        groups = [[row for row in rows if row["variant"] == variant] for rows in probes.values()]
        for batch in zip_longest(*groups):
            for trial in batch:
                if trial and len(generated) < limit:
                    generated.append(trial)
                    details[trial["slot"]]["generated"] += 1
    return generated, {
        "eligible": eligible,
        "generated": len(generated),
        "truncated": len(generated) < eligible,
        "slots": details,
        "skipped": skipped,
        "warnings": [
            (
                "Compare each probe with its validated control on the same loadout and goal. "
                "Exclude unparsed items, mismatched controls and incompatible skills."
            ),
            (
                "Each result models a serialized line or the entire rune set. A hybrid affix may span "
                "multiple lines. Effects interact, so never sum these differences."
            ),
            (
                "A maximum roll uses only an explicit PoB range. It may be undesirable or unreachable. "
                "These counterfactuals do not establish craftability, price or upgrade availability."
            ),
        ],
    }
