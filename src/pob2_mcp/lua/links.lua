-- Evaluate support combinations on the original group in a detached worker.
-- Unchanged gems retain their original instances and levels. Only permutations
-- of newly inserted support gems are collapsed. No scores are added together.
-- Match the edit guard in control.lua. Never return the raw source string
-- (it can include the player's item name). Applies to detached analyses only.
local function activeSkillGrant(group)
    if not group then return end
    local src=type(group.source)=="string" and group.source or ""
    if group.sourceNode or src:match("^Tree:") then return "tree" end
    if group.sourceItem or src:match("^Item:") then return "item" end
    if group.source then return "other" end
end

local function searchLinks(b,q,ctx)
    local slots, original, occupied = {}, {}, {}
    local replaceable = {}
    for _,index in ipairs(ctx.slots) do
        replaceable[index]=true
        local name=ctx.current[index].name
        original[#original+1]=name
        occupied[name]=true
    end
    for _,index in ipairs(q.sockets or ctx.slots) do
        if not replaceable[index] then return {error="bad_support_socket"} end
        slots[#slots+1]=index
        replaceable[index]=nil
    end
    if #slots==0 or #slots>5 then return {error="no_support_sockets"} end
    table.sort(slots)
    local catalogue, blocked, candidates = {}, {}, {}
    for _,name in ipairs(q.exclude or {}) do blocked[name]=true end
    for _,data in ipairs(ctx.candidates) do
        if catalogue[data.name]~=nil then catalogue[data.name]=false
        else catalogue[data.name]=data end
    end
    local function add(name)
        if not catalogue[name] then return false end
        if not occupied[name] and not blocked[name] then candidates[#candidates+1]=catalogue[name] end
        return true
    end
    if q.candidates then
        for _,name in ipairs(q.candidates) do
            if not add(name) then return {error="unknown_or_ambiguous_support:"..name} end
        end
    else
        for _,data in ipairs(ctx.candidates) do add(data.name) end
    end
    local primary=q.metrics[1]
    local bounds={minimum=q.minimum or {},maximum=q.maximum or {}}
    for _,values in pairs(bounds) do
        for key in pairs(values) do
            if ctx.baseline[key]==nil and ctx.baseCosts[key]==nil then
                return {error="unknown_bound:"..key}
            end
        end
    end
    local function passes(row)
        local function get(k) return row.stats[k] or row.costs[k] end
        for key,v in pairs(bounds.minimum) do if not get(key) or get(key)<v then return "minimum_"..key end end
        for key,v in pairs(bounds.maximum) do if not get(key) or get(key)>v then return "maximum_"..key end end
        if not q.allowTradeoffs then
            for _,flag in ipairs(row.flags) do
                if flag=="longer_cooldown" or flag=="reduced_Duration" or flag=="reduced_AreaOfEffectRadiusMetres" then
                    return flag
                end
            end
        end
    end
    local budget, started = q.maxTrials or 1500, GetTime()
    local maxChanges=math.min(q.maxChanges or 5,#slots)
    local result={
        skill=ctx.skill, group=b.mainSocketGroup, sockets=slots, current=original, baseline=ctx.baseline,
        activeGrant=activeSkillGrant(b.skillsTab.socketGroupList[b.mainSocketGroup]),
        baseCosts=ctx.baseCosts, metrics=q.metrics, maxChanges=maxChanges, maxTrials=budget,
        mode=q.candidates and "specified" or "screened", candidates=#candidates,
        screened=0, screenedOut={}, shortlist={}, checked=0, evaluated=0, total=0,
        exclusions={}, rows={}, warnings={}, truncated=false, protectUtility=not q.allowTradeoffs,
        minimum=q.minimum, maximum=q.maximum
    }
    local function increment(map,key) map[key]=(map[key] or 0)+1 end
    local function run(replacements)
        if result.evaluated>=budget or GetTime()-started>=65000 then
            result.truncated=true
            result.stopReason=result.evaluated>=budget and "max_trials" or "time"
            return
        end
        result.evaluated=result.evaluated+1
        local row,reason=ctx.evaluate(replacements)
        if row then reason=passes(row) end
        if not row or reason then return nil,reason or "failed" end
        return row
    end
    local function choose(n,k)
        if k>n then return 0 end
        local c=1
        for i=1,k do c=c*(n-i+1)/i end
        return c
    end
    local function trials(n)
        local c=0
        for k=1,maxChanges do c=c+choose(n,k)*choose(#slots,k) end
        return c
    end
    local pool,cache={},{}
    if q.candidates then pool=candidates
    else
        -- Screen each candidate at one position. Prefer displacing a gem of
        -- the same family. All shortlisted gems can then replace any position.
        local families={}
        for _,index in ipairs(slots) do
            for _,f in ipairs(ctx.current[index].grantedEffect.gemFamily or {}) do families[f]=index end
        end
        local ranked={}
        for _,data in ipairs(candidates) do
            local index=slots[1]
            for _,f in ipairs(data.grantedEffect.gemFamily or {}) do
                if families[f] then index=families[f]; break end
            end
            local row,reason=run({[index]=data})
            if result.truncated then break end
            result.screened=result.screened+1
            if row then
                cache[data.id]={index=index,row=row}
                ranked[#ranked+1]=data
            else increment(result.screenedOut,reason) end
        end
        table.sort(ranked,function(a,z)
            local x,y=cache[a.id].row.stats[primary],cache[z.id].row.stats[primary]
            if x==y then return a.id<z.id end
            return x>y
        end)
        -- Diversify the shortlist before admitting more ranks from a family.
        local size=0
        while size<#ranked and trials(size+1)-(size+1)<=budget-result.evaluated do size=size+1 end
        local used,extra={},{}
        for _,data in ipairs(ranked) do
            local tags=data.grantedEffect.gemFamily or {}
            local duplicate=false
            for _,tag in ipairs(tags) do if used[tag] then duplicate=true end end
            if duplicate then extra[#extra+1]=data
            elseif #pool<size then
                pool[#pool+1]=data
                for _,tag in ipairs(tags) do used[tag]=true end
            end
        end
        for i=1,math.min(#extra,size-#pool) do pool[#pool+1]=extra[i] end
        result.warnings[#result.warnings+1]="One trial position per candidate. Screening can miss synergies. Supply candidates for a bounded exact search."
        if #ranked>0 and size==0 then result.truncated=true;result.stopReason="max_trials" end
    end
    for _,d in ipairs(pool) do result.shortlist[#result.shortlist+1]=d.name end
    result.planned=trials(#pool)
    local function better(a,z)
        if a.stats[primary]~=z.stats[primary] then return a.stats[primary]>z.stats[primary] end
        if #a.changes~=#z.changes then return #a.changes<#z.changes end
        return table.concat(a.supports,"|")<table.concat(z.supports,"|")
    end
    local function score(indices,chosen)
        local replacements,changes={},{}
        for i,index in ipairs(indices) do
            local data=chosen[i]
            replacements[index]=data
            changes[i]={op="skill",group=b.mainSocketGroup,gem=index,name=data.name,
                level=data.naturalMaxLevel or 1,quality=0}
        end
        local cached=#indices==1 and cache[chosen[1].id]
        local row,reason
        if cached and cached.index==indices[1] then row=cached.row
        else row,reason=run(replacements) end
        if result.truncated then return end
        result.checked=result.checked+1
        if not row then increment(result.exclusions,reason);return end
        row.supports,row.changes={},changes
        for i,index in ipairs(ctx.slots) do row.supports[i]=(replacements[index] or ctx.current[index]).name end
        result.total=result.total+1
        local best=result.rows
        if #best<(q.limit or 5) or better(row,best[#best]) then
            best[#best+1]=row
            table.sort(best,better)
            if #best>(q.limit or 5) then table.remove(best) end
        end
    end
    -- Choose a subset of sockets to remove and an equally sized subset of
    -- new gems. Reusing the same canonical order keeps the replay reproducible.
    local function combinations(list,k,visit)
        local selected={}
        local function step(start,depth)
            if result.truncated then return end
            if depth>k then visit(selected);return end
            for i=start,#list-k+depth do
                selected[depth]=list[i]
                step(i+1,depth+1)
                if result.truncated then return end
            end
        end
        step(1,1)
    end
    for k=1,math.min(maxChanges,#pool) do
        combinations(slots,k,function(indices)
            combinations(pool,k,function(chosen) score(indices,chosen) end)
        end)
    end
    result.exhaustive=q.candidates~=nil and not result.truncated and result.checked==result.planned
        and not result.exclusions.failed and not result.exclusions.metric
    result.improved=#result.rows>0 and result.rows[1].delta[primary]>0
    if result.truncated then result.warnings[#result.warnings+1]="Search stopped early. Narrow the candidate list or sockets." end
    if result.exclusions.failed or result.screenedOut.failed then
        result.warnings[#result.warnings+1]="Some trials failed in PoB and were skipped."
    end
    result.warnings[#result.warnings+1]="One ordering per combination. Keep enabling supports locked. Verify resource sustain, activation conditions, other skills and uptime separately."
    return result
end
