-- Runs only inside the disposable worker, with the selected set/config already prepared.
-- Inspect only unopened, unoccupied main-tree sockets. Always request a
-- common path: the shortest UI path can start on a weapon-specific branch.
local function unopenedSockets(b,opts)
    local spec,tab=b.spec,b.itemsTab
    local granted=b.calcsTab.mainEnv.grantedPassives
    local rows={}
    for id,slot in pairs(tab.sockets) do
        local n=spec.nodes[id]
        if n and n.path and not n.alloc and not n.ascendancyName and not n.charmSocket
                and not (n.isOnlyWeaponSet or n.isQuestReward or n.isFreeAllocate or n.isGrantedPassive
                    or n.isMultipleChoiceVariant or n.variantRequirement or granted[id] or spec.hashOverrides[id])
                and (slot.selItemId or 0)==0 and (spec.jewels[id] or 0)==0 then
            local path=spec:GetAllocationPath(n,0)
            local root=path and path.root
            if root and (root.allocMode or 0)==0 and (root.connectedToStart or root.type=="ClassStart")
                    and #path>0 and path[1]==n then
                local row={node=id,fromNode=root.id,fromName=root.dn,path={},names={},attributes={}}
                for i=#path,1,-1 do
                    local node=path[i]
                    local attr=node.isAttribute and not (node.alloc or node.ascendancyName
                        or node.isQuestReward or node.isGrantedPassive or node.isOnlyWeaponSet
                        or node.isFreeAllocate or node.isMultipleChoiceVariant or node.variantRequirement
                        or granted[node.id] or spec.hashOverrides[node.id])
                    if attr then
                        row.attributes[#row.attributes+1]=node.id
                        if not opts.attribute or spec:GetAttributeIndexForNodeId(node.id,opts.attribute)==0 then
                            row.blocked="attribute_required"
                        end
                    elseif node~=n and not weaponEditable(spec,granted,node.id) then
                        row.blocked="special_connector"
                    end
                    row.path[#row.path+1]=node.id
                    row.names[#row.names+1]=node.dn
                end
                rows[#rows+1]=row
            end
        end
    end
    table.sort(rows,function(a,c)
        if #a.path~=#c.path then return #a.path<#c.path end
        return a.node<c.node
    end)
    return rows
end

local function evaluateJewels(b,q,result,changes)
    local tab,spec=b.itemsTab,b.spec
    if b.calcsTab.mainEnv.configInput.ignoreJewelLimits then
        return {error="jewel_limits_disabled"}
    end
    local slots,original,ids={}, {}, {}
    local function socket(id)
        return tab.slots["Jewel "..id]
    end
    result.nodes={}
    for id,n in pairs(spec.allocNodes) do
        result.nodes[tostring(id)]=n.allocMode or 0
        local slot=socket(id)
        if slot and slot.nodeId==id and not n.charmSocket then
            slots[#slots+1]=id
            original[id]=slot.selItemId or 0
            ids[tostring(id)]=original[id]
        end
    end
    table.sort(slots)
    result.sockets=ids
    if q.paths or q.routeScreen or q.routeVerify then
        if not spec.GetAllocationPath or not tab.GetWeaponSetCount then
            return {error="unsupported_socket_paths"}
        end
        result.points=weaponPoints(b)
    end
    result.grants=tradeGrants(b)
    table.sort(result.grants)
    local warnings=b.calcsTab.mainEnv.itemWarnings or {}
    if warnings.jewelLimitWarning and next(warnings.jewelLimitWarning) then
        return {error="jewel_limit"}
    end
    if q.verify then
        -- A move clears the old sockets first so no inventory id is cloned.
        -- Validate only the final placements and check all empty ids separately in Python.
        local final={}
        for _,c in ipairs(changes or {}) do
            if c.op=="equip" and c.id~=0 then final[#final+1]=c end
        end
        result.issues=checkPlan(b,final)
        verifyTradeItems(b,final,result.issues)
        return result
    end
    if q.routeScreen then
        if not changes or #changes==0 then return result end
        local id=changes[#changes].node
        if original[id]~=0 then return {error="new_socket_not_empty"} end
        -- The final tree operation targets the new socket. Evaluate all
        -- compatible jewels on that exact tree before reloading finalists.
        q.nodes={id}
    end
    if q.paths then
        result.routes=unopenedSockets(b,q.paths)
    end
    local function unsupported(item,examples)
        if item.clusterJewel then return "cluster_jewel" end
        if not item.type or item.type~="Jewel" or not item.base or item.base.subType=="Charm" then
            return "not_a_passive_jewel"
        end
        local req=item.requirements or {}
        if math.max(req.level or 0,req.runeLevel or 0)>b.characterLevel then return "level" end
        for _,key in ipairs({"implicitModLines","explicitModLines","enchantModLines","runeModLines"}) do
            for _,line in ipairs(item[key] or {}) do
                if not line.modList or line.extra or line.disabled then
                    local text=reportValue(line.line or "") or ""
                    if text=="" or text:lower():find("unique id:",1,true) then text="unparsed" end
                    examples[#examples+1]=text
                    if #examples>=3 then return "unparsed_mods" end
                end
            end
        end
        if #examples>0 then return "unparsed_mods" end
    end
    local selectors=q.catalog and tradeSelectors()
    local function describe(item,raw)
        local entry={name=item.name,base=item.baseName,rarity=item.rarity,valid={},unparsed={}}
        entry.error=unsupported(item,entry.unparsed)
        if entry.error and entry.error~="unparsed_mods" then return entry end
        local unique=item.rarity=="UNIQUE" or item.rarity=="RELIC"
        if item.limit or unique then
            entry.limitKey=item.base.subType=="Timeless" and "Historic" or item.title or item.name
            entry.limit=item.limit or 1
            entry.assumedLimit=not item.limit or nil
        end
        if entry.error then return entry end
        for _,id in ipairs(slots) do
            if tab:IsItemValidForSlot(item,socket(id).slotName) then
                entry.valid[#entry.valid+1]=id
            end
        end
        for _,route in ipairs(result.routes or {}) do
            if not route.blocked and tab:IsItemValidForSlot(item,socket(route.node).slotName) then
                entry.valid[#entry.valid+1]=route.node
            end
        end
        if raw and selectors then entry.selector=selectors(item,raw) end
        return entry
    end

    local lookup={}
    local highest=0
    for id in pairs(tab.items) do highest=math.max(highest,id) end
    local occupied={}
    for _,slot in pairs(tab.slots) do
        if slot.selItemId and slot.selItemId>0 then occupied[slot.selItemId]=true end
    end
    result.current={}
    for _,id in ipairs(slots) do
        local key=original[id]
        if key>0 then
            local item=tab.items[key]
            if not item or lookup[key] then return {error="invalid_original_jewel"} end
            lookup[key]=item
            if q.catalog then result.current[tostring(key)]=describe(item) end
        end
    end
    local function read(entry,i)
        local item
        if entry.id then
            if occupied[entry.id] then return {error="already_equipped"} end
            item=tab.items[entry.id]
        elseif entry.text then
            item=new("Item"):Item(entry.text)
            if not item.base then return {error="invalid_item"} end
            item.id=highest+i
            item:BuildModList()
        end
        if not item then return {error="invalid_inventory_id"} end
        lookup[-i]=item
        if q.catalog then return describe(item,entry.text) end
    end
    result.candidates={}
    for i,entry in ipairs(q.candidates or {}) do
        local ok,parsed=pcall(read,entry,i)
        if not ok then
            parsed={error="invalid_item"}
            lookup[-i]=nil
        end
        if q.catalog then result.candidates[i]=parsed end
    end
    if q.paths then
        for _,mode in ipairs({"unallocated","allocated"}) do
            local distance=mode=="unallocated" and q.paths.distance or q.paths.refunds
            if distance>0 then
                local scan=evaluatePower(b,{scope="common",mode=mode,distance=distance,
                    sort="gain",metrics=q.paths.metrics,limit=1200,offset=0,routesOnly=true})
                if scan.error then return scan end
                result[mode]={rows=scan.rows,truncated=scan.truncated,skipped=scan.skipped}
            end
        end
    end
    if q.catalog then return result end
    local calcs=b.calcsTab.calcs
    local selected=result.selection
    local granted=b.calcsTab.mainEnv.player.mainSkill.activeEffect.grantedEffect.id
    local function calculate()
        wipeGlobalCache()
        local env
        if q.full then
            env=calcs.buildOutput(b,"CALCULATOR")
        else
            env=calcs.initEnv(b,"CALCULATOR")
            env.triggerSourceCache={}
            calcs.perform(env)
        end
        local s=env.player.mainSkill
        local effect=s.activeEffect
        local flags=(effect.statSet or {}).skillFlags or s.skillFlags or {}
        assert(not flags.disable and env.weaponSet==selected.weaponSet and b.mainSocketGroup==selected.group
            and s.socketGroup==b.skillsTab.socketGroupList[selected.group] and effect.grantedEffect.id==granted
            and s.skillPart==selected.part and (effect.statSet and effect.statSet.index)==selected.statSet)
        if env.itemWarnings.jewelLimitWarning and next(env.itemWarnings.jewelLimitWarning) then
            return {error="jewel_limit"}
        end
        local stats={}
        for _,key in ipairs(q.metrics) do
            local v=env.player.output[key]
            if type(v)=="boolean" or (type(v)=="number" and math.abs(v)<math.huge) then stats[key]=v end
        end
        fillZeroRequirements(stats,env.player.output)
        return {stats=stats}
    end
    local function trial(plan)
        local used={}
        for i,id in ipairs(q.nodes) do
            local key=plan[i]
            assert(original[id] and key)
            local target=0
            if key~=0 then
                local item=assert(lookup[key])
                target=item.id
                assert(not used[target] and tab:IsItemValidForSlot(item,socket(id).slotName))
                used[target]=true
                if target>highest then tab.items[target]=item end
            end
            socket(id).selItemId=target
            spec.jewels[id]=target
        end
        return calculate()
    end
    result.trials={}
    for i,plan in ipairs(q.plans) do
        local ok,out=pcall(trial,plan)
        for id,value in pairs(original) do
            socket(id).selItemId=value
            spec.jewels[id]=value
        end
        for j=1,#q.candidates do tab.items[highest+j]=nil end
        result.trials[i]=ok and out or {error="screen_failed"}
    end
    local restored=calculate()
    if not restored.stats then return {error="jewel_baseline_missing"} end
    for _,key in ipairs(q.metrics) do
        local old,new=result.stats[key],restored.stats[key]
        if old~=new and (type(old)~="number" or type(new)~="number" or math.abs(old-new)>.01) then
            return {error="jewel_baseline_changed_"..key}
        end
    end
    return result
end
