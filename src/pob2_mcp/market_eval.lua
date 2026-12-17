-- Runs only in the detached worker. Keep all active skills and the active sets.
-- Resolve English modifier lines against PoB's bundled trade data. Only exact,
-- unambiguous single rolls are useful here. Do not guess ranges or combined rolls.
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
        local seen,remaining={},nil
        for line in raw:gmatch("[^\r\n]+") do
            if remaining then
                local kind=remaining>0 and "implicit" or "explicit"
                remaining=remaining-1
                for flag in line:gmatch("{(%a+)}") do
                    if flag=="crafted" or flag=="fractured" or flag=="desecrated" then kind=flag end
                    if flag=="rune" or flag=="enchant" then kind="skip" end
                end
                local clean=line:gsub("{%a+}","")
                local text,count=clean:gsub("%+?%d+%.?%d*","#")
                local id=count==1 and lookup[kind..":"..text]
                local value=tonumber(clean:match("%d+%.?%d*"))
                if id and value and not seen[id] then
                    seen[id]=true
                    table.insert(result.filters,{id=id,value={min=value,max=value}})
                    if #result.filters>=6 then break end
                end
            else
                remaining=tonumber(line:match("^Implicits: (%d+)$"))
            end
        end
        return result
    end
end

local function evaluateMarket(b, opts)
    local tab=b.itemsTab
    for _,slotName in ipairs(opts.slots or {}) do
        local slot=tab.slots[slotName]
        if not slot or not tab.items[slot.selItemId] then return {error="empty_slot"} end
    end
    local plan
    if opts.profile then
        local err=selectSkill(b,opts)
        if err then return {error=err} end
        local _,index=fields(b)
        local graph=inspectMechanics(b,index,opts.profile)
        plan,err=profilePlan(index,graph,opts.profile,opts.overrides)
        if not plan then return {error=err} end
        configure(b,plan.settings)
        plan.unmet=mechanics.check(plan,b.calcsTab.mainOutput)
        if plan.unmet and opts.profile~="baseline" then return {error=plan.unmet} end
    elseif opts.skill or opts.group then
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
    if not plan or opts.noBanner then
        b.buildFlag=true
        frame()
    end
    local h=heroSnapshot(b)
    if plan then h.hero.profile=plan end
    if opts.group and h.hero.group~=opts.group then return {error="wrong_skill_group"} end
    if not plan and opts.skill and not opts.group and h.hero.skill~=opts.skill then return {error="wrong_skill_part"} end
    local output={hero=h.hero,base=h.stats,queries={},trials={}}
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
    local function trial(replacements)
        local names,unknown,links={},{},{}
        for _,swap in ipairs(replacements) do
            local id=tab.slots[swap.slot].selItemId
            local item=new("Item"):Item(swap.raw)
            assert(original[id] and item.base and item.name and tab:IsItemValidForSlot(item,swap.slot))
            item.id=id
            item:BuildModList()
            tab.items[id]=item
            local req=item.requirements or {}
            assert(math.max(req.level or 0,req.runeLevel or 0)<=b.characterLevel)
            table.insert(names,item.name)
            selectors[swap.raw]=selectors[swap.raw] or selectMods(item,swap.raw)
            table.insert(links,selectors[swap.raw])
            for _,list in ipairs({item.implicitModLines,item.explicitModLines,item.enchantModLines}) do
                for _,line in ipairs(list) do
                    if not line.modList or line.extra then table.insert(unknown,line.line or "?") end
                end
            end
        end
        wipeGlobalCache()
        b.calcsTab:BuildOutput()
        local env=b.calcsTab.mainEnv
        assert(env.weaponSet==h.hero.weaponSet and env.player.mainSkill.activeEffect.grantedEffect.name==h.hero.skill)
        if plan and not plan.unmet then
            local unmet=mechanics.check(plan,b.calcsTab.mainOutput) or mechanics.checkSources(plan,b)
            if unmet then return {error=unmet} end
        end
        local stats={}
        for _,key in ipairs(opts.metrics) do
            local v=b.calcsTab.mainOutput[key]
            if type(v)=="boolean" or (type(v)=="number" and math.abs(v)<math.huge) then stats[key]=v end
        end
        return {names=names,stats=stats,unparsed=unknown,selectors=links}
    end
    for _,swaps in ipairs(opts.swaps or {}) do
        local ok,result=pcall(trial,swaps)
        for id,item in pairs(original) do tab.items[id]=item end
        table.insert(output.trials,ok and result or {error="incompatible_item_or_skill"})
    end
    if opts.swaps then
        wipeGlobalCache()
        b.calcsTab:BuildOutput()
        for _,key in ipairs(opts.metrics) do
            local actual,expected=b.calcsTab.mainOutput[key],h.stats[key]
            if type(expected)=="boolean" then assert(actual==expected)
            elseif type(expected)=="number" then assert(math.abs(actual-expected)<0.01) end
        end
    end
    return output
end
