-- Detached worker only. Score a support or a full set of replacements.
-- GemSelectControl's hover fast path can reuse the previous requirements and
-- support colour. Rebuild the actual gem and MAIN context for each trial.
local function evaluateSupports(b, q)
    local tab, c = b.skillsTab, b.calcsTab
    local env = c.mainEnv
    local main = env.player.mainSkill
    local group = tab.socketGroupList[b.mainSocketGroup]
    local function flagsOf(skill)
        return (skill.activeEffect.statSet or {}).skillFlags or skill.skillFlags or {}
    end
    if not group or not group.enabled or main.socketGroup ~= group or flagsOf(main).disable then
        return {error="inactive_skill"}
    end
    if not tab.UpdateGlobalGemCountAssignments or not c.calcs.initEnv then
        return {error="support_analysis_unavailable"}
    end
    local effect = main.activeEffect.grantedEffect
    local links = q.modeName == "links"
    if effect.cannotBeSupported or (links and group.noSupports) then return {error="cannot_be_supported"} end
    local gems = group.gemList
    local slot = q.socket or (#gems + 1)
    local old = gems[slot]
    local function granted(gem)
        return gem.grantedEffect or gem.gemData and gem.gemData.grantedEffect
    end
    if not links and (slot < 2 or (q.socket and not old) or (old and not (granted(old) and granted(old).support))) then
        return {error="bad_support_socket"}
    end
    local slots, current, occupied, keep, count = {}, {}, {}, {}, 0
    for i, gem in ipairs(gems) do
        local gd = granted(gem)
        if gd and gd.support and not gd.hidden then
            occupied[i] = gd
            if links or i ~= slot then count = count + 1 end
            if i > 1 and gem.enabled and gem.gemData and not (gem.fromItem or gem.fromTree or gd.fromItem or gd.fromTree) then
                slots[#slots+1] = i
                current[i] = gem.gemData
            end
        end
    end
    if count > 5 or (not links and count == 5) then return {error="support_sockets_full"} end
    if links and #slots == 0 then return {error="no_support_sockets"} end
    -- Preserve supports that actually applied before the swap, even when
    -- removing a type-granting support would invalidate another link.
    for _, applied in ipairs(main.effectList or {}) do
        if applied.grantedEffect.support and applied.srcInstance then
            keep[applied.srcInstance] = true
        end
    end
    local function finite(v)
        return type(v) == "number" and math.abs(v) < math.huge
    end
    local function costs(output)
        local r = {}
        for _, name in ipairs({"ManaCost", "LifeCost", "RageCost", "ESCost", "ManaPerSecondCost",
                "LifePerSecondCost", "ManaUnreserved", "SpiritUnreserved", "ReqStr", "ReqDex", "ReqInt",
                "Duration", "Cooldown", "AreaOfEffectRadiusMetres"}) do
            if finite(output[name]) then r[name] = output[name] end
        end
        return r
    end
    local primary, baseline, full = q.metrics[1], {}, false
    local base = c.mainOutput
    -- Never substitute a similar stat. Offer only numeric keys actually present
    -- for this skill and setup, with the longest matching prefixes first.
    local function missingMetric(key)
        local names, score = {}, {}
        local target = key:lower()
        for name, value in pairs(base) do
            if finite(value) and type(name) == "string" and #name <= 64
                and name:match("^[A-Za-z][A-Za-z0-9_]*$") then
                local lower, n = name:lower(), 0
                while n < #target and lower:byte(n+1) == target:byte(n+1) do n = n+1 end
                if n >= 3 or lower == target then
                    names[#names+1], score[name] = name, n
                end
            end
        end
        table.sort(names, function(a,z)
            if score[a] == score[z] then return a < z end
            return score[a] > score[z]
        end)
        local msg = "unknown_metric:"..key
        if #names > 0 then
            msg = msg.." Available keys include "..table.concat(names,", ",1,math.min(6,#names)).."."
        end
        return {error=msg.." Check pob_context.missing before ranking."}
    end
    for _, key in ipairs(q.metrics) do
        if not finite(base[key]) then return missingMetric(key) end
        baseline[key] = base[key]
        if key == "FullDPS" or key == "FullDotDPS" then full = true end
    end
    local function resourceChecks(out)
        local flags = {}
        for _, a in ipairs({"Str", "Dex", "Int"}) do
            local req = "Req"..a
            if finite(out[a]) and finite(out[req]) and out[a]<out[req] then
                if out[a]-out[req] < (base[a] or 0)-(base[req] or 0) then return nil end
                flags[#flags+1] = req
            end
        end
        for _, key in ipairs({"LifeUnreserved", "ManaUnreserved", "SpiritUnreserved"}) do
            if finite(out[key]) and out[key] < 0 then
                if out[key] < (base[key] or 0) then return nil end
                flags[#flags+1] = key
            end
        end
        for _, pool in ipairs({"Life","Mana","ES","Rage"}) do
            local available = out[pool.."Unreserved"]
            if pool=="Mana" then available=out.ManaCostPayablePool or available end
            if pool=="ES" then available=out.EnergyShield end
            if pool=="Rage" then available=out.MaximumRage end
            local cost=out[pool.."Cost"]
            if finite(cost) and cost > 0 and finite(available) and cost > available then
                return nil
            end
        end
        return flags
    end
    local candidates, catalog, seenNames = {}, {}, {}
    local query = (q.query or ""):lower()
    for _, data in pairs(b.data.gems) do
        local ge = data.grantedEffect
        if ge and ge.support and not ge.hideFromSideBar then
            seenNames[data.name] = (seenNames[data.name] or 0) + 1
            if not (ge.fromItem or ge.fromTree or ge.legacy or ge.hidden) and
                (query == "" or data.name:lower():find(query,1,true) or data.id:lower()==query) then
                candidates[#candidates+1] = data
                catalog[data] = true
            end
        end
    end
    table.sort(candidates, function(l,r) return l.id < r.id end)
    local function measure(replacements)
        if type(replacements) ~= "table" or not next(replacements) then return nil,"current" end
        -- Remove ALL outgoing supports before testing conflicts. A candidate
        -- can have the same family as a gem leaving a different socket.
        local ids, plus, families, removed, names = {}, {}, {}, {}, {}
        local function register(ge)
            ids[ge.id] = true
            if ge.plusVersionOf then plus[ge.plusVersionOf] = true end
            for _, family in ipairs(ge.gemFamily or {}) do families[family] = true end
        end
        for i, ge in pairs(occupied) do
            if not replacements[i] then register(ge) end
        end
        local trialGems = {}
        for i, gem in ipairs(gems) do trialGems[i] = gem end
        for i, data in pairs(replacements) do
            if links and not current[i] then return nil,"bad_support_socket" end
            if not catalog[data] then return nil,"unknown_support" end
            local ge = data.grantedEffect
            if gems[i] and granted(gems[i]).id == ge.id then return nil,"current" end
            if seenNames[data.name]>1 then return nil,"ambiguous" end
            if ids[ge.id] or (ge.plusVersionOf and ids[ge.plusVersionOf]) or (links and plus[ge.id]) then
                return nil,"duplicate"
            end
            for _, family in ipairs(ge.gemFamily or {}) do
                if families[family] then return nil,"family" end
            end
            register(ge)
            if gems[i] then removed[gems[i]] = true end
            names[data.name] = true
            trialGems[i] = {nameSpec=data.name, gemId=data.id, level=data.naturalMaxLevel or 1, quality=0,
                enabled=true, enableGlobal1=true, enableGlobal2=true, count=1, corrupted=false, corruptLevel=0}
        end
        group.gemList = trialGems
        tab:ProcessSocketGroup(group)
        for i, data in pairs(replacements) do
            local gem = trialGems[i]
            if gem.errMsg or gem.gemData ~= data then return nil,"failed" end
            local level = data.grantedEffect.levels[gem.level]
            if level and (level.levelRequirement or 0) > b.characterLevel then return nil,"level" end
        end
        tab:UpdateGlobalGemCountAssignments()
        wipeGlobalCache()
        -- InitEnv applies the native support type checks (including added
        -- types) in both passes. Inspect the final effect list, not just tags.
        local trial, playerDB, enemyDB, minionDB = c.calcs.initEnv(b,"MAIN")
        local skill = trial.player.mainSkill
        local newEffect = skill.activeEffect
        if trial.weaponSet ~= env.weaponSet or skill.socketGroup ~= group or flagsOf(skill).disable or
                newEffect.grantedEffect.id ~= effect.id or skill.skillPart ~= main.skillPart or
                (newEffect.statSet or {}).index ~= (main.activeEffect.statSet or {}).index then
            return nil,"selection"
        end
        local applied = {}
        for _, sup in ipairs(skill.effectList) do
            if sup.srcInstance then applied[sup.srcInstance]=true end
        end
        for i in pairs(replacements) do
            if not applied[trialGems[i]] then return nil,"incompatible" end
        end
        for instance in pairs(keep) do
            if not removed[instance] and not applied[instance] then return nil,"displaced" end
        end
        c.calcs.perform(trial)
        for _, warning in ipairs(trial.itemWarnings.lineageSupportGemLimitWarning or {}) do
            if names[warning[1]] then return nil,"lineage" end
        end
        local out = trial.player.output
        if full then
            local total = c.calcs.calcFullDPS(b,"CALCULATOR",{},{
                cachedPlayerDB=playerDB, cachedEnemyDB=enemyDB, cachedMinionDB=minionDB})
            out.FullDPS,out.FullDotDPS = total.combinedDPS,total.TotalDotDPS
        end
        local flags=resourceChecks(out)
        if not flags then return nil,"requirements" end
        if skill.triggeredBy or flagsOf(skill).triggered then
            flags[#flags+1] = "check_trigger"
        end
        if (out.Cooldown or 0) > (base.Cooldown or 0) then flags[#flags+1]="longer_cooldown" end
        for _, key in ipairs({"Duration", "AreaOfEffectRadiusMetres"}) do
            if finite(base[key]) and (out[key] or 0)<base[key] then flags[#flags+1]="reduced_"..key end
        end
        local stats,delta = {},{}
        for _, key in ipairs(q.metrics) do
            if not finite(out[key]) or not finite(out[key]-baseline[key]) then return nil,"metric" end
            stats[key],delta[key]=out[key],out[key]-baseline[key]
        end
        local pc = baseline[primary]~=0 and delta[primary]/math.abs(baseline[primary])*100
        local row = {stats=stats,delta=delta,percent=finite(pc) and pc or nil,costs=costs(out),flags=flags}
        if not links then
            local data, gem = replacements[slot], trialGems[slot]
            row.id,row.name,row.level,row.quality = data.id,data.name,gem.level,gem.quality
            row.lineage = not not data.grantedEffect.isLineage
        end
        return row
    end
    -- MAIN writes back display fields and the active skill index. Restore the
    -- selection and gem assignments even if the native calculator raised.
    local active, displayGems, displaySkills = group.mainActiveSkill, group.displayGemList, group.displaySkillList
    local displays = {}
    for i, gem in ipairs(gems) do displays[i] = {gem.displayEffect,gem.supportEffect} end
    local function evaluate(replacements)
        local ok, row, reason = pcall(measure,replacements)
        if group.gemList ~= gems then
            group.gemList = gems
            group.mainActiveSkill, group.displayGemList, group.displaySkillList = active, displayGems, displaySkills
            for i, gem in ipairs(gems) do gem.displayEffect,gem.supportEffect = unpack(displays[i],1,2) end
            wipeGlobalCache()
            tab:UpdateGlobalGemCountAssignments()
        end
        if not ok then return nil,"failed" end
        return row,reason
    end
    if links then
        return searchLinks(b,q,{candidates=candidates,slots=slots,current=current,skill=effect.name,
            baseline=baseline,baseCosts=costs(base),evaluate=evaluate})
    end
    local rows,excluded,started,processed = {},{},GetTime(),0
    for _, data in ipairs(candidates) do
        if GetTime()-started > 70000 then break end
        processed=processed+1
        local row,reason=evaluate({[slot]=data})
        if row then
            rows[#rows+1]=row
        else
            reason=reason or "failed"
            excluded[reason]=(excluded[reason] or 0)+1
        end
    end
    local function rank(r)
        local v=r.delta[primary]
        if q.sort=="loss" then return -v end
        if q.sort=="absolute" then return math.abs(v) end
        return v
    end
    table.sort(rows,function(x,y)
        local u,v=rank(x),rank(y)
        if u ~= v then return u>v end
        return x.id<y.id
    end)
    local page={}
    for i=q.offset+1,math.min(#rows,q.offset+q.limit) do page[#page+1]=rows[i] end
    local warnings={"PoB estimates for the selected effect. Check trigger uptime, costs and other weapon sets separately."}
    if not old then warnings[#warnings+1]="Append assumes an unlocked support socket. Verify in game." end
    if old and not old.enabled then warnings[#warnings+1]="The replaced support was disabled." end
    if baseline[primary]==0 then warnings[#warnings+1]="Zero baseline. Check the selected effect and metric." end
    if excluded.failed then warnings[#warnings+1]="Some candidates could not be calculated." end
    if processed<#candidates then warnings[#warnings+1]="Partial scan. Narrow the name or use a gem ID." end
    return {group=b.mainSocketGroup,skill=effect.name,socket=slot,replaced=old and old.nameSpec,
        metrics=q.metrics,baseline=baseline,baseCosts=costs(base),matched=#candidates,evaluated=processed,
        total=#rows,skipped=processed-#rows,exclusions=excluded,truncated=processed<#candidates,
        rows=page,offset=q.offset,limit=q.limit,warnings=warnings}
end
