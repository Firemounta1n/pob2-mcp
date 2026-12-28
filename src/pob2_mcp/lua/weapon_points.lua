-- Detached analysis only. Mirror Build:EstimatePlayerProgress without calling
-- it here, since the UI routine may change an auto-levelled character.
local function weaponPoints(b)
    local total, asc, secondary, _, first, second, third = b.spec:CountAllocNodes()
    local rawCommon = total - first - second - third
    local rawUsed = rawCommon + math.max(first, second, third)
    -- CountAllocNodes excludes free masteries from total, but its per-set
    -- counters include every node with an allocMode, even ascendancy grants.
    -- Only subtract nodes that actually contributed to the normal total.
    local paid = {0, 0, 0}
    for _, node in pairs(b.spec.allocNodes) do
        local set = node.allocMode
        if paid[set] and node.type ~= "ClassStart" and node.type ~= "AscendClassStart"
            and node.isFreeAllocate == nil and not node.ascendancyName then
            paid[set] = paid[set] + 1
        end
    end
    local common = total - paid[1] - paid[2] - paid[3]
    local used = common + math.max(paid[1], paid[2], paid[3])
    local output = b.calcsTab.mainOutput
    local extra = output.ExtraPoints or 0
    local converted = output.PassivePointsToWeaponSetPoints or 0
    local cap = b.maxWeaponSets + converted

    -- The UI shows the level-100 ceiling. Also report a level-specific budget
    -- using PoB's act milestones. Quest completion itself is not recorded here.
    local level, quests = b.characterLevel, 0
    for _, act in ipairs(b.acts) do
        if level < act.level then break end
        quests = act.questPoints
    end
    local limit = level - 1 + quests + extra
    -- The UI can display set III merely because it was selected or allocated.
    -- Keep the actual passive grant separate for legality checks.
    local modDB = b.calcsTab.mainEnv.modDB
    local unlocked = modDB:Flag(nil, "AdditionalWeaponSet") and 3 or 2
    return {
        sets=math.max(b.itemsTab:GetWeaponSetCount(), third > 0 and 3 or 2),
        unlockedSets=unlocked, bySet=paid, cap=cap,
        common=common, used=used, limit=limit, free=limit-used,
        native={bySet={first, second, third}, common=rawCommon, used=rawUsed},
        level=level, autoLevel=not not b.characterLevelAutoMode,
        questPoints=quests, extraPoints=extra, converted=converted,
        maxLimit=99+b.maxWeaponSets+extra, ascendancy=asc, secondaryAscendancy=secondary,
    }
end
