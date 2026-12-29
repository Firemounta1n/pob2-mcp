-- In 0.27 two Goddess of Justice variants share the same display name.
-- Let the native importer allocate quest nodes, then select by API ID only.
local function importTree(b, ch, variants)
    if variants then
        local tree = app.main:LoadTree(latestTreeVersion)
        for key in pairs(ch.passives.skill_overrides) do
            local node = tree.nodes[tonumber(key)]
            if node and node.isQuestReward then ch.passives.skill_overrides[key] = nil end
        end
    end
    b.importTab:ImportPassiveTreeAndJewels(ch)
    for key, index in pairs(variants or {}) do
        local id = tonumber(key)
        local node = b.spec.allocNodes[id]
        local option = node and node.isQuestReward and node.options and node.options[index]
        if not option or not b.spec:SwitchVariantNode(id, option.effectId) then return false end
    end
    return true
end

local function treeRewards(spec, variants)
    local rewards = {source="passive_tree", mapped={}, unresolved={}}
    for id, node in pairs(spec.allocNodes) do
        if node.isQuestReward then
            local name = spec.tree.nodes[id].dn
            if node.isMultipleChoiceVariant then
                local choice = spec.hashOverrides[id]
                if choice then
                    rewards.mapped[name] = choice.variantIndex
                else
                    table.insert(rewards.unresolved, name)
                end
            else
                rewards.mapped[name] = true
            end
        end
    end
    for key, index in pairs(variants) do
        local choice = spec.hashOverrides[tonumber(key)]
        if not choice or choice.variantIndex ~= index then return nil end
    end
    return rewards
end

-- Replacing an item can remove a granted skill and shift the numeric indices
-- of unrelated groups. Track the original group objects for this trial only.
-- Never recover a lost group by matching a name, which can select a duplicate.
local baselineGroup
local function anchorAnalysisGroups(b,q,primary,changes)
    local refs={}
    local function remember(id)
        local group=b.skillsTab.socketGroupList[id]
        if not group then return false end
        refs[id]={group=group,slot=group.slot,source=group.source}
        return true
    end
    if primary and not remember(primary) then return end
    for key in pairs(q.group_sets or {}) do
        if not remember(tonumber(key)) then return end
    end
    for _,id in ipairs(q.disabledGroups or {}) do
        if not remember(id) then return end
    end
    for _,change in ipairs(changes) do
        if change.op=="skill" and not remember(change.group) then return end
    end
    return function()
        local positions={}
        for i,group in ipairs(b.skillsTab.socketGroupList) do positions[group]=i end
        for _,ref in pairs(refs) do
            if not positions[ref.group] or ref.group.slot~=ref.slot or ref.group.source~=ref.source then return end
        end
        local opts=copyTable(q,true)
        if primary then opts.group=positions[refs[primary].group] end
        if q.group_sets then
            opts.group_sets={}
            for key,sets in pairs(q.group_sets) do
                opts.group_sets[tostring(positions[refs[tonumber(key)].group])]=sets
            end
        end
        if q.disabledGroups then opts.disabledGroups={} end
        for i,id in ipairs(q.disabledGroups or {}) do
            opts.disabledGroups[i]=positions[refs[id].group]
        end
        -- PoB's second argument means noRecurse. Never overwrite the original
        -- group on the first pass, since we check the anchors again afterwards.
        local mapped=copyTable(changes)
        for _,change in ipairs(mapped) do
            if change.op=="skill" then change.group=positions[refs[change.group].group] end
        end
        if q.supports then opts.supports=mapped end
        return opts,mapped
    end
end

-- A closed permutation of worn copies is one operation on a disposable build.
-- Release only destinations whose old ID is requested by another destination.
-- Never clear an untouched slot, permit a duplicate ID or change editor behavior.
do
    local sequential = offlineApply
    offlineApply = function(b,q)
        if b.abortSave and request.analysis and request.analysis.modeName=="bundles"
                and q.mode=="edit" and q.changes[1] and q.changes[1].op=="weapon_plan" then
            local plan, balance = q.changes[1], {}
            for _,id in ipairs(plan.refund) do
                local node=b.spec.allocNodes[id]
                if not node then error({code="invalid_weapon_refund"}) end
                local pool=node.allocMode or 0
                balance[pool]=(balance[pool] or 0)+1
            end
            for _,step in ipairs(plan.add) do
                balance[step.set]=(balance[step.set] or 0)-1
            end
            for _,n in pairs(balance) do
                if n~=0 then error({code="weapon_pool_mismatch"}) end
            end
            local reason=applyWeaponPlan(b,plan,{})
            if reason then error({code=reason}) end
            frame()
            local rest={}
            for i=2,#q.changes do rest[#rest+1]=q.changes[i] end
            if #rest==0 then return end
            q={mode="edit",changes=rest}
        end
        if not b.abortSave or not (request.analysis or request.budget)
                or q.mode ~= "edit" or #q.changes < 2 then return sequential(b,q) end
        local assigned, requested, release = {}, {}, {}
        for _,change in ipairs(q.changes) do
            if change.op == "equip" then
                local slot = b.itemsTab.slots[change.slot]
                if not slot or slot.nodeId or assigned[change.slot] then return sequential(b,q) end
                assigned[change.slot] = change
                if change.id and change.id ~= 0 then
                    if requested[change.id] then error({code="duplicate_item"}) end
                    requested[change.id] = change.slot
                end
            end
        end
        for key in pairs(assigned) do
            local id = b.itemsTab.slots[key].selItemId
            if requested[id] and requested[id] ~= key then
                release[#release+1] = {op="equip",slot=key,id=0}
            end
        end
        if #release == 0 then return sequential(b,q) end
        sequential(b,{mode="edit",changes=release})
        sequential(b,q)
        for id,key in pairs(requested) do
            if b.itemsTab.slots[key].selItemId ~= id then error({code="lost_equipment"}) end
        end
    end
end

-- Rebuild the proposed gear on every trial, including row zero. A detached
-- search can only report changes against the original group indices. Reject
-- collateral losses and renumbering instead of guessing by display name.
local function stageEquipment(b,items)
    if not b.abortSave then return nil,"detached_equipment_required" end
    local old,expected,groups,keep,seen={},{},{},{},{}
    for key,slot in pairs(b.itemsTab.slots) do
        if (slot.selItemId or 0)>0 then old[key]=slot.selItemId end
    end
    for i,g in ipairs(b.skillsTab.socketGroupList) do
        groups[i]={obj=g,source=g.source,slot=g.slot}
    end
    for _,c in ipairs(items) do
        local slot=b.itemsTab.slots[c.slot]
        if c.op~="equip" or not slot or slot.nodeId or seen[c.slot] then
            return nil,"invalid_equipment_slot"
        end
        if c.id and c.id~=0 and not b.itemsTab.items[c.id] then return nil,"bad_item" end
        seen[c.slot]=true
        if c.id~=0 then keep[#keep+1]=c end
    end
    local ok,err=pcall(offlineApply,b,{mode="edit",changes=items})
    if not ok then return nil,type(err)=="table" and err.code or "invalid_equipment" end
    for _,c in ipairs(items) do
        local slot=b.itemsTab.slots[c.slot]
        local id=slot and (slot.selItemId or 0)
        if not id or (c.id and c.id~=id) or (not c.id and id==0) then return nil,"lost_equipment" end
        expected[c.slot]=id
    end
    frame()
    local function verify(final)
        for i,ref in pairs(groups) do
            local g=b.skillsTab.socketGroupList[i]
            if g~=ref.obj or g.source~=ref.source or g.slot~=ref.slot then
                return "equipment_changed_group_layout"
            end
        end
        for key,id in pairs(expected) do
            local slot=b.itemsTab.slots[key]
            if not slot or id~=(slot.selItemId or 0) then return "lost_equipment" end
        end
        for key,id in pairs(old) do
            local slot=b.itemsTab.slots[key]
            -- Jewel assignment trials deliberately move passive jewels.
            if not expected[key] and not (final and slot and slot.nodeId and request.jewels)
                and (not slot or id~=slot.selItemId) then return "unplanned_item_loss" end
        end
        local issues={}
        verifyTradeItems(b,keep,issues)
        return issues[1]
    end
    return verify, verify()
end

-- Reconstruct each candidate from the same XML. Never poll a live bridge here.
local function evaluate(changes)
    app.main:SetMode("BUILD", false, request.name, request.xml)
    frame()
    local b = app.main.modes.BUILD
    if app.main.mode ~= "BUILD" or app.main.popups[1] or not b.spec then
        return {error="unsupported_build"}
    end
    b.abortSave = true
    if request.character then
        -- Mirror ImportTab's JSON path. Passive-derived equipment permissions
        -- must be active before importing the off hand.
        local ch = request.character
        if not importTree(b, ch, request.questVariants) then return {error="unsupported_quest_variant"} end
        if request.rewards and next(request.rewards) then
            -- Restore only recognized quest passives on the detached character.
            -- The stock importer has already handled any legacy quest_stats.
            local applied = {}
            for _,quest in ipairs(data.questRewards) do
                local value = request.rewards[quest.Info]
                if value and quest.useConfig then
                    local key = "quest"..quest.Description..quest.Area..quest.Info
                    if quest.Options then value = assert(quest.Options[value]) end
                    b.configTab.input[key] = value
                    applied[quest.Info] = true
                end
            end
            for key in pairs(request.rewards) do
                if not applied[key] then return {error="unsupported_quest_reward"} end
            end
            b.configTab:BuildModList()
            b.configTab:UpdateControls()
        end
        b.calcsTab:BuildOutput()
        b.importTab:ImportItemsAndSkills(ch)
        b.importTab.lastLeague = ch.league
        b.buildFlag = true
        frame()
        -- Use the group numbers of the serialized build, including item skills.
        local xml = assert(b:SaveDB("MCP"))
        app.main:SetMode("BUILD", false, request.name, xml)
        frame()
        b = app.main.modes.BUILD
        b.abortSave = true
        if request.group or request.skill then
            local selected
            for i, group in ipairs(b.skillsTab.socketGroupList) do
                local gem = group.gemList[1]
                if group.enabled and gem and (not request.group or request.group == i)
                    and (not request.skill or request.skill == gem.nameSpec) then
                    if selected then return {error="ambiguous_skill"} end
                    selected = i
                end
            end
            if not selected then return {error="inactive_skill"} end
            b.mainSocketGroup = selected
            b.buildFlag = true
            frame()
        end
    end
    local full,fullError=anchorFullDPS(b,request.analysis)
    if fullError then return {error=fullError} end
    local verifyGear
    if request.afterEquipment then
        local err
        verifyGear,err=stageEquipment(b,request.afterEquipment)
        if err then return {error=err} end
    end
    if request.budget then return evaluateBudget(b,request.analysis,changes or {},full) end
    if request.profiles then return evaluateProfiles(b,request.profiles) end
    if request.market then return evaluateMarket(b,request.market) end
    local stats = b.calcsTab.mainOutput
    local before = {ChaosInoculation=stats.ChaosInoculation,
        MissingChaosResist=stats.MissingChaosResist,ChaosResistTotal=stats.ChaosResistTotal}
    local resolveGroups,primary
    -- A normal replay can also move an item-granted group. Pin the original
    -- selection for gear changes, while still allowing deliberate main-skill edits.
    local bundled=request.analysis and request.analysis.modeName=="bundles"
    local withGear=false
    if bundled and changes then
        for _,change in ipairs(changes) do
            if change.op=="equip" then withGear=true end
        end
    end
    if (request.tradeFinal or full or withGear) and changes and (#changes>0 or changes.add or changes.refund) then
        primary=baselineGroup or request.analysis.group
        if (full or withGear) and not request.tradeFinal and not request.analysis.group and not request.analysis.skill then
            for _,change in ipairs(changes) do
                if change.op=="skill" and change.main then primary=change.group end
            end
        end
        resolveGroups=anchorAnalysisGroups(b,request.analysis,primary,changes)
        if not resolveGroups then return {error="lost_trade_group"} end
    end
    local anchors
    if changes and request.analysis and (request.analysis.modeName=="weapon_check" or
        request.analysis.modeName=="rotation" and request.analysis.treePlan) then
        if changes.add or changes.refund then
            anchors={}
            local ok, err=pcall(applyWeaponPlan,b,changes,anchors)
            if not ok or err then return {error=ok and err or "invalid_weapon_plan"} end
            frame()
        end
    elseif changes and #changes>0 then
        if request.analysis and (request.analysis.modeName=="purchases" or request.analysis.modeName=="rotation") then
            for _,a in ipairs(changes) do
                if a.op=="skill" then
                    local g=b.skillsTab.socketGroupList[a.group]
                    local gem=g and g.gemList[a.gem]
                    local gd=gem and gem.gemData and gem.gemData.grantedEffect
                    if not gd or not gd.support or not gem.enabled or gd.hidden or gd.fromItem
                        or gd.fromTree or gem.fromItem or gem.fromTree then return {error="bad_support_socket"} end
                end
            end
        end
        local ok, err = pcall(offlineApply, b, {mode="edit", changes=changes})
        if not ok then return {error=type(err)=="table" and err.code or "invalid_change"} end
        frame()
    end
    if request.tradeSetup then return tradeSetup(b,request.tradeSetup) end
    if request.analysis then
        local analysis,validated=request.analysis,changes
        if resolveGroups then
            analysis,validated=resolveGroups()
            if not analysis then return {error="lost_trade_group"} end
        end
        local result = evaluateAnalysis(b, analysis, validated, full)
        if verifyGear and not result.error then
            local err=verifyGear(true)
            if err then return {error=err} end
        end
        if request.jewels and not result.error then result=evaluateJewels(b,request.jewels,result,changes) end
        if anchors then result.anchors=anchors end
        if request.tradeFinal and not result.error then result.grantedSkills=tradeGrants(b) end
        if (request.tradeFinal or full or bundled) and request.bundles and not result.error
                and not resolveGroups and (not changes or #changes==0) then
            baselineGroup=result.selection.group
        end
        if resolveGroups and not result.error then
            local after=resolveGroups()
            if not after or primary and result.selection.group~=after.group then return {error="lost_trade_group"} end
            if primary and result.selection.group~=primary then
                result.resolvedGroup=result.selection.group
                result.selection.group=primary
                if result.facts then result.facts.group=primary end
            end
        end
        if request.tradeFinal and not result.error and changes and #changes>0 then
            verifyTradeItems(b,changes,result.issues)
        elseif bundled and withGear and not result.error then
            -- A normal replay should expose the same parsing gaps as the strict
            -- equipment pass, but keep the useful partial stats for diagnosis.
            local gear,issues,unknown,augments={},{},{},{}
            for _,change in ipairs(changes) do
                if change.op=="equip" and change.id~=0 then gear[#gear+1]=change end
            end
            if #gear>0 then verifyTradeItems(b,gear,issues,unknown,augments) end
            if #issues>0 then result.issues=issues end
            if #unknown>0 then result.unparsed=unknown end
            if #augments>0 then result.unresolvedAugments=augments end
        end
        return result
    end
    if request.query then return offlineNodes(b, request) end
    local result = heroSnapshot(b)
    for i, row in ipairs(result.skills or {}) do
        row.activeGrant=activeSkillGrant(b.skillsTab.socketGroupList[i])
    end
    if request.questVariants then
        result.questRewards = treeRewards(b.spec, request.questVariants)
        if not result.questRewards then return {error="quest_variant_changed_on_reload"} end
    end
    if changes and #changes>0 then result.before=before end
    if result.hero then result.hero.unsaved=nil end
    if request.export then result.xml=assert(b:SaveDB("MCP")) end
    return result
end

-- Reload the frozen XML for each distinct selection. Never carry inputs or
-- borrowed weapon slots from one phase to the next.
if request.encounter then
    local rows = {}
    for _, setup in ipairs(request.encounter) do
        request.analysis = setup
        if request.rotationBundle then
            -- Each setup represents a different button, or an alternate
            -- state of one. Anchor to its own pre-swap group every time.
            baselineGroup=setup.group
            if not baselineGroup then return json.encode({error="missing_rotation_group"}) end
        end
        local row = evaluate(request.rotationBundle or setup.treePlan or setup.supports)
        if row.error then return json.encode(row) end
        rows[#rows + 1] = row
    end
    return json.encode({rows=rows})
end
if request.bundles then
    local rows = {evaluate({})}
    for _, changes in ipairs(request.bundles) do
        table.insert(rows, evaluate(changes))
    end
    return json.encode({rows=rows})
end
if request.variants then
    local rows = {}
    local function score(changes, index)
        local data = evaluate(changes)
        local value = data.stats and data.stats[request.metric]
        local row = {index=index}
        if type(value)=="number" then row.value=value
        else row.error=data.error or "unknown_metric" end
        table.insert(rows,row)
    end
    score({},0)
    for i,changes in ipairs(request.variants) do score(changes,i) end
    return json.encode({rows=rows, metric=request.metric})
end
return json.encode(evaluate(request.changes))
