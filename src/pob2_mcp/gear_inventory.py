"""Audit one PoB item set without evaluating imported text or executing Lua."""

import re
from collections import defaultdict
from pathlib import Path

from .files import verify

_CORE = (
    "Weapon 1",
    "Weapon 2",
    "Weapon 1 Swap",
    "Weapon 2 Swap",
    "Weapon 1 Set 3",
    "Weapon 2 Set 3",
    "Helmet",
    "Body Armour",
    "Gloves",
    "Boots",
    "Amulet",
    "Ring 1",
    "Ring 2",
    "Belt",
)


def _clean(text):
    return "\n".join(
        line.strip()
        for line in text.strip().splitlines()
        if not line.lstrip().lower().startswith("unique id:")
    )


def _read_set(xml):
    items = verify(xml.encode("utf-8")).find("Items")
    if items is None:
        return None, None, {}, {}
    selected = items.get("activeItemSet", "1")
    sets = items.findall("ItemSet")
    matches = [s for s in sets if s.get("id") == selected]
    if sets and len(matches) != 1:
        raise ValueError("Missing or ambiguous active item set.")
    current = matches[0] if sets else items
    weapon = current.get("weaponSet") or items.get("weaponSet")
    if not weapon:
        weapon = "2" if current.get("useSecondWeaponSet") == "true" else "1"
    by_id, slots = {}, {}
    for item in items.findall("Item"):
        i = int(item.get("id", "0"))
        if i in by_id:
            raise ValueError("Duplicate inventory item ID.")
        by_id[i] = _clean(item.text or "")
    for slot in current.findall("Slot"):
        name = slot.get("name")
        if not name or not name.strip() or name.startswith("Jewel "):
            continue
        if name in slots:
            raise ValueError("Duplicate equipment slot in active item set.")
        slots[name] = int(slot.get("itemId", "0")) or None
    return int(selected), int(weapon), slots, by_id


def equipped_texts(xml: str) -> dict[str, str]:
    """Return actual worn PoB text, keeping crafted fields, not unequipped inventory or seller IDs."""
    _, _, slots, items = _read_set(xml)
    return {slot: items[i] for slot, i in slots.items() if items.get(i)}


# Generated PoB data is a table literal per line. A schema change or incomplete
# series must never silently promote an affix. Group the same way as ItemsTab's
# crafting selector: spawnable on this base, same type and statOrder, descending level.
_MOD = re.compile(
    r'\s*\["([^"]+)"\] = { type = "(Prefix|Suffix)", affix = "[^"]*", (.*?)'
    r'statOrder = { ([^}]+) }, level = (\d+), group = "[^"]+", '
    r"weightKey = { ([^}]+) }, weightVal = { ([^}]+) }"
)
_QUOTED = re.compile(r'"([^"]*)"')
_TAG = re.compile(r"\{([^{}]+)\}")


def _read(path):
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return ""


def _catalog(data):
    bases = defaultdict(dict)
    for path in (data / "Bases").glob("*.lua"):
        for key, block in re.findall(r'itemBases\["([^"]+)"\] = \{(.*?)\n}', _read(path), re.DOTALL):
            name = re.search(r'\bname = "([^"]+)"', block)
            tags = re.search(r"\btags = \{([^}]*)}", block)
            if name and tags:
                bases[name[1]][key] = frozenset(re.findall(r"(\w+) = true", tags[1]))
    mods, series = {}, defaultdict(list)
    for family in ("Item", "Flask", "Charm", "IncursionLimb", "AssassinCoin"):
        rows = []
        for line in _read(data / f"Mod{family}.lua").splitlines():
            if not line.strip() or line.strip().startswith(("--", "return {", "}")):
                continue
            match = _MOD.match(line)
            if not match or "weightMultiplierKey" in line:
                rows = []
                break
            mid, kind, stats, order, level, keys, values = match.groups()
            spawn_tags = _QUOTED.findall(keys)
            numbers = re.findall(r"\d+", values)
            if not spawn_tags or len(numbers) != len(spawn_tags):
                rows = []
                break
            weights = list(zip(spawn_tags, numbers, strict=True))
            rows.append((mid, (family, kind, order), int(level), _QUOTED.findall(stats), weights))
        for mid, group, level, stats, weights in rows:
            mods[family, mid] = group, level, stats
            series[group].append((level, stats, weights))
    return bases, mods, series


def _affix(kind, raw, family, tags, catalog):
    flags = _TAG.findall(raw)
    mid = _TAG.sub("", raw).strip()
    out = {"kind": kind, "id": mid, "tier": None}
    for flag in flags:
        if flag.startswith("range:"):
            try:
                fractions = [float(s) for s in flag[6:].split(",")]
            except ValueError:
                continue
            if all(0 <= f <= 1 for f in fractions):
                out["rollFractions"] = fractions
        else:
            out.setdefault("flags", []).append(flag)
    _, mods, series = catalog
    known = mods.get((family, mid))
    if not known or known[0][1] != kind:
        return out
    group, level, stats = known
    out.update(modLevel=level, ranges=stats)
    if not tags:
        return out
    pool = [
        (lv, lines)
        for lv, lines, weights in series[group]
        if next((int(v) for key, v in weights if key in tags), 0) > 0
    ]
    if (level, stats) in pool and len({lv for lv, _ in pool}) == len(pool):
        tier = 1 + sum(lv > level for lv, _ in pool)
        out.update(tier=tier, tierCount=len(pool))
        if tier > 1:
            out["topTierRanges"] = max(pool)[1]
    return out


def _describe(slot, text, catalog):
    bases = catalog[0]
    lines = text.splitlines()
    if len(lines) < 2 or not lines[0].startswith("Rarity:"):
        return {"potential": ["unrecognised_item_text"]}
    rarity = lines[0].split(":", 1)[1].strip().upper()
    name = lines[1]
    base = None
    titled = rarity in ("RARE", "UNIQUE", "RELIC") and len(lines) > 2 and ":" not in lines[2]
    if titled:
        base = lines[2]
    elif rarity == "NORMAL":
        base = name
    elif rarity == "MAGIC":
        matches = [n for n in bases if f" {n} " in f" {name} "]
        if matches:
            longest = max(matches, key=len)
            if all(n in longest for n in matches):
                base = longest
    fields, mods = defaultdict(list), []
    for line in lines[3 if titled else 2 :]:
        key, sep, value = line.partition(": ")
        if "Implicits" not in fields and sep and not key.startswith("{"):
            fields[key].append(value)
        elif line:
            mods.append(line)
    tags_by_id = bases.get(base, {})
    tags = (
        tags_by_id.get(fields["Base Type Id"][0])
        if fields["Base Type Id"]
        else (next(iter(tags_by_id.values())) if len(set(tags_by_id.values())) == 1 else None)
    )
    family = {
        "Charm": "Charm",
        "Flask": "Flask",
        "Arm": "IncursionLimb",
        "Leg": "IncursionLimb",
        "Prospero's": "AssassinCoin",
    }.get(slot.split()[0], "Item")
    affixes, potential = [], []
    for kind in ("Prefix", "Suffix"):
        for raw in fields[kind]:
            if raw == "None":
                potential.append(f"unassigned_{kind.lower()}")
            else:
                affixes.append(_affix(kind, raw, family, tags, catalog))
    if any(a["tier"] is None for a in affixes) or (not affixes and rarity in ("RARE", "MAGIC")):
        potential.append("unverified_affix_tiers")
    if any((a["tier"] or 0) > 1 for a in affixes):
        potential.append("higher_tiers_on_base")
    if any(f < 1 for a in affixes for f in a.get("rollFractions", [])):
        potential.append("variable_rolls_below_upper_bound")
    runes = [None if rune == "None" else rune for rune in fields["Rune"]]
    sockets = [s for row in fields["Sockets"] for s in row.split()]
    if None in runes:
        potential.append("empty_rune_socket")
    if sockets.count("S") != len(runes):
        potential.append("unconfirmed_rune_occupancy")
    details = {
        "name": name,
        "base": base,
        "rarity": rarity,
        "sockets": sockets,
        "runes": runes,
        "affixes": affixes,
        "potential": potential,
        "modifiers": mods,
        "corrupted": "Corrupted" in mods,
        "mirrored": "Mirrored" in mods,
    }
    for source, key in (
        ("Item Level", "itemLevel"),
        ("Quality", "quality"),
        ("CatalystQuality", "catalystQuality"),
        ("Implicits", "implicitCount"),
    ):
        value = fields.get(source, [""])[0].strip("+%")
        details[key] = int(value) if re.fullmatch(r"[0-9]{1,6}", value) else None
    if fields["Catalyst"]:
        details["catalyst"] = fields["Catalyst"][0]
    return details


def audit_inventory(xml: str, home: Path, *, staged: dict[str, str] | None = None) -> dict:
    """Describe only equipment references on the current item set, including inactive weapon sets."""
    selected, weapon, slots, items = _read_set(xml)
    staged = {} if staged is None else staged
    for slot, raw in staged.items():
        if slot not in slots:
            raise ValueError("Staged slot is not present in the selected item set.")
        if not isinstance(raw, str) or not re.match(r"^Rarity: [A-Za-z]+\n\S", _clean(raw)):
            raise ValueError("Expected complete English PoB item text for the staged slot.")
    catalog = _catalog(Path(home) / "Data")
    rows = []
    for slot in dict.fromkeys((*_CORE, *slots)):
        i = slots.get(slot)
        state = "not_listed" if slot not in slots else "empty"
        if i:
            state = "equipped" if items.get(i) else "missing"
        row = {"slot": slot, "itemId": i, "state": state}
        if slot.startswith("Weapon "):
            row["weaponSet"] = 2 if slot.endswith(" Swap") else 3 if slot.endswith(" Set 3") else 1
        if slot in staged:
            row.update(itemId=None, previousItemId=i, state="equipped", staged=True)
            row.update(_describe(slot, _clean(staged[slot]), catalog))
        elif state == "equipped":
            row.update(_describe(slot, items[i], catalog))
        rows.append(row)
    return {
        "itemSet": selected,
        "weaponSet": weapon,
        "slots": rows,
        "coverage": {
            s: [r["slot"] for r in rows if r["state"] == s]
            for s in ("equipped", "empty", "missing", "not_listed")
        },
        "notes": [
            "Slots reflect XML assignments. Empty slots may be locked or shared. Verify in PoB.",
            (
                "Tiers are inferred only for identified PoB affixes in a unique base spawn series. "
                "Roll fractions and ranges are before scaling. Unknown tiers are null."
            ),
            "Potential flags inspection targets. Check craftability, prices and measured gains separately.",
        ],
    }
