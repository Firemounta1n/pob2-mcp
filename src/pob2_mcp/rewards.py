"""Resolve quest choices for native 0.27 and 0.28 trees and legacy 0.26 configuration.

PassiveSkills.PassiveSkillGraphId and override Id from the RePoE PoE2 dat export
(1.0.0.4.3). The 0.26 fallback maps only stat-equivalent configuration options.
Never infer completion from level, map progression or a default option.
"""


def native_quests(version: str) -> bool:
    return version.startswith(("0.27.", "0.28."))


FIXED = {
    34570: "Beira",
    46213: "King In The Mists",
    17386: "Candlemass",
    49308: "Sisters of Garukhan Shrine",
    14354: "Ignagduk",
    49123: "Blackjaw",
    9654: "Silent Hall",
    # The 0.26.0 controls still use the old Interlude labels for these two stats.
    48343: "Molten Shrine",  # Act 5 Waterwheel vial, 5% increased maximum life
    55625: "Lythara",  # Act 5 Gemcrust Skull, +40 Spirit
}
# Option order matches the supported PoB2 build. A null or unknown override
# cannot select an option. No Seven Pillars / Qimah bonus exists in 1.0.
CHOICES = {
    22820: ("Medallion", ("MedallionSerpentActive____", "MedallionHyenaActive")),
    52660: ("Venom Draught", ("SnakeLadyPotionUsed1", "SnakeLadyPotionUsed2", "SnakeLadyPotionUsed3")),
    61963: ("Tribal Medicine", ("Act4KaomTotemUsed", "Act4RakiataTotemUsed")),
    30762: ("Tawhoa's Test", ("Tattoo1Used", "Tattoo1_2Used")),
    61559: ("Tasalio's Test", ("Tattoo2Used", "Tattoo2_2Used")),
    7855: ("Ngamahu's Test", ("Tattoo3Used", "Tattoo3_2Used_")),
    64768: ("Goddess of Justice", ("JusticeScaleActive1_", "JusticeScaleActive2")),
}
BOONS = {44745, 7753, 57906}
QUEST_NODES = FIXED.keys() | CHOICES.keys() | BOONS


def legacy_quest_config(root):
    """Detect old saved choices without corresponding allocations in the active tree."""
    if not any(n.get("name", "").startswith("quest") for n in root.iter("Input")):
        return False
    tree = root.find("Tree")
    if tree is None:
        return True
    index = tree.get("activeSpec", "1")
    for i, spec in enumerate(tree.findall("Spec"), 1):
        if str(i) == index:
            nodes = spec.get("nodes", "").split(",")
            return not any(str(node) in nodes for node in QUEST_NODES)
    return False


def quest_variants(passives):
    """Return one-based option indices for allocated quest nodes with known API IDs."""
    overrides = passives.get("skill_overrides") or {}
    hashes = {x for x in (passives.get("hashes") or []) if type(x) is int}
    variants = {}
    for key, (_, choices) in CHOICES.items():
        if key not in hashes or not isinstance(overrides, dict):
            continue
        entry = overrides.get(str(key))
        variant = entry.get("id") if isinstance(entry, dict) else None
        for index, suffix in enumerate(choices, 1):
            if variant == "QuestFlagRewardPassive" + suffix:
                variants[str(key)] = index
    return variants


def quest_rewards(passives):
    """Legacy controls only. Never apply these on top of a native quest tree."""
    lines = passives.get("quest_stats") or []
    if any(not isinstance(line, str) or "Broken Boss Faces" not in line for line in lines):
        return {"source": "quest_stats", "mapped": {}, "unresolved": []}
    hashes = {x for x in (passives.get("hashes") or []) if type(x) is int}
    mapped = {name: True for key, name in FIXED.items() if key in hashes}
    unresolved = []
    variants = quest_variants(passives)
    for key, (name, _) in CHOICES.items():
        if key not in hashes:
            continue
        if str(key) in variants:
            mapped[name] = variants[str(key)]
        else:
            unresolved.append(name)
    if hashes.intersection(BOONS):
        unresolved.append("Expedition boon")
    return {"source": "passive_hashes", "mapped": mapped, "unresolved": unresolved}
