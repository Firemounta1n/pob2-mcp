"""Translate 1.0 quest passives to PoB2 0.26.0 configuration in detached imports.

PassiveSkills.PassiveSkillGraphId and override Id from the RePoE PoE2 dat export
(1.0.0.4.3). Only stat-equivalent options in Data/QuestRewards.lua are mapped.
Never infer completion from level, map progression or a default option.
"""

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


def quest_rewards(passives):
    lines = passives.get("quest_stats") or []
    if any(not isinstance(line, str) or "Broken Boss Faces" not in line for line in lines):
        return {"source": "quest_stats", "mapped": {}, "unresolved": []}
    hashes = {x for x in (passives.get("hashes") or []) if type(x) is int}
    mapped = {name: True for key, name in FIXED.items() if key in hashes}
    unresolved = []
    overrides = passives.get("skill_overrides") or {}
    for key, (name, choices) in CHOICES.items():
        if key not in hashes:
            continue
        entry = overrides.get(str(key)) if isinstance(overrides, dict) else None
        variant = entry.get("id") if isinstance(entry, dict) else None
        ids = ["QuestFlagRewardPassive" + suffix for suffix in choices]
        if variant in ids:
            mapped[name] = ids.index(variant) + 1
        else:
            unresolved.append(name)
    if hashes.intersection({44745, 7753, 57906}):
        unresolved.append("Expedition boon")
    return {"source": "passive_hashes", "mapped": mapped, "unresolved": unresolved}
