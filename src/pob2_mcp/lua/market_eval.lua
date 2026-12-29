-- Runs only in the detached worker. Keep all active skills and the active sets.
-- Resolve English modifier lines against PoB's bundled trade data. Only exact,
-- unambiguous single-number lines are useful here. Do not guess ranges.
local function tradeSelectors()
    local lookup={}
    local ok,sections=pcall(LoadModule,"Data/TradeSiteStats")
    for _,section in ipairs(ok and sections or {}) do
        for _,entry in ipairs(section.entries or {}) do
            if entry.id and entry.text and entry.type then
                local key=entry.type..":"..entry.text
                if lookup[key]==nil then lookup[key]=entry.id
                elseif lookup[key]~=entry.id then lookup[key]=false end
            end
        end
    end
    return function(item,raw)
        local result={base=item.baseName,itemLevel=item.itemLevel,filters={}}
        local isJewel=item.type=="Jewel" and item.base.subType~="Charm"
        local function resolve(kind,text)
            local key=kind..":"..text
            -- Item text omits the trade-only suffix. A false match is ambiguous.
            if isJewel and lookup[key.." (Jewel)"]~=nil then return lookup[key.." (Jewel)"] end
            return lookup[key]
        end
        local seen,remaining={},nil
        for line in raw:gmatch("[^\r\n]+") do
            if remaining then
                local implicit=remaining>0
                local kind=implicit and "implicit" or "explicit"
                remaining=remaining-1
                for flag in line:gmatch("{(%a+)}") do
                    if flag=="rune" or flag=="enchant" then kind="skip" break end
                    if not implicit and (flag=="crafted" or flag=="fractured" or flag=="desecrated") then
                        kind=flag
                    end
                end
                local clean=line:gsub("{%a+}","")
                local text,count=clean:gsub("%+?%d+%.?%d*","#")
                local id=count==1 and resolve(kind,text)
                local value=tonumber(clean:match("%d+%.?%d*"))
                if id and value then
                    -- Trade indexes repeated explicit rolls by their total. Keep a
                    -- lone roll's original kind and never include the base implicit.
                    local totalId=not implicit and resolve("explicit",text)
                    if totalId and id:gsub("^%a+%.","explicit.")~=totalId then totalId=nil end
                    local previous=seen[totalId or id]
                    if previous and totalId then
                        local sum=previous.value.min+value
                        previous.id=totalId
                        previous.value={min=sum,max=sum}
                    elseif not previous and #result.filters<6 then
                        -- Later lines can still contribute to these six filters.
                        local filter={id=id,value={min=value,max=value}}
                        seen[totalId or id]=filter
                        table.insert(result.filters,filter)
                    end
                end
            else
                remaining=tonumber(line:match("^Implicits: (%d+)$"))
            end
        end
        return result
    end
end

-- Req* is absent when no positive requirement wins. Keep missing or
-- non-numeric fields unknown unless PoB explicitly initialized them to zero.
local function fillZeroRequirements(stats, output)
    for _,attr in ipairs({"Str","Dex","Int"}) do
        local key="Req"..attr
        if output[key]==nil and output[key.."String"]==0 then stats[key]=0 end
    end
end

-- Some clipboard exports flatten rune effects into ordinary affix lines.
-- The native limit check needs the actual socket identity. Never interpret
-- a text match as an equipped rune or silently price a second copy.
local function uncertainAugments(tab, item)
    if not tab.GetValidRunesForItem or not item or not item.base then return {} end
    local raw=item.raw or ""
    local flat=not raw:find("Implicits:",1,true) or raw:find("\nBonded: ",1,true)
    local marked=raw:find("{rune}",1,true)
    if not flat and not marked then return {} end
    local identity,lines={},{}
    for _,name in pairs(item.runes or {}) do identity[name]=true end
    for line in raw:gmatch("[^\r\n]+") do
        if flat or line:find("{rune}",1,true) then
            lines[line:gsub("{[^}]*}","")]=true
        end
    end
    local missing={}
    for _,rune in ipairs(tab:GetValidRunesForItem(item)) do
        if rune.limit and rune.limit>0 and not identity[rune.name] and rune.lines[1] then
            local exact=true
            for _,line in ipairs(rune.lines) do
                if not lines[line] then exact=false break end
            end
            if exact then
                missing[#missing+1]={name=rune.name,limit=rune.limit}
            end
        end
    end
    return missing
end

local function evaluateMarket(b, opts, prepared, checkGroups)
    local tab=b.itemsTab
    for _,slotName in ipairs(opts.slots or {}) do
        local slot=tab.slots[slotName]
        if not slot or not tab.items[slot.selItemId] then return {error="empty_slot"} end
    end
    local plan=prepared and opts.resolvedProfile
    -- prepareAnalysis already selected the config, active skill and stat
    -- set. Selecting them again can silently revert the requested part.
    if not prepared and opts.profile then
        local err=selectSkill(b,opts)
        if err then return {error=err} end
        local _,index=fields(b)
        local graph=inspectMechanics(b,index,opts.profile)
        plan,err=profilePlan(index,graph,opts.profile,opts.overrides)
        if not plan then return {error=err} end
        configure(b,plan.settings)
        plan.unmet=mechanics.check(plan,b.calcsTab.mainOutput)
        if plan.unmet and opts.profile~="baseline" then return {error=plan.unmet} end
    elseif not prepared and (opts.skill or opts.group) then
        local selected
        for i,group in ipairs(b.skillsTab.socketGroupList) do
            local gem=group.gemList[1]
            if group.enabled and gem and (not opts.skill or gem.nameSpec==opts.skill)
                and (not opts.group or i==opts.group) then
                if selected then return {error="ambiguous_skill"} end
                selected=i
            end
        end
        if not selected then return {error="inactive_skill"} end
        b.mainSocketGroup=selected
    end
    if opts.noBanner then
        b.configTab.input.bannerPlanted=false
        b.configTab:BuildModList()
    end
    if not prepared and (not plan or opts.noBanner) then
        b.buildFlag=true
        frame()
    end
    local h=heroSnapshot(b)
    if plan then h.hero.profile=plan end
    if opts.group and h.hero.group~=opts.group then return {error="wrong_skill_group"} end
    if not prepared and not plan and opts.skill and not opts.group and h.hero.skill~=opts.skill then return {error="wrong_skill_part"} end
    local output={hero=h.hero,base=h.stats,queries={},trials={}}
    if prepared then fillZeroRequirements(output.base,b.calcsTab.mainOutput) end
    if opts.jobs then
        local file=io.open("Data/QueryMods.lua","rb")
        if not file then return {error="missing_query_mods"} end
        file:close()
        local gen=new("TradeQueryGenerator"):TradeQueryGenerator(tab.tradeQuery)
        local labels={}
        for _,list in pairs(gen.modData) do
            for _,entry in pairs(list) do labels[entry.tradeMod.id]=entry.tradeMod.text end
        end
        for _,job in ipairs(opts.jobs) do
            local slot=tab.slots[job.slot]
            if not slot or not tab.items[slot.selItemId] then return {error="empty_slot"} end
            for _,weight in ipairs(job.weights) do
                if type(h.stats[weight.stat])~="number" or h.stats[weight.stat]<=0 then
                    return {error="missing_positive_metric_"..weight.stat}
                end
            end
            gen.tradeTypeIndex=1
            gen.requesterCallback=function(_,query,err)
                assert(not err and query)
                local tested,mods=0,{}
                for _ in pairs(gen.alreadyWeightedMods) do tested=tested+1 end
                for _,filter in ipairs(query.stats[1].filters) do
                    table.insert(mods,{label=labels[filter.id] or filter.id,weight=filter.value.weight})
                end
                for _,weight in ipairs(job.weights) do
                    assert(math.abs(gen.calcContext.baseOutput[weight.stat]-h.stats[weight.stat])<0.01)
                end
                table.insert(output.queries,{slot=job.slot,query=query,weights=mods,tested=tested})
            end
            gen:StartQuery(slot,{statWeights=job.weights,maxLevel=b.characterLevel,
                maxPrice=opts.limit,maxPriceType=opts.currency,includeMirrored=false,
                includeCorrupted=true,includeRunes=false,jewelType="Base",requiredMods=job.required})
            local co=assert(gen.calcContext.co)
            while coroutine.status(co)~="dead" do assert(coroutine.resume(co,gen)) end
            gen.calcContext.co=nil
            gen:FinishQuery()
        end
    end
    local selectMods=opts.swaps and tradeSelectors()
    local selectors={}
    local original=copyTable(tab.items,true)
    local function unknownMods(item,unknown)
        for _,rune in ipairs(uncertainAugments(tab,item)) do
            table.insert(unknown,"Unverified limited augment: "..rune.name)
        end
        local lines={item.implicitModLines,item.explicitModLines,item.enchantModLines}
        if prepared then lines[4]=item.runeModLines end
        for _,list in pairs(lines) do
            for _,line in ipairs(list) do
                if not line.modList or line.extra or (prepared and line.disabled) then
                    table.insert(unknown,line.line or "?")
                end
            end
        end
    end
    if prepared then
        output.replacedWarnings={}
        local checked={}
        for _,group in ipairs(opts.swaps or {}) do
            for _,swap in ipairs(group) do
                local slot=tab.slots[swap.slot]
                if slot and not checked[swap.slot] and original[slot.selItemId] then
                    local mods={}
                    unknownMods(original[slot.selItemId],mods)
                    checked[swap.slot]=true
                    while #mods>6 do table.remove(mods) end
                    if #mods>0 then output.replacedWarnings[swap.slot]=mods end
                end
            end
        end
    end
    local calcs=b.calcsTab.calcs
    local fullDps=false
    for _,key in ipairs(opts.metrics or {}) do
        if key=="FullDPS" or key=="FullDotDPS" then fullDps=true end
    end
    local function calculate()
        wipeGlobalCache()
        if not prepared then
            b.calcsTab:BuildOutput()
            return b.calcsTab.mainEnv
        end
        -- A fresh calculator environment per package keeps calculations
        -- independent and avoids GUI reconciliation of equipped slots and
        -- generated skill groups. Finalists are re-equipped from fresh XML.
        local env
        if fullDps then
            env=calcs.buildOutput(b,"CALCULATOR")
        else
            env=calcs.initEnv(b,"CALCULATOR")
            env.triggerSourceCache={}
            calcs.perform(env)
        end
        local skill=env.player.mainSkill
        local effect=skill.activeEffect
        local set=effect.statSet and effect.statSet.index
        local flags=(effect.statSet or {}).skillFlags or skill.skillFlags or {}
        assert(not flags.disable and env.weaponSet==prepared.weaponSet and
            b.configTab.activeConfigSetId==prepared.config and b.mainSocketGroup==prepared.group and
            skill.socketGroup==b.skillsTab.socketGroupList[prepared.group] and
            effect.grantedEffect.id==b.calcsTab.mainEnv.player.mainSkill.activeEffect.grantedEffect.id and
            skill.skillPart==prepared.part and set==prepared.statSet)
        return env
    end
    local function readStats(env)
        local stats={}
        local values=env.player.output
        for _,key in ipairs(opts.metrics) do
            local v=values[key]
            if type(v)=="boolean" or (type(v)=="number" and math.abs(v)<math.huge) then stats[key]=v end
        end
        if prepared then fillZeroRequirements(stats,values) end
        return stats
    end
    local function trial(replacements)
        local names,unknown,links,touched={},{},{},{}
        for _,swap in ipairs(replacements) do
            local slot=tab.slots[swap.slot]
            local id=slot.selItemId
            if prepared then
                assert(not (slot.nodeId and not b.spec.allocNodes[slot.nodeId]) and not touched[id])
                touched[id]=true
            end
            local item=new("Item"):Item(swap.raw)
            assert(original[id] and item.base and item.name and (prepared or tab:IsItemValidForSlot(item,swap.slot)))
            item.id=id
            item:BuildModList()
            -- A borrowed weapon set references the same item IDs. Updating
            -- the item by ID covers both the source and the selected set.
            tab.items[id]=item
            local req=item.requirements or {}
            assert(math.max(req.level or 0,req.runeLevel or 0)<=b.characterLevel)
            table.insert(names,item.name)
            selectors[swap.raw]=selectors[swap.raw] or selectMods(item,swap.raw)
            table.insert(links,selectors[swap.raw])
            unknownMods(item,unknown)
        end
        if prepared then
            -- CALCULATOR retains the original item-granted groups. A swap
            -- cannot keep the source item, even if it grants a namesake.
            local main=b.skillsTab.socketGroupList[prepared.group]
            if main and main.sourceItem and touched[main.sourceItem.id] then
                return {error="lost_trade_group"}
            end
            -- Validate after installing the whole package so the off hand
            -- sees the proposed main hand regardless of input order.
            for _,swap in ipairs(replacements) do
                local slot=tab.slots[swap.slot]
                assert(tab:IsItemValidForSlot(tab.items[slot.selItemId],swap.slot))
                local off=tab.slots[swap.slot:gsub("^Weapon 1","Weapon 2")]
                if off and off~=slot and original[off.selItemId] then
                    assert(tab:IsItemValidForSlot(tab.items[off.selItemId],off.slotName))
                end
            end
        end
        local env=calculate()
        if checkGroups then
            local err=checkGroups(env,touched)
            if err then return {error=err} end
        end
        assert(env.weaponSet==h.hero.weaponSet and env.player.mainSkill.activeEffect.grantedEffect.name==h.hero.skill)
        if plan and not plan.unmet then
            local unmet=mechanics.check(plan,env.player.output) or mechanics.checkSources(plan,b,env,touched)
            if unmet then return {error=unmet} end
        end
        return {names=names,stats=readStats(env),unparsed=unknown,selectors=links}
    end
    for _,swaps in ipairs(opts.swaps or {}) do
        local ok,result=pcall(trial,swaps)
        for id,item in pairs(original) do tab.items[id]=item end
        table.insert(output.trials,ok and result or {error="incompatible_item_or_skill"})
    end
    if opts.swaps then
        local restored=readStats(calculate())
        for _,key in ipairs(opts.metrics) do
            local actual,expected=restored[key],h.stats[key]
            if type(expected)=="boolean" then assert(actual==expected)
            elseif type(expected)=="number" then
                if prepared and (not actual or math.abs(actual-expected)>=0.01) then
                    return {error="trade_screen_baseline_changed_"..key}
                end
                assert(math.abs(actual-expected)<0.01)
            elseif prepared and actual~=nil then return {error="trade_screen_baseline_changed_"..key} end
        end
    end
    return output
end
