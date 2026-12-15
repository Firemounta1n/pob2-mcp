-- Snapshot only the active build. Do not call SaveDB or BuildRaw on live objects.
local function heroSnapshot(b)
    if not (b and b.spec and b.calcsTab and b.calcsTab.mainOutput) then
        return {error="no_build"}
    end
    local env = b.calcsTab.mainEnv
    local effect = env.player.mainSkill.activeEffect
    local h = {
        build=b.buildName, view=b.viewMode, level=b.characterLevel, class=b.spec.curClassName,
        ascendancy=b.spec.curAscendClassName, lastLeague=b.importTab.lastLeague,
        unsaved=not not b.unsaved, revision=b.outputRevision,
        weaponSet=env.weaponSet, itemSet=b.itemsTab.activeItemSetId,
        skillSet=b.skillsTab.activeSkillSetId, tree=b.treeTab.activeSpec,
        treeVersion=b.spec.treeVersion, config=b.configTab.activeConfigSetId,
        group=b.mainSocketGroup, skill=effect.grantedEffect.name, skillLevel=effect.level,
        bannerPlanted=not not b.configTab.input.bannerPlanted,
        enemyShocked=not not b.configTab.input.conditionEnemyShocked,
    }
    local result = {hero=h, equipment={}, skills={}, passives={}, configs={}, stats={}, sets={}, inventory={}}
    for key, sets in pairs({tree=b.treeTab.specList, items=b.itemsTab.itemSets,
            skills=b.skillsTab.skillSets, config=b.configTab.configSets}) do
        local list = {}
        for id, entry in pairs(sets) do table.insert(list, {id=id, title=entry.title}) end
        table.sort(list, function(x,y) return x.id < y.id end)
        result.sets[key] = list
    end
    for _, id in ipairs(b.itemsTab.itemOrderList) do
        local item = b.itemsTab.items[id]
        table.insert(result.inventory, {id=id, name=item.name, base=item.baseName})
    end
    for key, value in pairs(b.calcsTab.mainOutput) do
        if type(key) == "string" and (type(value) == "boolean" or
            (type(value) == "number" and math.abs(value) < math.huge)) then
            result.stats[key] = value
        end
    end
    for name, slot in pairs(b.itemsTab.slots) do
        local item = b.itemsTab.items[slot.selItemId]
        if item then
            local text = (item.raw or ""):gsub("\nUnique ID:[^\n]*", "")
            result.equipment[name] = {id=item.id, name=item.name, base=item.baseName, rarity=item.rarity,
                active=slot.active, node=slot.nodeId, text=text}
        end
    end
    for idx, group in ipairs(b.skillsTab.socketGroupList) do
        local row = {group=idx, enabled=group.enabled, slot=group.slot, gems={},
            set1=group.set1 ~= false, set2=group.set2 ~= false, set3=group.set3 ~= false,
            main=group.mainActiveSkill, fullDPS=group.includeInFullDPS}
        for j, gem in ipairs(group.gemList) do
            row.gems[j] = {name=gem.nameSpec, level=gem.level, quality=gem.quality,
                enabled=gem.enabled, part=gem.skillPart, count=gem.count,
                statSet=gem.statSet and gem.statSet.index, corrupted=gem.corrupted}
        end
        result.skills[idx] = row
    end
    for id, node in pairs(b.spec.allocNodes) do
        table.insert(result.passives, {id=id, name=node.dn, type=node.type,
            set=node.allocMode, stats=node.sd, granted=node.isGrantedPassive,
            attributes=node.isAttribute and b.spec:GetUnlockedAttributeListForNodeId(id) or nil})
    end
    table.sort(result.passives, function(x,y) return x.id < y.id end)
    for _, id in ipairs(b.configTab.configSetOrderList) do
        local cfg, inputs = b.configTab.configSets[id], {}
        for k, v in pairs(cfg.input) do
            if type(v) == "boolean" or type(v) == "number" or k == "enemyIsBoss" then
                inputs[k] = v
            end
        end
        table.insert(result.configs, {id=id, title=cfg.title, inputs=inputs})
    end
    return result
end
