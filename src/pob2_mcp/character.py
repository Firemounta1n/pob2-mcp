"""Import one local PoB2 character into an isolated worker, never into the live editor."""

import hashlib
import json

from .files import sha, verify
from .rewards import native_quests, quest_rewards, quest_variants

SLOTS = {
    "Weapon": "Weapon 1",
    "Offhand": "Weapon 2",
    "Helm": "Helmet",
    "BodyArmour": "Body Armour",
    "Belt": "Belt",
    "Boots": "Boots",
    "Gloves": "Gloves",
    "Amulet": "Amulet",
    "Ring": "Ring 1",
    "Ring2": "Ring 2",
    "Ring3": "Ring 3",
}


def read_cache(runtime, expected=None):
    path = runtime.home / "poe_api_response.json"
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 16 * 1024 * 1024:
        raise ValueError("Expected a regular PoB character cache under 16 MiB.")
    raw = path.read_bytes()
    digest = sha(raw)
    if expected is not None and digest != expected:
        raise ValueError("Character cache changed. Inspect it again.")
    doc = json.loads(raw)
    ch = doc.get("character") if isinstance(doc, dict) else None
    if (
        not isinstance(ch, dict)
        or ch.get("realm") != "poe2"
        or not isinstance(ch.get("name"), str)
        or not isinstance(ch.get("equipment"), list)
        or not all(isinstance(item, dict) for item in ch["equipment"])
        or not isinstance(ch.get("skills"), list)
        or not isinstance(ch.get("passives"), dict)
        or not all(
            ch.get(key)
            for key in ("name", "level", "class", "league", "equipment", "skills", "passives")
        )
    ):
        raise ValueError("Expected one complete PoE2 character, not a character list.")
    return ch, digest, path.stat().st_mtime


def _import_title(text):
    # Mirror the explicit UTF-8 replacements in PoB Modules/Common.lua sanitiseText.
    # Do not accept fuzzy matches or fold arbitrary characters to question marks.
    return text.translate(str.maketrans("äöíó‐‑‒–—―−", "aoio-------"))


def check_equipment(character, equipment):
    for item in character["equipment"]:
        slot = SLOTS.get(item.get("inventoryId"))
        if slot:
            base = item.get("baseType") or item.get("typeLine")
            title = item.get("name")
            names = {v for v in (title, base, f"{title}, {base}") if v}
            names.update({_import_title(v) for v in names if isinstance(v, str)})
            if equipment.get(slot, {}).get("name") not in names:
                raise ValueError(f"Missing or mismatched {slot} after import.")


def passive_coverage(character, xml, loaded=None):
    """Report imported set omissions without granting points or editing the tree."""
    root = verify(xml.encode())
    tree = root.find("Tree")
    data = character["passives"]
    assigned = data.get("specialisations") or {}
    if tree is None or not data.get("hashes") or not isinstance(assigned, dict):
        return {"status": "unavailable"}
    try:
        pos = int(tree.get("activeSpec", "1"))
        if pos < 1:
            return {"status": "unavailable"}
        active = tree.findall("Spec")[pos - 1]

        def ids(node):
            return (
                {int(n) for n in node.get("nodes", "").split(",") if n} if node is not None else set()
            )

        def expected(nodes):
            if not isinstance(nodes, list) or any(type(n) is not int or n < 1 for n in nodes):
                raise ValueError
            return set(nodes)

        actual = ids(active)
        specialised = {f"set{i}": ids(active.find(f"WeaponSet{i}")) for i in (1, 2, 3)}
        common = actual.difference(*specialised.values())
        if loaded is not None:
            if not isinstance(loaded, list) or not loaded:
                return {"status": "unavailable"}
            native = {(p["id"], p.get("set", 0)) for p in loaded}
            common = {n for n in common if (n, 0) in native}
            for i in (1, 2, 3):
                specialised[f"set{i}"] &= {n for n, pool in native if pool == i}
        missing = {"common": sorted(expected(data["hashes"]) - common)}
        for key, values in assigned.items():
            if key not in specialised:
                return {"status": "unavailable"}
            missing[key] = sorted(expected(values) - (specialised[key] & actual))
    except (ValueError, TypeError, IndexError, KeyError, AttributeError):
        return {"status": "unavailable"}
    gaps = {k: v[:256] for k, v in missing.items() if v}
    return {
        "status": "limited" if gaps else "checked",
        "missing": gaps,
        "missingCount": sum(len(v) for v in missing.values()),
        "nativeChecked": loaded is not None,
        "scope": "Cache allocations absent from their imported pools. Check grants and variants. "
        "Do not spend apparent free points until reconciled.",
    }


def inspect_character(runtime, expected=None, *, skill=None, group=None, changes=None, export=False):
    if changes and not expected:
        raise ValueError("Pass the inspected character SHA-256 before simulating changes.")
    ch, digest, modified = read_cache(runtime, expected)
    native = native_quests(runtime.version)
    if native:
        reward_input = {"questVariants": quest_variants(ch["passives"])}
    else:
        rewards = quest_rewards(ch["passives"])
        reward_input = {"rewards": rewards["mapped"]}
    data = runtime.worker(
        {
            "name": "Character",
            "character": ch,
            **reward_input,
            "skill": skill,
            "group": group,
            "export": True,
        }
    )
    if "error" in data:
        raise ValueError(data["error"])
    if native:
        rewards = data.pop("questRewards")
        # Empty Lua tables may serialize as arrays (mapped) or objects (unresolved).
        rewards["mapped"] = rewards["mapped"] or {}
        rewards["unresolved"] = sorted(rewards["unresolved"])
    if data["hero"]["level"] != ch["level"] or data["hero"].get("lastLeague") != ch["league"]:
        raise ValueError("Character level or league changed during import.")
    check_equipment(ch, data["equipment"])
    xml = data.pop("xml")
    verify(xml.encode())
    coverage = passive_coverage(ch, xml, data.get("passives"))
    if changes:
        data = runtime.worker({"name": "Character", "xml": xml, "changes": changes})
        if "error" in data:
            raise ValueError(data["error"])
    read_cache(runtime, digest)
    if export:
        return {"name": "Character", "xml": xml}
    return dict(
        data,
        source="character",
        sha256=digest,
        modified=modified,
        simulated=bool(changes),
        importCoverage=coverage,
        questRewards=rewards,
    )


def compare_equipment(character, saved):
    """Compare item text by equipped slot, ignoring platform line endings."""

    def lines(data, slot):
        return data["equipment"].get(slot, {}).get("text", "").strip().splitlines()

    slots = set(character["equipment"]) | set(saved["equipment"])
    return {
        "savedSha256": saved["sha256"],
        "savedLevel": saved["hero"]["level"],
        "savedLeague": saved["hero"].get("lastLeague"),
        "differentItemText": sorted(key for key in slots if lines(character, key) != lines(saved, key)),
    }


def match_live_character(runtime, expected, hero):
    ch, _, _ = read_cache(runtime, expected)
    if hero["lastLeague"] != ch["league"]:
        raise ValueError("Character and live league differ.")
    # Keep character names out of the bridge, the plan and the tool response.
    runtime.live(
        {
            "mode": "character_match",
            "token": hero["token"],
            "hash": hashlib.sha1(ch["name"].encode()).hexdigest(),
        }
    )
