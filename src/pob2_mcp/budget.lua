-- Reconstruct each mixed purchase on its own detached build. Always validate
-- the final skill group objects and actual allocated paths, not their labels.
local function evaluateBudget(b, q, changes, full)
    if not b.abortSave then return {error="detached_budget_required"} end
    local groups, spec = b.skillsTab.socketGroupList, b.spec
    local old, unknown, gear, supports, skills = {}, {}, {}, {}, {}
    local oldSlots, expected, refs, active = {}, {}, {}, {}
    for id,n in pairs(spec.allocNodes) do old[id]=n.allocMode or 0 end
    for i,g in ipairs(groups) do refs[i]={obj=g,source=g.source,slot=g.slot} end
    for key,slot in pairs(b.itemsTab.slots) do
        if (slot.selItemId or 0)>0 then oldSlots[key]=slot.selItemId end
    end
    for _,c in ipairs(changes) do
        if c.op=="skill" then
            local g=groups[c.group]
            local gem=g and g.gemList[c.gem]
            local gd=gem and gem.gemData and gem.gemData.grantedEffect
            if not gd or not gem.enabled or not g.enabled or gd.hidden or gd.fromItem or gd.fromTree
                or gem.fromItem or gem.fromTree then
                return {error="unavailable_gem"}
            end
            -- Meta groups can contain multiple active gems before the first support.
            -- Reject changing the role of any slot, even in mixed equipment trials.
            if gd.support then
                if not c.name or c.gem==1 then return {error="support_name_required"} end
            else
                if c.name then return {error="active_gem_name_forbidden"} end
                active[c]=gem
            end
            skills[#skills+1]=c
        elseif c.op=="equip" then
            local item=b.itemsTab.items[oldSlots[c.slot]]
            if item then
                for _,field in ipairs({"implicitModLines","explicitModLines","enchantModLines","runeModLines"}) do
                    for _,line in ipairs(item[field] or {}) do
                        if not line.modList or line.extra or line.disabled then unknown[c.slot]=true end
                    end
                end
            end
            gear[#gear+1]=c
        end
    end
    if #changes>0 then
        local previous=spec.allocMode
        spec.allocMode=0
        local ok,err=pcall(offlineApply,b,{mode="edit",changes=changes})
        spec.allocMode=previous
        if not ok then return {error=type(err)=="table" and err.code or "invalid_budget_change"} end
        for _,c in ipairs(gear) do
            local slot=b.itemsTab.slots[c.slot]
            expected[c.slot]=slot and slot.selItemId or 0
        end
        frame()
    end
    local opts=copyTable(q,true)
    local positions={}
    for i,g in ipairs(b.skillsTab.socketGroupList) do positions[g]=i end
    local function resolve(i)
        local ref=refs[i]
        if ref and ref.obj.source==ref.source and ref.obj.slot==ref.slot then return positions[ref.obj] end
    end
    if q.budgetGroup then
        opts.group=resolve(q.budgetGroup)
        if not opts.group then return {error="lost_trade_group"} end
    end
    if opts.group_sets then
        opts.group_sets={}
        for key,sets in pairs(q.group_sets) do
            local id=resolve(tonumber(key))
            if not id then return {error="lost_trade_group"} end
            opts.group_sets[tostring(id)]=sets
        end
    end
    for _,c in ipairs(skills) do
        local idx=resolve(c.group)
        if not idx then return {error="lost_skill_group"} end
        if not active[c] then
            local mapped=copyTable(c,true)
            mapped.group=idx
            supports[#supports+1]=mapped
        end
    end
    -- checkPlan validates explicit support substitutions. An active level or
    -- quality change is checked separately, since it is not a support.
    local validated=copyTable(gear,true)
    for _,c in ipairs(supports) do validated[#validated+1]=c end
    local result=evaluateAnalysis(b,opts,validated,full)
    if result.error then return result end
    if not q.budgetGroup then
        q.budgetGroup=result.selection.group
        q.combatChecked=opts.combatChecked
    elseif result.selection.group~=opts.group then
        return {error="selection_changed"}
    end
    result.selection.group=q.budgetGroup
    for _,c in ipairs(skills) do
        local idx=resolve(c.group)
        local group=idx and b.skillsTab.socketGroupList[idx]
        local gem=group and group.gemList[c.gem]
        if active[c] and gem~=active[c] then return {error="lost_active_gem"} end
        if not gem or not gem.enabled or gem.errMsg or not group.enabled
           or (c.level and gem.level~=c.level) or (c.quality and gem.quality~=c.quality)
           or (gem.reqLevel or 0)>b.characterLevel then return {error="invalid_gem"} end
    end
    if b.calcsTab.mainEnv.configInput.ignoreJewelLimits then return {error="jewel_limits_disabled"} end
    verifyTradeItems(b,gear,result.issues)
    for key,id in pairs(oldSlots) do
        local slot=b.itemsTab.slots[key]
        if not expected[key] and (not slot or id~=slot.selItemId) then
            return {error="unplanned_item_loss"}
        end
    end
    for key,id in pairs(expected) do
        local slot=b.itemsTab.slots[key]
        if not slot or id==0 or slot.selItemId~=id then return {error="lost_equipment"} end
    end
    result.unknown={}
    for key in pairs(unknown) do result.unknown[#result.unknown+1]=key end
    result.grantedSkills=tradeGrants(b)
    result.allocated,result.refunded={},{}
    local function ordinary(n)
        return n and (n.type=="Normal" or n.type=="Notable" or n.isJewelSocket
            or n.containJewelSocket or n.type=="Socket" or n.isAttribute)
            and not (n.ascendancyName or n.isQuestReward or n.isGrantedPassive or n.isFreeAllocate
                or n.isOnlyWeaponSet or n.charmSocket or n.isMultipleChoiceVariant or n.isMultipleChoice)
    end
    for id,mode in pairs(old) do
        local n=spec.allocNodes[id]
        if n and mode~=(n.allocMode or 0) then return {error="point_pool_changed"} end
        if not n then
            if mode~=0 or not ordinary(spec.nodes[id]) then return {error="unsafe_refund"} end
            result.refunded[#result.refunded+1]=id
        end
    end
    for id,n in pairs(spec.allocNodes) do
        if old[id]==nil then
            if (n.allocMode or 0)~=0 or not ordinary(n) then return {error="unsafe_allocation"} end
            result.allocated[#result.allocated+1]=id
        end
    end
    table.sort(result.allocated)
    table.sort(result.refunded)
    return result
end
