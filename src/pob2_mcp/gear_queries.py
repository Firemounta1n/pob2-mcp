"""Build alternative PoB trade arguments from verified local data. No account or network access."""

import math
import re
from collections import Counter, defaultdict
from pathlib import Path
from xml.etree.ElementTree import ParseError

from .filters import SlotFilter
from .item_filters import ItemFilters
from .market import CURRENCIES, DEFAULT_PAGES
from .runtime import Runtime
from .trade_catalog import _load, _read, _verified, manifest

_SLOT = {
    "Body Armour": "Chest",
    "Helmet": "Helmet",
    "Gloves": "Gloves",
    "Boots": "Boots",
    "Amulet": "Amulet",
    "Belt": "Belt",
    "Ring 1": "Ring",
    "Ring 2": "Ring",
    "Ring 3": "Ring",
    "Flask 1": "LifeFlask",
    "Flask 2": "ManaFlask",
}
_WEAPON = re.compile(r"Weapon [12](?: Swap| Set [1-9]\d*)?")
_FLAT = re.compile(r"adds # to # (physical|cold|fire|lightning) damage( to attacks)?")
_NUM = re.compile(r"[+]?\d+(?:\.\d+)?")
_RANGE = re.compile(r"\((\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)\)")
_GUARD = re.compile(
    r"#% to (?:fire|cold|lightning|chaos|all elemental) resistances?$|"
    r"# to (?:maximum life|maximum mana|intelligence|dexterity|strength|spirit|all attributes)$"
)


def _weapon_labels(home):
    # Resolve exact item names, including shields/quivers. Do not guess by suffix.
    _, files = manifest(_read(home, "manifest.xml"))
    labels = defaultdict(set)
    for name in files:
        if not re.fullmatch(r"Data/Bases/[a-zA-Z0-9_]+\.lua", name):
            continue
        data = _verified(home, files, name).decode("utf-8-sig")
        for base, kind in re.findall(r'\n\tname = "([^"\n]+)",\n\ttype = "([^"\n]+)",', data):
            label = kind.replace("Two Hand", "2H").replace("One Hand", "1H").replace(" ", "")
            labels[base].add(label)
    return {base: next(iter(names)) for base, names in labels.items() if len(names) == 1}


def _key(text):
    return " ".join(text.casefold().removesuffix(" (local)").removesuffix(" (charm)").split())


def _index(entries, hints):
    """Refuse duplicate IDs, ambiguous labels, option IDs and unknown numeric predicates."""
    counts = Counter(k for k, _, _ in entries)
    grouped = defaultdict(dict)
    for key, text, kind in entries:
        label = _key(text)
        if (
            kind != "explicit"
            or counts[key] != 1
            or len(key) > 100
            or not re.fullmatch(r"explicit\.[a-zA-Z0-9_.]+", key)
            or not (label.count("#") == 1 or _FLAT.fullmatch(label))
        ):
            continue
        for cat in hints.get(key, ()):
            table = grouped[cat]
            table[label] = None if label in table else key
    return grouped


def _roll(line):
    """Only approximate a minimum for a search. Never estimate the item's impact here."""
    if "{custom}" in line or "{rune}" in line or "{enchant}" in line:
        return None, None
    tags = re.search(r"{range:([0-9.,]+)}", line)
    clean = re.sub(r"{[^{}]*}", "", line).strip()
    if not clean or "-" in _RANGE.sub("", clean):
        return None, None
    ratios = iter(tags[1].split(",") if tags else ())

    def resolve(m):
        ratio = float(next(ratios, "0"))
        if not 0 <= ratio <= 1:
            raise ValueError
        return str(float(m[1]) + ratio * (float(m[2]) - float(m[1])))

    try:
        resolved = _RANGE.sub(resolve, clean)
        values = [float(v) for v in _NUM.findall(resolved)]
    except ValueError:
        return None, None
    if not values or not all(0 <= v <= 1e9 for v in values):
        return None, None
    label = _key(_NUM.sub("#", resolved))
    if len(values) != (2 if _FLAT.fullmatch(label) else 1):
        return None, None
    return label, sum(values) / len(values)


def _observed(lines, table, effects):
    impact = {}
    for entry in effects:
        value = entry.get("valuePercent")
        if (
            entry.get("variant") != "without"
            or type(value) not in (int, float)
            or not math.isfinite(value)
        ):
            continue
        label, _ = _roll(entry.get("label") or "")
        if label:
            impact[label] = max(impact.get(label, value), value)
    rolls = {}
    start = next(
        (
            i + 1 + int(m[1])
            for i, line in enumerate(lines)
            if (m := re.fullmatch(r"Implicits: (\d{1,4})", line))
        ),
        0,
    )
    for line in lines[start:]:
        label, value = _roll(line)
        if value and table.get(label) and impact.get(label, 0) >= 0:
            rolls[label] = max(rolls.get(label, 0), value)
    return sorted(rolls, key=lambda x: -impact.get(x, 0)), rolls, impact


def _plans(slot, category, lines, table, effects, common, peers, pseudos):
    labels, rolls, impact = _observed(lines, table, effects)
    guards = [label for label in labels if _GUARD.fullmatch(label)]
    principal = [label for label in labels if label not in guards]
    plans, seen = [], set()

    def add(purpose, chosen, use_totals=False):
        if not chosen:
            return
        stats = {
            (pseudos.get(label, table[label]) if use_totals else table[label]): {
                "min": max(0.01, round(rolls[label] * 0.8, 2))
                if not label.startswith("# to level of ")
                else max(1, round(rolls[label]))
            }
            for label in chosen
        }
        signature = tuple(sorted((key, bounds["min"]) for key, bounds in stats.items()))
        if signature in seen:
            return
        seen.add(signature)
        spec = SlotFilter(category=category, stats=stats)
        plans.append(
            {
                "purpose": purpose,
                "tool": "pob_trade_filters",
                "arguments": {**common, "filters": {slot: spec.model_dump(exclude_none=True)}},
                "terms": [{"stat": label, "valuePercent": impact.get(label)} for label in chosen],
            }
        )

    # The first route follows measured value. The next ones relax individual requirements
    # to let a second purchase restore them. These are never passed to PoB as hard rules.
    add("measured" if labels and impact.get(labels[0], 0) > 0 else "similar", labels[:3])
    # Keep a route for stat gates that can have a zero damage delta until the
    # moment an item or skill becomes unusable. Also leave room for pair searches.
    requirements = [s for s in guards if s != "# to maximum mana"]
    add("preserve_defences_and_requirements", requirements[:5] or guards[:3], use_totals=True)
    add("allow_compensation_elsewhere", principal[:2])
    if principal and guards:
        add("balanced", principal[:1] + guards[:1], use_totals=True)
    priority = [
        s
        for s in labels
        if s.startswith("# to level of ")
        or s
        in (
            "# to spirit",
            "#% increased movement speed",
            "#% increased attack speed",
            "#% increased cast speed",
            "#% increased skill speed",
        )
    ]
    if priority:
        anchor = next((s for s in labels if s not in priority), None)
        add("skill_levels_or_tempo", priority[:3] + ([anchor] if anchor else []), use_totals=True)
    if category.startswith("armour."):
        hybrid = "#% increased armour and evasion"
        pure = next(
            (s for s in labels if s in ("#% increased armour", "#% increased evasion rating")), None
        )
        if pure and hybrid not in labels and table.get(hybrid) and impact.get(hybrid, 0) >= 0:
            rolls[hybrid] = rolls[pure]
            add("alternative_armour_evasion", [hybrid] + requirements[:4], use_totals=True)
    flat = [label for label in principal if _FLAT.fullmatch(label)]
    if flat:
        main = flat[0]
        suffix = _FLAT.fullmatch(main)[2] or ""
        # A stronger roll already worn in the twin ring slot makes a useful second
        # target. Do not copy weapon values to jewellery, or assume damage scaling.
        for peer in peers:
            _, other_rolls, _ = _observed(peer.splitlines()[1:], table, [])
            for label, amount in other_rolls.items():
                if _FLAT.fullmatch(label):
                    rolls[label] = max(rolls.get(label, 0), amount)
        for element in ("physical", "cold", "fire", "lightning"):
            other = f"adds # to # {element} damage{suffix}"
            if other != main and table.get(other) and impact.get(other, 0) >= 0:
                # This is a new hypothesis, not evidence that a different element scales.
                rolls.setdefault(other, rolls[main])
                add("alternative_flat_" + element, [main, other] + guards[:1], use_totals=True)
    return plans


def _total_filters(entries):
    # QueryMods does not assign pseudo totals to categories. Only substitute for
    # a matching, category-verified explicit property on an equipped item.
    counts = Counter(k for k, text, kind in entries if kind == "pseudo" and text.count("#") == 1)
    names = {
        f"#% to {element} resistance": element + "_resistance"
        for element in ("fire", "cold", "lightning", "chaos")
    }
    names.update({f"# to {attr}": attr for attr in ("strength", "dexterity", "intelligence")})
    names.update({"# to maximum life": "life", "# to maximum mana": "mana"})
    return {
        label: key for label, name in names.items() if counts[key := "pseudo.pseudo_total_" + name] == 1
    }


def _unique_plans(lines, common):
    """Same unique only. A matching name is insufficient proof of a matching variant."""
    if len(lines) < 3 or any(":" in line for line in lines[1:3]):
        return []
    plans = []
    for corrupt in ("Corrupted" in lines, "Corrupted" not in lines):
        try:
            spec = ItemFilters(name=lines[1], base=lines[2], rarity="unique", corrupted=corrupt)
        except ValueError:
            return []
        plans.append(
            {
                "purpose": "same_unique_corrupted" if corrupt else "same_unique_uncorrupted",
                "tool": "pob_trade_items",
                "arguments": {
                    "filters": spec.model_dump(exclude_none=True, exclude_defaults=True),
                    "currency": common["currency"],
                    "budget": common["budget"],
                    "pages": common["pages"],
                },
            }
        )
    return plans


def gear_queries(
    home: Path,
    texts: dict[str, str],
    slots: list[str],
    effects: list[dict],
    budget: float,
    currency: str,
    *,
    weights=None,
) -> dict:
    """Return argument fragments, never plans, purchases or proof of coverage."""
    slots = list(dict.fromkeys(slots))
    weights = {"TotalDPS": 1.0} if weights is None else weights
    if currency not in CURRENCIES or not math.isfinite(budget) or not 0 <= budget <= 1e9:
        raise ValueError("Provide a non-negative budget and a supported trade currency.")
    if not (1 <= len(weights) <= 8) or any(
        not re.fullmatch(r"[A-Za-z0-9_]{1,64}", key) or not 0 < value <= 1000
        for key, value in weights.items()
    ):
        raise ValueError("Supply one to eight positive PoB weights up to 1000.")
    common = {"budget": budget, "currency": currency, "pages": DEFAULT_PAGES, "weights": weights}
    weapons, categories, table, pseudos = {}, {}, {}, {}
    try:
        runtime = Runtime(home)
        entries, hints, matches, meta = _load(runtime)
        categories = {label: cat for cat, labels in hints.items() for label in labels}
        table = _index(entries, matches)
        pseudos = _total_filters(entries)
        if any(_WEAPON.fullmatch(s) for s in slots):
            weapons = _weapon_labels(runtime.home)
    except (ValueError, OSError, ParseError, AttributeError, KeyError):
        meta = {"warnings": ["Unverified local PoB data. No inferred filters for unknown categories."]}

    rows = []
    for slot in slots:
        lines = texts.get(slot, "").strip().splitlines()
        label = _SLOT.get(slot)
        if re.fullmatch(r"Charm [1-9]\d*", slot):
            label = "Charm"
        rarity = lines[0].removeprefix("Rarity: ").casefold() if lines else ""
        if _WEAPON.fullmatch(slot):
            index = 2 if rarity in ("rare", "unique") else 1
            label = weapons.get(lines[index]) if len(lines) > index else None
        cat = categories.get(label)
        plans, notes = [], []
        if not lines:
            status = "empty"
        elif not budget:
            status = "no_budget"
        elif rarity == "unique":
            status = "review_unique"
            plans = _unique_plans(lines, common)
            notes.append(
                "Match the unique, base, required variant, granted skills and sockets. Compare higher "
                "rolls of measured affixes against corruption changes. Replay the full item in PoB."
            )
        elif not cat or rarity not in ("normal", "magic", "rare"):
            status = "unverified"
            notes.append("Confirm the slot, item type and category before searching.")
        else:
            local = [e for e in effects if e.get("slot") == slot]
            peers = [
                raw
                for other, raw in texts.items()
                if other != slot
                and label == "Ring"
                and _SLOT.get(other) == label
                and raw.startswith(("Rarity: Rare", "Rarity: RARE"))
            ]
            plans = _plans(slot, cat, lines[1:], table.get(cat, {}), local, common, peers, pseudos)
            status = "prepared" if plans else "weighted_only"
            if any(_FLAT.fullmatch(t["stat"]) for p in plans for t in p["terms"]):
                notes.append("Flat damage ranges use an approximate mean filter. Check both endpoints.")
            plans.append(
                {
                    "purpose": "native_weights",
                    "tool": "pob_trade_weights",
                    "arguments": {**common, "slots": [slot]},
                }
            )
        rows.append(
            {"slot": slot, "category": cat, "status": status, "directions": plans, "notes": notes}
        )

    return {
        "submitted": False,
        "catalog": meta,
        "slots": rows,
        "instructions": (
            "Drafts only. For pob_trade_items add the verified league only. For other tools add "
            "the same live or character build, context_id and rules from pob_context. "
            "Use weights with positive baselines. Floors start at 80% of observed rolls, preserving "
            "observed skill levels. Hybrid armour uses the pure armour or evasion roll as a hint. Alternative "
            "damage searches use stronger ring rolls and reuse the main roll for absent types. "
            "These are search hypotheses, not mandatory affixes. Verify category "
            "hints, total spend, actual listings, lost mechanics and all goals before recommending."
        ),
    }
