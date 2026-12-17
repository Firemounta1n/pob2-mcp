-- Detached workers only. A visible option or a modifier that benefits from
-- a condition is evidence of relevance, never proof of uptime.
local function selectSkill(b, opts)
    local selected, part
    for i,group in ipairs(b.skillsTab.socketGroupList) do
        if group.enabled and (not opts.group or i==opts.group) then
            if opts.skill then
                for j,skill in ipairs(group.displaySkillList or {}) do
                    if skill.activeEffect.grantedEffect.name==opts.skill then
                        if selected then return "ambiguous_skill" end
                        selected,part=i,j
                    end
                end
                if selected~=i then
                    for _,gem in ipairs(group.gemList) do
                        if gem.enabled and gem.nameSpec==opts.skill then
                            if selected then return "ambiguous_skill" end
                            selected=i
                        end
                    end
                end
            elseif i==(opts.group or b.mainSocketGroup) then
                selected=i
            end
        end
    end
    if not selected then return "inactive_skill" end
    local group=b.skillsTab.socketGroupList[selected]
    if part then group.mainActiveSkill=part end
    b.mainSocketGroup=selected
    wipeGlobalCache()
    b.calcsTab:BuildOutput()
    local main=b.calcsTab.mainEnv.player.mainSkill
    if b.mainSocketGroup~=selected or main.socketGroup~=group then return "inactive_skill" end
    -- Summons and multi-effect gems can have distinct gem and effect names.
    -- Accept an alias only when the selected effect came from that gem.
    local gem=main.activeEffect.srcInstance
    if opts.skill and main.activeEffect.grantedEffect.name~=opts.skill
        and not (gem and gem.nameSpec==opts.skill) then return "wrong_skill_part" end
end

local function origin(b,m)
    local src=m.source or "unknown"
    local kind,id=src:match("^(%a+):?(%d*)")
    local node=kind=="Tree" and b.spec.nodes[tonumber(id)]
    local item=kind=="Item" and b.itemsTab.items[tonumber(id)]
    return {stat=m.name,source=src,name=node and node.dn or item and item.name or nil}
end

local function thresholds(b,actor)
    local result,seen={},{}
    local function scan(m)
        if m.source=="Config" or m.source=="Base" then return end
        for _,clause in ipairs(m) do
            local key,n=clause.var or clause.stat,clause.threshold
            if (clause.type=="MultiplierThreshold" or clause.type=="StatThreshold")
                and type(n)=="number" and type(key)=="string" then
                local row=origin(b,m)
                local id=table.concat({row.source,row.stat,key,n},"/")
                if not seen[id] then
                    row.key,row.threshold=key,n
                    row.upper=clause.upper or nil
                    if type(m.value)=="number" then row.value=m.value end
                    table.insert(result,row)
                    seen[id]=true
                end
            end
        end
    end
    local parent=actor.mainSkill.skillModList
    while parent do
        if parent.mods then
            for _,list in pairs(parent.mods) do
                for _,m in ipairs(list) do scan(m) end
            end
        else
            for _,m in ipairs(parent) do scan(m) end
        end
        parent=parent.parent
    end
    table.sort(result,function(a,b)
        return a.key..a.threshold..a.source..a.stat < b.key..b.threshold..b.source..b.stat
    end)
    return result
end

local function fields(b)
    local c,env=b.configTab,b.calcsTab.mainEnv
    local db,out=env.player.modDB,b.calcsTab.mainOutput
    local limits={multiplierRage=out.MaximumRage,
        multiplierMinionRage=env.minion and env.minion.output.MaximumRage,
        skillForkCount=out.ForkCountMax,skillChainCount=out.ChainMax,
        skillPierceCount=out.PierceCountString~="All targets" and out.PierceCount}
    local counters={skillForkCount="ForkedCount",skillChainCount="ChainCount",skillPierceCount="PiercedCount"}
    local list,index,section={},{},nil
    for _,opt in ipairs(require("Modules.ConfigOptions")) do
        if opt.section then section=StripEscapes(opt.section) end
        local k=opt.var
        local ctrl=k and c.varControls[k]
        if ctrl and opt.type~="text" and section~="Quest Rewards" and not k:match("^quest")
            and section~="Custom Modifiers" and ctrl:IsShown() then
            local row={var=k,section=section,label=StripEscapes(opt.label or k),type=opt.type,
                input=c.input[k],default=c.defaultState[k],placeholder=c.placeholder[k]}
            local function condition(key,actor,used,who)
                if type(key)~="string" or not actor then return end
                row.condition,row.actor=key,who
                -- Some controls share a visibility condition with a different
                -- effect (for example totem hits and player hits).
                if k=="condition"..key or k=="conditionEnemy"..key or k=="minionsCondition"..key then
                    row.effective=not not actor.modDB:GetCondition(key,actor.mainSkill and actor.mainSkill.skillCfg)
                end
                local sources=(used or {})[key] or {}
                row.dependents={}
                for i=1,math.min(6,#sources) do
                    table.insert(row.dependents,origin(b,sources[i]))
                end
                if #sources>6 then row.more=#sources-6 end
            end
            condition(opt.ifCond,env.player,env.conditionsUsed,"player")
            condition(opt.ifEnemyCond,env.enemy,env.enemyConditionsUsed,"enemy")
            condition(opt.ifMinionCond,env.minion,env.minionConditionsUsed,"minion")
            for _,key in ipairs({"ifSkill","ifNode","ifFlag","ifPlayerFlag","ifMinionFlag","ifMult","ifSkillType","ifOption"}) do
                local val=opt[key]
                if type(val)=="string" or type(val)=="number" then row[key]=val end
            end
            local flag=row.ifPlayerFlag or row.ifFlag
            if flag and db.mods[flag] then
                row.providers={}
                for _,m in ipairs(db.mods[flag]) do
                    if m.source~="Config" and #row.providers<6 then table.insert(row.providers,origin(b,m)) end
                end
            end
            local limit=limits[k]
            local counter=k:gsub("^%l",string.upper)
            if row.ifSkill and k:match("Stacks$") then
                limit=db:GetMultiplier(counter.."Limit")
            elseif row.ifSkill and k:match("Stages$") then
                limit=db:GetMultiplier((counter:gsub("Stages$","MaxStages")))
            end
            if limit and limit>=1 and limit<math.huge then
                row.maximum=math.floor(limit)
                row.counter=counters[k] or row.ifMult or k:match("^multiplier(.+)") or counter
            end
            local combat=section=="When In Combat" or section=="For Effective DPS"
            if (opt.type=="check" and (combat or section=="Skill Options")) or row.maximum then
                row.adjustable=true
            end
            if (combat and opt.type=="check" and
                (k:match("^condition") or k:match("^buff") or k:match("^use.+Charges$")))
                or k=="parryActive" or k=="conditionEmpowered" or k=="multiplierKilledRecently"
                or k:match("^minionsUse.+Charges$")
                or row.maximum then
                row.transient=opt.type=="check" or opt.type=="count" or opt.type=="countAllowZero"
            end
            table.insert(list,row)
            index[k]=row
        end
    end
    return list,index
end

local profileNames={"baseline","mapping","boss","burst"}
local targets={mapping="None",boss="Pinnacle",burst="Pinnacle"}
local function neutralInputs(index)
    local settings={}
    for k,row in pairs(index) do
        if row.transient and ((row.input and row.input~=0) or
            (row.type=="countAllowZero" and row.input==nil and row.placeholder and row.placeholder~=0)) then
            local neutral=false
            if row.type~="check" then neutral=0 end
            settings[k]=neutral
        end
    end
    return settings
end
local function profilePlan(index,graph,name,overrides)
    local plan={name=name,settings=neutralInputs(index),reasons={},warnings={}}
    for k in pairs(plan.settings) do plan.reasons[k]="Clear temporary override. Native effects still apply." end
    local function set(k,value,reason)
        plan.settings[k]=value
        plan.reasons[k]=reason
    end
    if name~="baseline" then
        if not index.enemyIsBoss then return nil,"missing_enemy_preset" end
        set("enemyIsBoss",targets[name],"Assumed encounter")
    end
    if name=="mapping" and index.conditionKilledRecently then
        set("conditionKilledRecently",true,"Assume a recent kill while clearing")
    end
    local err=mechanics.resolve(graph,index,name,overrides or {},plan)
    if err then return nil,err end
    for k,v in pairs(overrides or {}) do
        local row=index[k]
        local resource=k:match("^override(%u%a+Charges)$")
        -- Charge counts have already been checked with their parent switches.
        if not (resource and graph.charges[resource]) and (not row or not row.adjustable or not (
            (row.type=="check" and type(v)=="boolean") or
            (row.maximum and type(v)=="number" and v>=0 and v<=row.maximum and v%1==0)
        )) then return nil,"invalid_profile_assumption_"..k end
        set(k,v,"Explicit scenario assumption")
    end
    return plan
end

local function configure(b,settings)
    local c=b.configTab
    local env=b.calcsTab.mainEnv
    local skill=env.player.mainSkill.activeEffect.grantedEffect
    local group,weapon=b.mainSocketGroup,env.weaponSet
    for k,v in pairs(settings) do c.input[k]=v end
    c:UpdateControls()
    c:BuildModList()
    wipeGlobalCache()
    b.calcsTab:BuildOutput()
    env=b.calcsTab.mainEnv
    assert(group==b.mainSocketGroup and weapon==env.weaponSet and
        skill==env.player.mainSkill.activeEffect.grantedEffect,"unstable_profile_skill")
end

-- A manual checkbox must not become evidence for itself. Inspect a
-- neutral copy, then restore the actual inputs before planning any sets.
local function inspectMechanics(b,index,profile)
    local neutral=neutralInputs(index)
    local c=b.configTab
    local target=targets[profile]
    if target and target~=c.input.enemyIsBoss then neutral.enemyIsBoss=target end
    local id=c.activeConfigSetId
    local original=c.configSets[id]
    if next(neutral) then
        c.configSets[id]=copyTable(original)
        c:SetActiveConfigSet(id,false,true)
        configure(b,neutral)
    end
    local env=b.calcsTab.mainEnv
    local points=thresholds(b,env.player)
    local clean=index
    if next(neutral) then clean=select(2,fields(b)) end
    local graph=mechanics.inspect(b,clean,points)
    if next(neutral) then
        c.configSets[id]=original
        c:SetActiveConfigSet(id,false,true)
        configure(b,{})
    end
    return graph,points
end

local function profileStats(b,metrics)
    local out=b.calcsTab.mainOutput
    local minion=b.calcsTab.mainEnv.minion
    local stats={}
    local function collect(actor,prefix)
        for _,k in ipairs(metrics) do
            local v=actor[k]
            if type(v)=="boolean" or (type(v)=="number" and math.abs(v)<math.huge) then
                stats[prefix..k]=v
            end
        end
    end
    collect(out,"")
    if minion then collect(minion.output,"Minion.") end
    return stats
end

-- Single-variable sensitivity against the same baseline. Never combine
-- favorable switches or use a measured delta as evidence of availability.
local function probeFields(b,rows,breakpoints,metrics)
    local c=b.configTab
    local base=profileStats(b,metrics)
    local id=c.activeConfigSetId
    local original=copyTable(c.configSets[id])
    local probes,seen,skipped={},{},{}
    local function test(k,value)
        local key=k.."/"..tostring(value)
        if seen[key] then return end
        seen[key]=true
        c.configSets[id]=copyTable(original)
        c:SetActiveConfigSet(id,false,true)
        if not pcall(configure,b,{[k]=value}) then
            table.insert(skipped,{var=k,value=value,reason="incompatible_calculation"})
            return
        end
        local delta={}
        for stat,v in pairs(profileStats(b,metrics)) do
            local before=base[stat]
            if type(v)=="number" and type(before)=="number" and math.abs(v-before)>0.00001 then
                delta[stat]=v-before
            end
        end
        if next(delta) then table.insert(probes,{var=k,value=value,delta=delta}) end
    end
    for _,row in ipairs(rows) do
        if row.adjustable and row.type=="check" then
            test(row.var,not original.input[row.var])
        elseif row.maximum then
            local name=row.counter
            for _,t in ipairs(breakpoints) do
                if name==t.key and t.threshold>0 and t.threshold<=row.maximum then
                    test(row.var,t.threshold-1)
                    test(row.var,t.threshold)
                end
            end
            test(row.var,row.maximum)
        end
    end
    c.configSets[id]=original
    c:SetActiveConfigSet(id,false,true)
    configure(b,{})
    local after=profileStats(b,metrics)
    for k,v in pairs(base) do
        assert(after[k]==v or (type(v)=="number" and math.abs(v-after[k])<0.00001),"unstable_baseline")
    end
    return probes,skipped
end

local function evaluateProfiles(b,opts)
    local err=selectSkill(b,opts)
    if err then return {error=err} end
    local c=b.configTab
    local original=c.activeConfigSetId
    local env=b.calcsTab.mainEnv
    local snap=heroSnapshot(b)
    local result={hero=snap.hero,current=profileStats(b,opts.metrics),enemyLevel=c.enemyLevel,
        enemyIsBoss=c.input.enemyIsBoss,profiles={}}
    result.hero.unsaved=nil
    local effect=env.player.mainSkill.activeEffect
    result.hero.gem=effect.srcInstance and effect.srcInstance.nameSpec
    result.hero.activeSkill=env.player.mainSkill.socketGroup.mainActiveSkill
    result.hero.part=effect.srcInstance and effect.srcInstance.skillPart
    result.hero.statSet=effect.statSet and effect.statSet.index
    result.hero.minionSkill=env.minion and env.minion.mainSkill.activeEffect.grantedEffect.name
    if opts.mode=="verify" then
        result.reloaded={current=result.current}
        for name,id in pairs(opts.sets) do
            if not c.configSets[id] then return {error="missing_profile"} end
            c:SetActiveConfigSet(id,false,true)
            configure(b,{})
            result.reloaded[name]=profileStats(b,opts.metrics)
        end
        return result
    end
    local rows,index=fields(b)
    local graph,points=inspectMechanics(b,index)
    result.mechanics=graph
    if opts.mode=="analyze" then
        result.fields=rows
        result.thresholds=points
        if env.minion then result.minionThresholds=thresholds(b,env.minion) end
        result.skills={}
        for _,s in ipairs(snap.skills) do
            if s.enabled then table.insert(result.skills,s) end
        end
        result.profiles=nil
        return result
    end
    local titles={}
    for _,set in pairs(c.configSets) do if set.title then titles[set.title]=true end end
    local scenarios={}
    -- Calculate probability evidence against each intended target before
    -- switching any sets. Avoid carrying an easier target into a boss setup.
    if c.input.enemyIsBoss then scenarios[c.input.enemyIsBoss]=graph end
    for _,name in ipairs(profileNames) do
        local target=targets[name]
        if target and not scenarios[target] then scenarios[target]=inspectMechanics(b,index,name) end
    end
    for _,name in ipairs(profileNames) do
        local scenario=scenarios[targets[name]] or graph
        local plan,reason=profilePlan(index,scenario,name,opts.assumptions and opts.assumptions[name])
        if not plan then return {error=reason} end
        local title="MCP "..name
        local i=1
        while titles[title] do
            i=i+1
            title="MCP "..name.." ("..i..")"
        end
        local set=c:CopyConfigSet(original,title)
        c:SetActiveConfigSet(set.id,false,true)
        configure(b,plan.settings)
        plan.unmet=mechanics.check(plan,b.calcsTab.mainOutput)
        plan.stats=profileStats(b,opts.metrics)
        plan.enemyLevel,plan.enemyIsBoss=c.enemyLevel,c.input.enemyIsBoss
        if opts.mode=="apply" then plan.id,plan.title=set.id,title end
        result.profiles[name]=plan
        if name=="baseline" and opts.mode=="suggest" then
            local available=fields(b)
            result.probes,result.skipped=probeFields(b,available,thresholds(b,b.calcsTab.mainEnv.player),opts.metrics)
        end
    end
    if opts.mode=="apply" then
        c:SetActiveConfigSet(original,false,true)
        configure(b,{})
        result.xml=assert(b:SaveDB("MCP"))
    end
    return result
end
