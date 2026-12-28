-- Resolve pre-use states from PoB's active effects and typed stats. Never
-- parse descriptions or use a class, skill name or group number as a rule.
local mechanics={}
do
local aliases={ParryDebuff="Parried",FullyBrokenArmour="ArmourBroken",Shock="Shocked",
    Ignite="Ignited",Freeze="Frozen",Poison="Poisoned",Maim="Maimed",Bleed="Bleeding"}
local function canonical(key)
    local name=key:lower():gsub("^%l",string.upper):gsub("_(%l)",string.upper)
    return aliases[name] or name
end

-- Read only this level and stat set, including supports that PoB actually
-- attached to the active effect. A missing numeric value is not a grant.
local function eachStat(effect,visit)
    local sets=effect.grantedEffect.statSets
    local part=effect.statSet
    local set=part and part.statSet or (sets and sets[part and part.index or 1])
    if not set then return end
    for _,pair in ipairs(set.constantStats or {}) do visit(pair[1],pair[2]) end
    local level=(set.levels or {})[effect.level] or {}
    for i,key in ipairs(set.stats or {}) do visit(key,level[i]) end
end

local function skillFacts(s,group,weaponSet,main)
    local e=s.activeEffect
    local socket=s.socketGroup
    local types=s.skillTypes
    local fact={group=group,skill=e.grantedEffect.name,selected=s==main,
        weaponSet=socket.usingSkillSet,available=socket["set"..weaponSet]~=false,
        produces={},consumes={},requires={},blocked={}}
    if s.disableReason or e.statSet.skillFlags.disable or (socket.usingSkillSet and
        socket.usingSkillSet~=weaponSet and not socket["set"..weaponSet]) then fact.available=false end
    local function produces(key,via,value,cost,trigger)
        table.insert(fact.produces,{effect=key,via=via,amount=value,spends=cost,event=trigger})
    end
    for label,id in pairs(SkillType) do
        if types[id] then
            local cost=label:match("^SkillConsumes(.+)") or label:match("^Consumes(.+)")
            local gain=label:match("^Applies(.+)")
            if cost and cost~="Charges" then
                cost=cost:gsub("OnUse$","")
                fact.consumes[aliases[cost] or cost]=true
            end
            if gain then produces(aliases[gain] or gain,label) end
        end
    end
    if types[SkillType.EmpowersOtherSkill] then
        produces("Empowered","EmpowersOtherSkill",nil,nil,"use empowering skill")
    end
    for _,effect in ipairs(s.effectList or {e}) do
        eachStat(effect,function(stat,value)
            local key=stat:lower()
            local required=key:match("^active_skill_requires_x_(%a+_charges)$")
            if required and type(value)=="number" and value>0 then
                fact.requires[canonical(required)]=value
            end
            local during=key:match("^cannot_gain_(%a+_charges)_during_skill$")
            local blocked=during or key:match("^skill_cannot_generate_(%a+_charges)$")
            if during then
                fact.blockedDuring=fact.blockedDuring or {}
                fact.blockedDuring[canonical(during)]=true
            end
            if blocked then fact.blocked[canonical(blocked)]=true end
            local cost,gain=key:match("^consume_([%a_]+)_on_hit_to_gain_x_(%a+_charges)$")
            if cost and gain and type(value)=="number" and value>0 then
                fact.consumes[canonical(cost)]=true
                produces(canonical(gain),stat,value,canonical(cost),"hit")
            end
            local resource,event=key:match("^gain_x_(%a+)_on_([%a_]+)$")
            if resource and type(value)=="number" and value>0 then
                produces(canonical(resource),stat,value,nil,event)
            end
            local reward,rarity=key:match("^skill_grant_x_(%a+_charges)_against_([%a_]+)$")
            if reward and type(value)=="number" and value>0 then
                produces(canonical(reward),stat,value,nil,rarity)
            end
            local spend=key:match("consumes?_x_(%a+)_to_")
            if spend and type(value)=="number" and value>0 then
                fact.consumes[canonical(spend)]=value
            end
            if key:match("^consume_.*_charge_every_x_ms$") then
                for token in key:gmatch("%a+") do
                    local name=canonical(token).."Charges"
                    if SkillType["SkillConsumes"..name.."OnUse"] then fact.consumes[name]="periodic" end
                end
            end
        end)
    end
    if types[SkillType.CannotConsumeCharges] then fact.cannotConsumeCharges=true end
    table.sort(fact.produces,function(a,b) return a.via<b.via end)
    return fact
end

local ailments={
    Bleeding="BleedChance",Poisoned="PoisonChance",Ignited="IgniteChance",
    Shocked="ShockChance",Frozen="FreezeChance",Chilled="CurrentChill",
    ArmourBroken="ArmourBreakPerHit",Stunned="HeavyStunBuildupAvg",
}
local statusKeys={Parried="parryActive",Empowered="conditionEmpowered"}
-- A secondary damage stat set can omit the activation gate. Read that
-- requirement from the base skill without granting any on-hit resources.
function mechanics.rotation(b)
    local env=b.calcsTab.mainEnv
    local s=env.player.mainSkill
    local fact=skillFacts(s,b.mainSocketGroup,env.weaponSet,s)
    local effect=s.activeEffect
    eachStat({grantedEffect=effect.grantedEffect,level=effect.level},function(stat,value)
        if stat:lower()=="active_skill_requires_x_glory" and type(value)=="number" and value>0 then
            fact.glory=value
        end
    end)
    fact.banner=not not s.skillTypes[SkillType.Banner]
    return fact
end
local function control(key)
    return statusKeys[key] or "conditionEnemy"..key
end

function mechanics.inspect(b,index,breakpoints)
    local env,out=b.calcsTab.mainEnv,b.calcsTab.mainOutput
    local main=env.player.mainSkill
    local graph={skills={},charges={},counters={},conditions={},weaponSet=env.weaponSet}
    local groups={}
    for i,g in ipairs(b.skillsTab.socketGroupList) do groups[g]=i end
    for _,s in ipairs(env.player.activeSkillList) do
        local group=groups[s.socketGroup]
        if group and s.socketGroup.enabled and s.activeEffect.enabled~=false then
            local fact=skillFacts(s,group,env.weaponSet,main)
            if fact.selected or #fact.produces>0 or next(fact.consumes) or next(fact.requires) then
                table.insert(graph.skills,fact)
                if fact.selected then graph.main=#graph.skills end
            end
        end
    end
    local flags=main.activeEffect.statSet.skillFlags
    graph.triggered=not not main.skillTypes[SkillType.Triggered]
    graph.critChance=flags.hit and out.CritChance or 0
    graph.proxy=not not (main.skillTypes[SkillType.UsedByProxy] or flags.totem or flags.trap or flags.mine)
    graph.canEmpower=not not (flags.attack and main.skillTypes[SkillType.Melee] and
        not main.skillTypes[SkillType.Triggered] and
        env.player.modDB:GetMultiplier("EmpoweringWarcryCount")>0)
    for k,row in pairs(index) do
        local resource=k:match("^use(%u%a+Charges)$")
        if resource and out[resource.."Max"] and b.configTab.varControls["override"..resource] then
            local limit=out[resource.."Max"]
            local floor=out[resource.."Min"] or 0
            graph.charges[resource]={maximum=limit,minimum=floor,override="override"..resource,
                input=b.configTab.input["override"..resource]}
        elseif row.maximum then
            local threshold
            for _,t in ipairs(breakpoints) do
                if row.counter==t.key and not t.upper and t.threshold>0 and t.threshold<=row.maximum then
                    threshold=math.max(threshold or 0,t.threshold)
                end
            end
            local entry={maximum=row.maximum,threshold=threshold,counter=row.counter,skill=row.ifSkill}
            if row.ifSkill then
                for _,s in ipairs(env.player.activeSkillList) do
                    local g=s.socketGroup
                    if g and g.enabled and not s.disableReason and s.activeEffect.grantedEffect.name==row.ifSkill then
                        if g["set"..env.weaponSet]~=false then entry.group=groups[g]
                        else entry.otherSet=g.usingSkillSet end
                    end
                end
            end
            if row.ifPlayerFlag or row.ifMinionFlag then
                local actor=row.ifMinionFlag and env.minion or env.player
                entry.gain=actor and actor.mainSkill.skillModList:Flag(nil,row.ifMinionFlag or row.ifPlayerFlag) or false
                if row.ifMinionFlag then entry.threshold=nil end
            end
            graph.counters[k]=entry
        end
    end
    -- A chance is a diagnostic. In particular ShockChance does not tell
    -- us the magnitude of the shock, and break per hit is not a full break.
    for key,stat in pairs(ailments) do
        if index[control(key)] or (key=="ArmourBroken" and index.scavengedPlatingStacks) then
            local row=index[control(key)]
            graph.conditions[key]={stat=stat,value=out[stat] or 0,effective=row and row.effective}
        end
    end
    graph.minion=env.minion~=nil
    return graph
end

-- Trace back from a needed resource to an available action. A hit from
-- the selected skill happens too late to pay its own up-front cost.
local function route(graph,key,profile,visiting)
    if visiting[key] then return end
    visiting[key]=true
    for _,s in ipairs(graph.skills) do
        if s.available and not s.selected and not s.blocked[key] and not next(s.requires) then
            for _,p in ipairs(s.produces) do
                local eligible=p.event~="rare_monsters" and
                    (p.event~="unique_monsters" or profile~="mapping") and
                    (p.event~="normal_and_magic_monsters" or profile=="mapping")
                if p.effect==key and eligible then
                    local path={}
                    if p.spends then path=route(graph,p.spends,profile,visiting) end
                    if path then
                        table.insert(path,{group=s.group,skill=s.skill,effect=key,
                            spends=p.spends,event=p.event,amount=p.amount})
                        visiting[key]=nil
                        return path
                    end
                end
            end
        end
    end
    visiting[key]=nil
end

function mechanics.resolve(graph,index,name,explicit,plan)
    local main=graph.skills[graph.main]
    if not main or not main.available then return "inactive_skill" end
    local claimed,spent={},{}
    plan.requirements=main.requires
    local function note(reason) table.insert(plan.warnings,reason) end
    local function set(k,value,why)
        if explicit[k]==nil then plan.settings[k],plan.reasons[k]=value,why end
    end
    local function describe(path)
        local labels={}
        for _,step in ipairs(path) do table.insert(labels,step.skill.." ("..step.group..")") end
        return table.concat(labels," -> ")
    end
    local burst=name=="burst"
    local combat=name~="baseline"
    local keys={}
    for key in pairs(graph.charges) do table.insert(keys,key) end
    table.sort(keys)
    for _,key in ipairs(keys) do
        local c=graph.charges[key]
        local use,k="use"..key,c.override
        local count=explicit[k]
        local need=main.requires[key]
        local cost=need or (main.consumes[key] and 1)
        if c.input and c.input~=0 then set(k,0,"Clear inherited charge count") end
        if count~=nil and (type(count)~="number" or count%1~=0 or count<1 or
            count>c.maximum or count<c.minimum or explicit[use]==false) then
            return "invalid_profile_assumption_"..k
        end
        if count~=nil or explicit[use]==true then
            if main.cannotConsumeCharges and need then return "cannot_consume_"..key end
            if count then set(use,true,"Explicit charge count") end
            if need and (count or c.maximum)-c.minimum<need then return "insufficient_"..key end
            note("Explicit "..key.." bypasses setup inference. Confirm an independent source or reapplication.")
        elseif combat and explicit[use]~=false and cost and not main.cannotConsumeCharges then
            local path=route(graph,key,name,{})
            if path then
                local gain=path[#path].amount or 1
                local amount=math.min(c.maximum,c.minimum+(name=="boss" and cost or gain))
                local conflict
                for _,step in ipairs(path) do
                    if step.spends and (explicit[control(step.spends)] or spent[step.spends]) then
                        conflict=step.spends
                    end
                end
                if conflict then
                    note("Cannot reuse "..conflict.." to prepare "..key)
                elseif gain>=cost and amount-c.minimum>=cost then
                    for _,step in ipairs(path) do if step.spends then spent[step.spends]=true end end
                    claimed[key]=path
                    set(use,true,"Before use: "..describe(path).." -> "..main.skill)
                    set(k,amount,name=="boss" and "Minimum for one use" or "One setup, capped by PoB")
                    for _,other in ipairs(graph.skills) do
                        if other.available and other.consumes[key]=="periodic" then
                            note(other.skill.." also spends "..key.." periodically. Assumes use before the next drain.")
                        end
                    end
                end
            end
        end
        if need and not (explicit[use] or count or claimed[key]) then
            note("Missing pre-use requirement: "..need.." removable "..key..". Reference calculation only.")
        end
    end
    plan.setup=claimed
    if not combat then return end
    for key in pairs(spent) do
        local k=control(key)
        if index[k] then set(k,false,"Spent during setup. Reapplication is not assumed.") end
    end
    for key in pairs(main.consumes) do
        local k=control(key)
        if index[k] and index[k].adjustable and not spent[key] then
            local path=route(graph,key,name,{})
            if path and explicit[k]==nil then
                set(k,true,"Before consumption by "..main.skill..": "..describe(path))
                claimed[key]=path
            end
        end
    end
    if burst and index.conditionEmpowered and graph.canEmpower and explicit.conditionEmpowered==nil then
        local path=route(graph,"Empowered",name,{})
        if path then
            set("conditionEmpowered",true,"Conditional melee window after "..describe(path))
            claimed.Empowered=path
        else
            note("No same-set empowering action. Confirm weapon swapping before assuming Empowered.")
        end
    end
    for k,c in pairs(graph.counters) do
        if explicit[k]~=nil then
            -- Manual scenarios take precedence over all inferred counters.
        elseif c.gain then
            local path=route(graph,c.counter,name,{})
            local value=burst and c.maximum or (path and c.threshold)
            if value then
                set(k,value,burst and "Conditional peak at PoB's limit" or "Assume the selected skill's breakpoint before use")
                if path then
                    claimed[c.counter]=path
                    if (path[#path].amount or 0)<value then
                        note(describe(path).." alone needs repeated gains for "..value.." "..c.counter..". Uptime unknown.")
                    end
                else
                    note("PoB exposes a gain flag for "..c.counter..". Verify the source and duration.")
                end
            end
        elseif c.group and burst then
            if k=="scavengedPlatingStacks" then
                if graph.conditions.ArmourBroken and graph.conditions.ArmourBroken.value>0 then
                    set(k,c.maximum,"Conditional on fully breaking armour and reaching the stack limit")
                else
                    note("No measured armour break on this skill. Confirm a full break before assuming stacks.")
                end
            else
                set(k,c.maximum,"Assume full stacks or stages from active group "..c.group)
            end
        elseif c.otherSet and burst then
            note(c.skill.." belongs to weapon set "..c.otherSet..". Confirm a swap before assuming stacks.")
        elseif name=="mapping" and c.threshold and k:match("^skill%a+Count$") then
            set(k,c.threshold,"Later projectile hit at a modeled breakpoint")
        end
    end
    if not graph.minion and not graph.proxy then
        if graph.triggered and index.conditionTriggeredSkillRecently then
            set("conditionTriggeredSkillRecently",true,"Assume a previous trigger of the selected skill")
        end
        if graph.critChance>=100 and index.conditionCritRecently and explicit.conditionCritInPast8Sec~=false then
            set("conditionCritRecently",true,"Prior hit at 100% critical chance")
        end
        for key,row in pairs(graph.conditions) do
            local k=control(key)
            if index[k] and index[k].adjustable and not spent[key] and not row.effective and
                (key=="Bleeding" or key=="Poisoned" or key=="Ignited") and row.value>=100 then
                set(k,true,"After a prior hit at 100% "..row.stat..". Assumes a susceptible target.")
            end
        end
    end
    table.sort(plan.warnings)
end

-- Check the actual result as well as the inferred setup. Converted and
-- minimum charges do not necessarily count as removable charges.
function mechanics.check(plan,out)
    for key,n in pairs(plan.requirements) do
        if (out["Removable"..key] or 0)<n then return "unmet_"..key end
    end
    for k,value in pairs(plan.settings) do
        local res=k:match("^override(%u%a+Charges)$")
        if res and value>0 and (out[res]~=value or (out[res.."Max"] or 0)<value) then
            return "invalid_count_"..res
        end
    end
end

-- A swap may remove a granted skill or one of its supports while leaving
-- the main skill intact. An unchanged config checkbox cannot detect this.
function mechanics.checkSources(plan,b,env,touched)
    env=env or b.calcsTab.mainEnv
    for _,path in pairs(plan.setup) do
        for _,step in ipairs(path) do
            local socket=b.skillsTab.socketGroupList[step.group]
            if touched and socket and socket.sourceItem and touched[socket.sourceItem.id] then
                return "lost_source_"..step.effect
            end
            local found=false
            for _,s in ipairs(env.player.activeSkillList) do
                if socket and socket.enabled and s.socketGroup==socket and s.activeEffect.enabled~=false
                    and s.activeEffect.grantedEffect.name==step.skill then
                    local action=skillFacts(s,step.group,env.weaponSet,env.player.mainSkill)
                    for _,p in ipairs(action.produces) do
                        if action.available and not action.blocked[step.effect] and p.effect==step.effect
                            and p.spends==step.spends and (p.amount or 0)>=(step.amount or 0) then
                            found=true
                        end
                    end
                end
            end
            if not found then return "lost_source_"..step.effect end
        end
    end
end
end
