-- Detached reports only. Each probe gets a fresh copy of the original XML.
-- Use the same context and native evaluated rows as CalcBreakdownControl.
local evaluateModSources
do
    local function scalar(x)
        if type(x)=="number" and math.abs(x)<math.huge or type(x)=="boolean" then return x end
        if type(x)=="string" then
            x=StripEscapes(x)
            if #x>256 then return x:sub(1,256):gsub("[\192-\255][\128-\191]*$", "").."..." end
            return x
        end
    end

    local function stats(out,keys)
        local values,missing={},{}
        for _,k in ipairs(keys) do
            if type(out[k])=="number" and scalar(out[k]) then values[k]=out[k]
            else missing[#missing+1]=k end
        end
        return values,missing
    end

    local function limits(out)
        -- Actual cap from final + missing accounts for modifiers to the cap.
        local data={}
        for _,elem in ipairs({"Fire","Cold","Lightning","Chaos"}) do
            local key=elem.."Resist"
            local current,missing=out[key],out["Missing"..key]
            if current and missing then
                data[key]={value=current,total=out[key.."Total"],cap=current+missing,
                    over=out[key.."OverCap"],missing=missing}
            end
        end
        for _,k in ipairs({"FrenzyCharges","PowerCharges","EnduranceCharges","BlockChance","Rage"}) do
            local cap=k=="Rage" and out.MaximumRage or out[k.."Max"]
            if cap and out[k] then
                data[k]={value=out[k],cap=cap,minimum=out[k.."Min"],
                    removable=out["Removable"..k],over=out[k.."OverCap"]}
            end
        end
        return data
    end

    local function identify(b,m)
        local raw=m.source or ""
        local kind,ref=raw:match("^([^:]+):?(.*)")
        local source={kind=scalar(kind) or "Unspecified",slot=scalar(m.sourceSlot),
            slotNumber=scalar(m.sourceSlotNum)}
        if kind=="Tree" then
            local id=tonumber(ref:match("^%d+"))
            local node=b.spec.nodes[id] or (b.spec.switchableNodes or {})[id] or b.spec.tree.nodes[id]
            source.id=id
            source.name=node and scalar(node.dn)
            source.set=node and node.allocMode
        elseif kind=="Item" then
            local id=tonumber(ref:match("^%d+"))
            local item=b.itemsTab.items[id]
            source.id=id
            source.name=item and scalar(item.name)
        elseif kind=="Skill" then
            local effect=b.data.skills[ref]
            source.effect=scalar(ref)
            source.name=effect and scalar(effect.name)
        elseif ref and ref~="" then
            source.name=scalar(ref)
        end
        return source
    end

    local function rawRows(db,stat)
        local rows={}
        local function collect(m)
            if m.name and m.type~="LIST" and (not stat or m.name==stat) then
                rows[#rows+1]=m
            end
        end
        while db do
            if db.mods then
                if stat then
                    for _,m in ipairs(db.mods[stat] or {}) do collect(m) end
                else
                    for _,list in pairs(db.mods) do
                        for _,m in ipairs(list) do collect(m) end
                    end
                end
            else
                for _,m in ipairs(db) do collect(m) end
            end
            db=db.parent
        end
        return rows
    end

    local function findKeys(db,query)
        local counts,keys={},{}
        for _,m in ipairs(rawRows(db)) do
            if m.name:lower():find(query,1,true) and #m.name<=96 and m.name:match("^%a[%w_:]*$") then
                if not counts[m.name] then keys[#keys+1]=m.name end
                counts[m.name]=(counts[m.name] or 0)+1
            end
        end
        table.sort(keys)
        local rows={}
        for i,k in ipairs(keys) do rows[i]={stat=k,candidates=counts[k]} end
        return rows
    end

    local function describe(b,m,entry,cfg,db)
        local src=identify(b,m)
        local row={source=src,kind=m.type,raw=scalar(m.value),matched=not not entry,
            flags=scalar(modLib.formatFlags(m.flags or 0,ModFlag)),
            keywords=scalar(modLib.formatFlags(m.keywordFlags or 0,KeywordFlag))}
        if m[1] then
            local ok,tags=pcall(modLib.formatTags,m)
            row.tags=ok and scalar(tags) or "unavailable"
            -- Show native condition inputs independently of final applicability.
            -- Multi-actor and nested expressions still use Tabulate's own verdict.
            for _,tag in ipairs(m) do
                if tag.type=="Condition" and type(tag.var)=="string" then
                    local known,value=pcall(db.GetCondition,db,tag.var,cfg)
                    if known then
                        row.conditions=row.conditions or {}
                        row.conditions[#row.conditions+1]={name=scalar(tag.var),negated=not not tag.neg,
                            value=not not (value or (cfg.skillCond and cfg.skillCond[tag.var]))}
                    end
                end
            end
        end
        if entry then
            row.value=scalar(entry.value)
        elseif AND64(cfg.flags or 0,m.flags or 0)~=(m.flags or 0) then
            row.excluded="flags"
        elseif not MatchKeywordFlags(cfg.keywordFlags or 0,m.keywordFlags or 0) then
            row.excluded="keywords"
        else
            row.excluded="condition_limit_or_zero"
        end
        return row
    end

    local function trace(b,db,cfg,stat,query)
        local rows,types,totals,byMod={},{},{},{}
        local active,available=0,0
        for _,entry in ipairs(db:Tabulate(nil,cfg,stat)) do
            local m=entry.mod
            if m.type~="LIST" then
                -- A mod object may occur more than once. Preserve all instances.
                local list=byMod[m] or {}
                list[#list+1]=entry
                byMod[m]=list
                types[m.type]=true
                active=active+1
            end
        end
        for kind in pairs(types) do totals[kind]=scalar(db:Combine(kind,cfg,stat)) end
        for index,m in ipairs(rawRows(db,stat)) do
            available=available+1
            local entry=byMod[m] and table.remove(byMod[m])
            local row=describe(b,m,entry,cfg,db)
            local s=row.source
            local key=table.concat({s.kind,s.name or "",s.id or "",s.slot or "",s.effect or ""}," ")
            if key:lower():find(query,1,true) then
                row.order=index
                rows[#rows+1]=row
            end
        end
        table.sort(rows,function(x,y)
            if x.matched~=y.matched then return x.matched end
            if x.kind~=y.kind then return x.kind<y.kind end
            local a,c=math.abs(tonumber(x.value) or 0),math.abs(tonumber(y.value) or 0)
            if a~=c then return a>c end
            return x.order<y.order
        end)
        return rows,totals,active,available
    end

    local function passiveImpact(b,rows,keys)
        local calc,base=b.calcsTab:GetMiscCalculator()
        local full,seen,changes=false,{},{}
        for _,k in ipairs(keys) do
            if k=="FullDPS" or k=="FullDotDPS" then full=true end
        end
        for _,row in ipairs(rows) do
            local src=row.source
            local id=src.kind=="Tree" and src.id
            if row.matched and id and not seen[id] then
                seen[id]=true
                local node=b.spec.allocNodes[id]
                local result={node=id,name=src.name}
                if node and not node.isGrantedPassive and not node.isQuestReward
                    and not node.ascendancyName and not node.containJewelSocket
                    and not (b.calcsTab.mainEnv.grantedPassives or {})[id]
                    and (node.type=="Normal" or node.type=="Notable") then
                    local ok,after=pcall(calc,{removeNodes={[node]=true}},full)
                    if ok and after then
                        result.delta,result.missing={},{}
                        for _,k in ipairs(keys) do
                            if type(base[k])=="number" and type(after[k])=="number"
                                and scalar(after[k]-base[k]) then result.delta[k]=after[k]-base[k]
                            else result.missing[#result.missing+1]=k end
                        end
                    else result.skipped="calculator_failed" end
                else result.skipped="not_ordinary_allocated_passive" end
                changes[#changes+1]=result
            end
        end
        return {calculatorBaseline=stats(base,keys),removals=changes}
    end

    function evaluateModSources(b,q)
        local env=b.calcsTab.mainEnv
        local skill=env.player.mainSkill
        if q.probe then
            local p,flags=q.probe,0
            for _,name in ipairs(p.flags) do
                if not ModFlag[name] then return {error="unknown_modifier_flag"} end
                flags=OR64(flags,ModFlag[name])
            end
            b.configTab.modList:NewMod(p.stat,p.kind,p.value,"Custom:MCP Probe",flags,0)
            wipeGlobalCache()
            local trial=b.calcsTab.calcs.buildOutput(b,"MAIN")
            local main=trial.player.mainSkill
            if trial.weaponSet~=env.weaponSet or main.socketGroup~=skill.socketGroup
                or main.activeEffect.grantedEffect.id~=skill.activeEffect.grantedEffect.id
                or main.skillPart~=skill.skillPart
                or (main.activeEffect.statSet or {}).index~=(skill.activeEffect.statSet or {}).index then
                return {error="probe_changed_skill"}
            end
            return {stats=stats(trial.player.output,q.metrics),limits=limits(trial.player.output)}
        end
        local db,cfg=env.player.modDB,{}
        if q.scope=="enemy" then db=env.enemy.modDB
        elseif q.scope~="player" then
            db=skill.skillModList
            local base=skill[q.scope.."Cfg"]
            if not base then return {error="modifier_context_unavailable"} end
            cfg=copyTable(base,true)
        end
        cfg.source=nil
        cfg.ignoreSourceInCheckConditions=true
        local out=env.player.output
        local result={stat=q.stat,offset=q.offset,limit=q.limit,rows={},limits=limits(out),
            flags=scalar(modLib.formatFlags(cfg.flags or 0,ModFlag)),
            keywords=scalar(modLib.formatFlags(cfg.keywordFlags or 0,KeywordFlag)),
            warnings={"MAIN context. Rows describe one modifier key, not the full output formula. LIST modifiers excluded."}}
        result.stats,result.missing=stats(out,q.metrics)
        local rows,query=nil,q.query:lower()
        if q.stat then
            rows,result.combined,result.matched,result.candidates=trace(b,db,cfg,q.stat,query)
            result.warnings[#result.warnings+1]="MORE combined is a factor. OVERRIDE entries may supersede other values. Totals ignore pagination and source filters."
        else
            rows=findKeys(db,query)
            result.warnings[#result.warnings+1]="Discovered candidate keys include inactive, conditional and zero-valued modifiers."
        end
        result.total=#rows
        for i=q.offset+1,math.min(q.offset+q.limit,#rows) do
            result.rows[#result.rows+1]=rows[i]
        end
        if q.measureNodes then
            result.passives=passiveImpact(b,result.rows,q.metrics)
            result.warnings[#result.warnings+1]="Removal deltas are whole-passive CALCULATOR estimates on this page. No path or refund validation."
        end
        return result
    end
end
