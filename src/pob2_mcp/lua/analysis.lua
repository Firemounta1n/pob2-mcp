-- Worker-only tools. Pick a skill explicitly instead of assuming that MAIN,
-- CALCS and the user's selected weapon set describe the same attack.
local function weaponSlots(items, set)
    local suffix = ({"", " Swap", " Set 3"})[set]
    return {items.slots["Weapon 1"..suffix], items.slots["Weapon 2"..suffix]}
end

-- The native checkbox can be hidden by CanPerformSkillWhileMoving even when
-- Momentum contributes a conditional modifier to the selected skill. Only
-- accept the explicit assumption if PoB applied that support to this skill.
local function hasMomentum(b)
    if not b.configTab.varControls.momentumDamage then return false end
    for _,effect in ipairs(b.calcsTab.mainEnv.player.mainSkill.effectList or {}) do
        if effect.grantedEffect.support and effect.grantedEffect.name=="Momentum" then return true end
    end
    return false
end

local function applyCombat(b,q)
    -- Public input uses whole percentages. Map only to an option actually
    -- exposed by this installation. Never clamp or extrapolate a fog tier.
    local settings=q.combat
    if q.combat.deliriousPercentage~=nil then
        local value=q.combat.deliriousPercentage
        if type(value)~="number" or value<0 or value>100 or value%20~=0 then
            return "unsupported_delirious_percentage"
        end
        local native=value==0 and 0 or tostring(value).."Percent"
        local found=false
        for _,option in ipairs(require("Modules.ConfigOptions")) do
            if option.var=="deliriousPercentage" and option.type=="list" then
                for _,v in ipairs(option.list or {}) do
                    if v.val==native then found=true end
                end
            end
        end
        if not found then return "unsupported_delirious_percentage" end
        settings=copyTable(q.combat,true)
        settings.deliriousPercentage=native
    end
    -- Bundles load the unmodified build first. A swap can legitimately hide
    -- a checkbox by removing its support. Keep the same conditions throughout
    -- the batch and let PoB decide which modifiers remain applicable.
    if not q.combatChecked then
        local _,index=fields(b)
        for key,value in pairs(q.combat) do
            local row=index[key]
            local allowed=false
            local resource=key:match("^override(%u%a+Charges)$")
            if key=="warcryMode" then
                if row and row.type=="list" and (value=="AVERAGE" or value=="MAX") then
                    for _,option in ipairs(require("Modules.ConfigOptions")) do
                        if option.var==key and option.type=="list" then
                            for _,entry in ipairs(option.list or {}) do
                                if entry.val==value then allowed=true end
                            end
                        end
                    end
                end
            elseif type(value)=="boolean" then
                allowed=row and row.type=="check" and row.adjustable
                if key=="momentumDamage" then
                    -- Rotation alternatives are only returned alongside an
                    -- independently validated original. The replacement may
                    -- have removed Momentum from this socket group.
                    allowed=hasMomentum(b) or (q.modeName=="rotation" and q.supports
                        and b.configTab.varControls.momentumDamage)
                end
            elseif q.modeName=="rotation" and (resource=="FrenzyCharges" or
                resource=="PowerCharges" or resource=="EnduranceCharges") and type(value)=="number" then
                local stats=b.calcsTab.mainOutput
                allowed=b.configTab.varControls[key] and q.combat["use"..resource]==true
                    and value%1==0 and value>=1 and value<=(stats[resource.."Max"] or 0)
                    and value>=(stats[resource.."Min"] or 0)
            elseif type(value)=="number" and value%1==0 and value>=0 and row then
                if key=="deliriousPercentage" then
                    allowed=row.type=="list"
                elseif key=="enemyDistance" then
                    -- Native count uses the placeholder (usually 20) for zero.
                    allowed=row.type=="count" and value>=1 and value<=1000
                elseif row.adjustable and row.maximum then
                    allowed=value<=row.maximum and (row.type=="countAllowZero"
                        or row.type=="count" and (value>0 or (row.placeholder or 0)==0))
                end
            end
            if not allowed then return "invalid_combat_input_"..key end
        end
        q.combatChecked=true
    end
    configure(b,settings)
    for key,value in pairs(settings) do
        if b.configTab.input[key]~=value then return "combat_input_changed_"..key end
        local resource=key:match("^override(%u%a+Charges)$")
        if q.modeName=="rotation" and resource and b.calcsTab.mainOutput[resource]~=value then
            return "charge_override_not_applied"
        end
    end
end

local function prepareAnalysis(b, q, full)
    local items = b.itemsTab
    local count = items.GetWeaponSetCount and items:GetWeaponSetCount() or 2
    local copied, assigned = {}, {}
    local pinned={}
    if q.modeName=="trade_screen" or q.modeName=="bundles" or request.tradeFinal or full then
        -- Gear-induced changes were resolved before this function. Applying
        -- the weapon set can itself reconcile grants. Never silently select
        -- another group in place of one of the scenario's original groups.
        local groups=b.skillsTab.socketGroupList
        local id=q.group or (not q.skill and b.mainSocketGroup)
        if id then pinned[id]=groups[id] end
        for key in pairs(q.group_sets or {}) do pinned[tonumber(key)]=groups[tonumber(key)] end
        for _,id in ipairs(q.disabledGroups or {}) do pinned[id]=groups[id] end
    end
    if q.config then
        if not b.configTab.configSets[q.config] then return "bad_config" end
        b.configTab:SetActiveConfigSet(q.config, false, true)
        b.configTab:BuildModList()
    end
    if q.weapon_set then
        if q.weapon_set > count then return "bad_weapon_set" end
        if q.assume_weapons_from then
            if q.assume_weapons_from > count then return "bad_source_set" end
            local from = weaponSlots(items,q.assume_weapons_from)
            local to = weaponSlots(items,q.weapon_set)
            for h=1,2 do
                if not from[h] or not to[h] or (to[h].selItemId or 0) ~= 0 then
                    return "expected_empty_destination_set"
                end
                copied[h] = from[h].selItemId or 0
                if h == 1 and copied[1] == 0 then return "missing_source_weapon" end
                to[h]:SetSelItemId(copied[h])
            end
            items:PopulateSlots()
        end
        items.activeItemSet.weaponSet = q.weapon_set
    end
    for key, sets in pairs(q.group_sets or {}) do
        local group=b.skillsTab.socketGroupList[tonumber(key)]
        if not group or not group.enabled then return "bad_assignment_group" end
        local selected={}
        for _,id in ipairs(sets) do
            if id>count or selected[id] then return "bad_assignment_set" end
            selected[id]=true
        end
        for id=1,count do group["set"..id]=not not selected[id] end
        assigned[group]=selected
    end
    local disabled={}
    for _,id in ipairs(q.disabledGroups or {}) do
        local group=b.skillsTab.socketGroupList[id]
        if not group or not group.enabled or id==q.group then return "invalid_disabled_group" end
        group.enabled=false
        disabled[id]=group
    end
    if full then
        local err=selectFullDPS(b,full)
        if err then return err end
    end
    if q.config or q.weapon_set or q.group_sets or q.disabledGroups then
        b.buildFlag = true
        frame()
    end
    if full or q.config or q.weapon_set or q.group_sets or q.disabledGroups then
        wipeGlobalCache()
        b.calcsTab:BuildOutput()
    end
    for id,group in pairs(pinned) do
        if b.skillsTab.socketGroupList[id]~=group then return "lost_trade_group" end
    end
    if q.skill or q.group then
        local err = selectSkill(b, q)
        if err then return err end
    end
    local env = b.calcsTab.mainEnv
    local effect = env.player.mainSkill.activeEffect
    local src = effect.srcInstance
    if q.stat_set or q.part then
        if not src then return "no_skill_instance" end
        if q.stat_set then
            src.statSet = src.statSet or {}
            src.statSet[effect.grantedEffect.id] = q.stat_set
        end
        if q.part then src.skillPart = q.part end
        wipeGlobalCache()
        b.calcsTab:BuildOutput()
    end
    -- Keep enemy presets and profile overrides identical across report types.
    -- Combat is the final explicit layer (including action-specific switches).
    local plan
    if q.profile then
        local _,index=fields(b)
        local graph=inspectMechanics(b,index,q.profile)
        local err
        plan,err=profilePlan(index,graph,q.profile,q.overrides)
        if not plan then return err end
        configure(b,plan.settings)
    end
    if q.combat then
        local err=applyCombat(b,q)
        if err then return err end
    end
    if plan then
        local unmet=mechanics.check(plan,b.calcsTab.mainOutput)
        if unmet then return unmet end
        if targets[q.profile] and b.configTab.input.enemyIsBoss~=targets[q.profile] then
            return "profile_target_changed"
        end
        q.resolvedProfile=plan
    end
    env = b.calcsTab.mainEnv
    local active = env.player.mainSkill
    for id,group in pairs(disabled) do
        if group.enabled or b.skillsTab.socketGroupList[id]~=group then return "disabled_group_changed" end
    end
    for id,group in pairs(pinned) do
        if b.skillsTab.socketGroupList[id]~=group then return "lost_trade_group" end
    end
    if active.activeEffect.grantedEffect.id ~= effect.grantedEffect.id then return "wrong_skill_part" end
    if q.part and active.skillPart ~= q.part then return "bad_skill_part" end
    if q.stat_set and (not active.activeEffect.statSet or
        active.activeEffect.statSet.index ~= q.stat_set) then return "bad_stat_set" end
    if q.weapon_set and env.weaponSet ~= q.weapon_set then return "weapon_set_changed" end
    if q.config and b.configTab.activeConfigSetId ~= q.config then return "config_changed" end
    if q.assume_weapons_from then
        local from,to=weaponSlots(items,q.assume_weapons_from),weaponSlots(items,q.weapon_set)
        for h=1,2 do
            if (from[h].selItemId or 0)~=copied[h] or (to[h].selItemId or 0)~=copied[h] then
                return "weapon_copy_changed"
            end
        end
    end
    for group, sets in pairs(assigned) do
        for id=1,count do
            if (group["set"..id]~=false) ~= (not not sets[id]) then return "assignment_changed" end
        end
    end
end

local function reportValue(v)
    if type(v) == "number" and math.abs(v) < math.huge then return v end
    if type(v) == "boolean" then return v end
    if type(v) == "string" then
        local text = StripEscapes(v)
        if #text > 512 then
            -- Do not split a UTF-8 character.
            return text:sub(1,512):gsub("[\192-\255][\128-\191]*$", "") .. "..."
        end
        return text
    end
end

local function reportBreakdown(b, q)
    local c = b.calcsTab
    local g = b.skillsTab.socketGroupList[b.mainSocketGroup]
    local main = c.mainEnv.player.mainSkill
    local gem = main.activeEffect.srcInstance
    if g then
        c.input.skill_number = b.mainSocketGroup
        g.mainActiveSkillCalcs = g.mainActiveSkill
    end
    if gem then
        gem.skillPartCalcs = gem.skillPart
        gem.statSetCalcs = copyTable(gem.statSet or {})
    end
    wipeGlobalCache()
    c:BuildOutput()
    local env = c.calcsEnv
    local actor = env[q.actor]
    if not actor or not actor.breakdown then return {error="no_actor_breakdown"} end
    local skill = actor.mainSkill
    local effect = skill and skill.activeEffect
    local output = actor.output or {}
    local result = {actor=q.actor, mode="CALCS", group=c.input.skill_number, weaponSet=env.weaponSet,
        skill=effect and effect.grantedEffect.name, part=skill and skill.skillPart,
        statSet=effect and effect.statSetCalcs and effect.statSetCalcs.index, offset=q.offset, rows={}}
    local entries, keys = {}, {}
    local function collect(k, v, value, depth)
        if type(v)~="table" or depth > 1 then return end
        if #v > 0 or v.rowList or v.reservations or v.radius or v.graph then
            entries[k] = {data=v, value=reportValue(value)}
            keys[#keys+1] = k
        elseif depth == 0 then
            for sub,child in pairs(v) do
                if type(sub)=="string" then
                    collect(k.."."..sub, child, type(value)=="table" and value[sub] or nil, 1)
                end
            end
        end
    end
    for k,v in pairs(actor.breakdown) do
        if type(k)=="string" then collect(k, v, output[k], 0) end
    end
    if not q.key then
        table.sort(keys)
        result.total=#keys
        for i=q.offset+1,math.min(#keys, q.offset+q.limit) do
            local key=keys[i]
            table.insert(result.rows,{key=key,value=entries[key].value})
        end
        return result
    end
    local entry=entries[q.key]
    if not entry then return {error="unknown_breakdown_key"} end
    local data=entry.data
    result.key,result.value=q.key,entry.value
    result.radius=reportValue(data.radius)
    result.hasGraph=data.graph~=nil
    result.label,result.footer=reportValue(data.label),reportValue(data.footer)
    local count=0
    local function append(row)
        count=count+1
        if count>q.offset and #result.rows<q.limit then table.insert(result.rows,row) end
    end
    for _,line in ipairs(data) do
        if type(line)=="string" then append({text=reportValue(line)}) end
    end
    for _,field in ipairs({"rowList","reservations"}) do
        for _,raw in ipairs(data[field] or {}) do
            local row={}
            if type(raw)=="table" then
                for k,v in pairs(raw) do
                    if type(k)=="string" and #k<80 then row[k]=reportValue(v) end
                end
            end
            if next(row) then append(row) end
        end
    end
    result.total=count
    return result
end

local function reportWeapons(b)
    local tab=b.skillsTab
    local count=b.itemsTab.GetWeaponSetCount and b.itemsTab:GetWeaponSetCount() or 2
    local result={count=count, active=b.calcsTab.mainEnv.weaponSet, rows={}, weapons={}}
    for set=1,count do
        local list={}
        for h,slot in ipairs(weaponSlots(b.itemsTab,set)) do
            local item=b.itemsTab.items[slot.selItemId]
            list[h]={id=slot.selItemId or 0, name=item and reportValue(item.name)}
        end
        result.weapons[set]=list
    end
    if not tab.CacheSocketGroupWeaponSetValidity then return {error="weapon_validation_unavailable"} end
    -- The GUI's IsSocketGroupWeaponSetValid defaults to true even if initEnv
    -- fails. Only return validity observed in an actual calculation context.
    tab.weaponSetValidityCache=nil
    tab:CacheSocketGroupWeaponSetValidity(b.calcsTab.mainEnv)
    for set=1,count do
        local ok,env=pcall(b.calcsTab.calcs.initEnv,b,"CALCULATOR",
            {weaponSet=set,skipWeaponSetContexts=true})
        if ok and env then tab:CacheSocketGroupWeaponSetValidity(env) end
    end
    for i,group in ipairs(tab.socketGroupList) do
        local gem=group.gemList[1]
        local row={group=i,name=gem and gem.nameSpec,enabled=group.enabled,forcedAll=not not group.forcedBoth,
            sets={}}
        for set=1,count do
            local valid=(tab.weaponSetValidityCache[group] or {})[set]
            local selected=group["set"..set]~=false
            row.sets[set]={assigned=selected,validity=valid==nil and "unknown" or (valid and "valid" or "invalid")}
        end
        result.rows[#result.rows+1]=row
    end
    return result
end

local function evaluateAnalysis(b,q,changes,full)
    if q.profile then
        for _,change in ipairs(changes or {}) do
            if change.op=="config" then return {error="config_change_conflicts_with_profile"} end
        end
    end
    if q.combat then
        for _,change in ipairs(changes or {}) do
            if change.op=="config" then
                for key,value in pairs(change.values) do
                    if q.combat[key]~=nil and q.combat[key]~=value then
                        return {error="conflicting_combat_input_"..key}
                    end
                end
            end
        end
    end
    local err=prepareAnalysis(b,q,full)
    if err then return {error=err} end
    local mode=q.modeName
    local env=b.calcsTab.mainEnv
    local active=env.player.mainSkill
    local selection={skill=active.activeEffect.grantedEffect.name, group=b.mainSocketGroup,
        statSet=active.activeEffect.statSet and active.activeEffect.statSet.index, part=active.skillPart,
        config=b.configTab.activeConfigSetId,combat=q.combat,weaponSet=env.weaponSet,level=b.characterLevel}
    local resolved
    if full then
        err,resolved=checkFullDPS(b,full,env)
        if err then return {error=err} end
        selection.fullDpsGroups=full.ids
    end
    local warnings={}
    for _,s in ipairs(b.controls.warnings.lines or {}) do
        if #warnings<20 then warnings[#warnings+1]=reportValue(s) end
    end
    local result
    if q.profile then
        selection.profile=q.profile
        selection.overrides=q.overrides
    end
    if q.profile or mode=="rotation" or mode=="encounter" then
        -- Profiles can change the target without changing the saved config ID.
        selection.enemyIsBoss=b.configTab.input.enemyIsBoss or b.configTab:GetDefaultState("enemyIsBoss")
        selection.enemyLevel=env.enemyLevel or b.configTab.enemyLevel
    end
    if mode=="context" then
        local snap=heroSnapshot(b)
        result={stats=snap.stats,profile=q.resolvedProfile,mechanics=mechanics.report(b),
            enemyIsBoss=b.configTab.input.enemyIsBoss,
            enemyLevel=b.configTab.enemyLevel,hero={class=snap.hero.class,ascendancy=snap.hero.ascendancy,
            level=b.characterLevel}}
    elseif mode=="bundles" then
        local snapshot=heroSnapshot(b)
        local nodes={}
        for _,node in ipairs(snapshot.passives) do nodes[tostring(node.id)]=node.set or 0 end
        result={stats=snapshot.stats,nodes=nodes}
    elseif mode=="weapon_scan" or mode=="weapon_check" then
        result=weaponReport(b,q)
    elseif mode=="encounter" then
        result={stats=heroSnapshot(b).stats}
    elseif mode=="rotation" then
        local graph=mechanics.inspect(b,{}, {})
        local fact=graph.main and mechanics.rotation(b)
        if not fact or not fact.available or graph.skills[graph.main].group~=b.mainSocketGroup then
            return {error="unavailable_rotation_skill"}
        end
        result=weaponReport(b,{modeName="weapon_check"})
        result.names,result.descriptions=nil,nil
        result.facts=fact
        local effect=active.activeEffect
        local data=active.skillData or {}
        local types=active.skillTypes
        -- Mirror CalcOffence: both damage rolls belong to the same strike.
        local flags=(effect.statSet and effect.statSet.skillFlags) or {}
        result.simultaneousBurstHits=(flags.bothWeaponAttack
            and data.doubleHitsWhenDualWielding) and 2 or 1
        -- Preserve the native wind-up and per-strike ramp before PoB averages them.
        if data.averageBurstHits and data.flickersMoreSpeed and data.damagePerFlicker then
            result.burstProfile={strikes=data.averageBurstHits, speed=data.flickersMoreSpeed,
                ramp=data.damagePerFlicker}
        end
        result.triggered=not not (graph.triggered or types[SkillType.InbuiltTrigger]
            or data.triggeredByUnique or data.triggered or effect.grantedEffect.triggered
            or (effect.srcInstance and effect.srcInstance.triggered) or active.triggeredBy
            or result.stats.SkillTriggerRate~=nil)
        result.triggerable=not not types[SkillType.Triggerable]
        result.proxy=not not (graph.proxy or graph.minion or types[SkillType.OtherThingUsesSkill])
        local applied={}
        for _,support in ipairs(active.effectList or {}) do
            if support.grantedEffect.support and support.srcInstance then applied[support.srcInstance]=true end
        end
        if request.tradeFinal then
            result.issues=checkPlan(b,changes or {})
            result.applied={}
            for i,gem in ipairs(b.skillsTab.socketGroupList[b.mainSocketGroup].gemList) do
                if applied[gem] then result.applied[#result.applied+1]=i end
            end
        end
        for _,change in ipairs(q.supports or {}) do
            local socket=b.skillsTab.socketGroupList[change.group]
            local gem=socket and socket.gemList[change.gem]
            if not gem or not gem.enabled or gem.nameSpec~=change.name or
                (change.group==b.mainSocketGroup and not applied[gem]) then
                return {error="invalid_rotation_support"}
            end
        end
    elseif mode=="trade_screen" then
        result=evaluateMarket(b,q,selection,full and function(trial,touched)
            return checkFullDPS(b,full,trial,touched)
        end)
    elseif mode=="purchases" then
        local applied, occupied={},{}
        for _,support in ipairs(active.effectList or {}) do
            if support.grantedEffect.support and support.srcInstance then applied[support.srcInstance]=true end
        end
        for i,gem in ipairs(b.skillsTab.socketGroupList[b.mainSocketGroup].gemList) do
            if applied[gem] then occupied[#occupied+1]=i end
        end
        result={stats=heroSnapshot(b).stats,issues=checkPlan(b,changes or {}),applied=occupied}
    elseif mode=="weapons" then result=reportWeapons(b)
    elseif mode=="breakdown" then result=reportBreakdown(b,q)
    elseif mode=="mod_sources" then result=evaluateModSources(b,q)
    elseif mode=="power" then result=evaluatePower(b,q)
    elseif mode=="compare" then result=evaluateComparison(b,q)
    elseif mode=="anoints" then result=evaluateAnoints(b,q)
    elseif mode=="planner" then result=evaluatePlanner(b,q)
    elseif mode=="supports" or mode=="links" then result=evaluateSupports(b,q)
    elseif mode=="runes" then result=evaluateRunes(b,q)
    elseif mode=="full_dps" then result=evaluateContributions(b,q)
    elseif mode=="uniques" then result=evaluateUniques(b,q)
    else return {error="unknown_analysis"} end
    -- CalcPerform initializes Req*String to zero but only assigns Req* when
    -- a positive requirement wins. Keep missing or non-numeric data distinct.
    if result.stats and (mode=="purchases" or mode=="bundles" or mode=="encounter" or mode=="context") then
        fillZeroRequirements(result.stats,b.calcsTab.mainOutput)
    end
    if (mode=="context" or mode=="power" or mode=="bundles" or mode=="weapons")
        and b.itemsTab.GetWeaponSetCount then result.pointBudget=weaponPoints(b) end
    result.selection=selection
    result.resolvedFullDpsGroups=resolved
    result.buildWarnings=warnings
    return result
end
