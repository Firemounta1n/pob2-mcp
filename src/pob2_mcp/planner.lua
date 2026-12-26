-- Structural comparison of an in-game planner export. Only the detached PoB
-- worker loads this code. The current build supplies the actual base gear.
local function evaluatePlanner(b, q)
    local ok, api = pcall(require, "Modules.BuildExportPoE2")
    if not ok or not api.ImportTree or not api.ImportSkills then
        return {error="planner_import_unavailable"}
    end
    local plan = q.plan
    local function pools() return {["0"]=0,["1"]=0,["2"]=0,["3"]=0} end
    local tree = {included=#(plan.passives or {})>0, unknown={}, unknownCount=0, disconnected=0,
        disconnectedIds={}, duplicates=0, baseBySet=pools(), requestedBySet=pools(),
        importedBySet=pools(), changed=0, unresolvedAttributes=0,
        manualSetMatches=0, manualAttributes=0, manualAttributeMatches=0}
    local skills = {included=#(plan.skills or {})>0, unknown={}, unknownCount=0, baseGroups=0,
        importedGroups=0, skippedBase=0, changed=0}
    local result = {
        section=q.section, limit=q.limit, offset=q.offset, rows={}, tree=tree, skills=skills,
        base={level=b.characterLevel, class=b.spec.curClassName, ascendancy=b.spec.curAscendClassName,
            treeVersion=b.spec.treeVersion},
        plan={ascendancyId=plan.ascendancy, treeVersion=latestTreeVersion},
        warnings={"Structural comparison only. Planner files do not establish equipped rolls, gem levels, quality, campaign rewards or combat conditions."},
    }
    local function warn(s) table.insert(result.warnings, s) end
    local function sample(list)
        local out={}
        for i=1,math.min(#list,20) do out[i]=list[i] end
        return out
    end
    -- Match BuildExportPoE2.finalEntries before reconciling source IDs
    -- against the actual nodes retained by the native importer.
    local function final(list)
        local highest, out = 0, {}
        for _,entry in ipairs(list or {}) do
            local interval=entry.level_interval
            if interval then highest=math.max(highest, interval[2]) end
        end
        for _,entry in ipairs(list or {}) do
            if not entry.level_interval or entry.level_interval[2] == highest then
                table.insert(out,entry)
            end
        end
        return out
    end
    local function increment(counts,set)
        local key=tostring(set or 0)
        counts[key]=(counts[key] or 0)+1
    end
    local function allocated(spec)
        local nodes={}
        for id,n in pairs(spec.allocNodes) do
            if n.type~="ClassStart" and n.type~="AscendClassStart" and not n.isQuestReward
                and not n.isGrantedPassive then nodes[id]=n end
        end
        return nodes
    end
    local rows={}
    if tree.included then
        local spec=new("PassiveSpec"):PassiveSpec(b,latestTreeVersion)
        spec:SelectClass(b.spec.curClassId)
        local imported, unknown, disconnected, found=pcall(api.ImportTree,spec,plan)
        if not imported then return {error="planner_tree_import_failed"} end
        tree.unknown,tree.unknownCount=sample(unknown),#unknown
        tree.disconnected, result.plan.class=disconnected,spec.curClassName
        if found then result.plan.ascendancy=spec.curAscendClassName
        else warn("Ascendancy absent or unresolved. PoB inferred the class from the tree.") end
        if b.spec.treeVersion~=spec.treeVersion then warn("Tree versions differ. Check node identifiers.") end
        if #unknown>0 then warn("Unresolved passives were skipped. At most 20 unknown IDs are shown.") end
        if disconnected>0 then warn("Disconnected nodes are retained as requested in the diff, but PoB could not allocate them.") end
        local requested, current, retained = {}, allocated(b.spec), allocated(spec)
        local entries=final(plan.passives)
        tree.filtered=#plan.passives-#entries
        tree.requestedUnique=0
        local ids={}
        for _,entry in ipairs(entries) do
            local id=spec.tree.nodeIdByStringId[entry.id]
            if id then
                local n=spec.nodes[id]
                if n.type~="ClassStart" and n.type~="AscendClassStart" and not n.isQuestReward then
                    local set=entry.weapon_set or 0
                    local row=requested[id]
                    if not row then
                        row={sets={}}
                        requested[id]=row
                        tree.requestedUnique=tree.requestedUnique+1
                    else tree.duplicates=tree.duplicates+1 end
                    row.sets[#row.sets+1]=set
                    row.set=set
                    row.manualSet=entry.manualSet
                    row.manualAttribute=n.isAttribute and entry.manualAttribute or nil
                    increment(tree.requestedBySet,set)
                    -- Unspecified attribute choices default in PoB and cannot
                    -- establish the author's intent. Never echo arbitrary notes.
                    if n.isAttribute then
                        local hint=(entry.additional_text or ""):lower()
                        if hint:find("strength") or hint:find("dexterity") or hint:find("intelligence")
                            or hint:find("<rgb%(200, 103, 110%)>") or hint:find("<rgb%(134, 189, 163%)>")
                            or hint:find("<rgb%(162, 207, 251%)>") then
                            row.attribute=retained[id] and n.dn
                        elseif not row.manualAttribute then
                            tree.unresolvedAttributes=tree.unresolvedAttributes+1
                        end
                    end
                    ids[id]=true
                end
            end
        end
        if tree.duplicates>0 then warn("Repeated passive IDs are flagged. The native importer uses the last weapon_set.") end
        if tree.unresolvedAttributes>0 then warn("Some attribute choices cannot be recovered from planner hints.") end
        for _,node in pairs(retained) do increment(tree.importedBySet,node.allocMode) end
        for id,node in pairs(current) do
            increment(tree.baseBySet,node.allocMode)
            if tree.requestedUnique>0 then ids[id]=true end
        end
        for id in pairs(ids) do
            local a,z,loaded=current[id],requested[id],retained[id]
            local prior=a and (a.allocMode or 0)
            local actual=loaded and (loaded.allocMode or 0)
            if z and z.manualSet and prior==z.manualSet then
                tree.manualSetMatches=tree.manualSetMatches+1
            end
            if z and z.manualAttribute then
                tree.manualAttributes=tree.manualAttributes+1
                if a and z.manualAttribute==a.dn then
                    tree.manualAttributeMatches=tree.manualAttributeMatches+1
                end
            end
            local change
            if not z then change="base_only"
            elseif not loaded then
                change="disconnected"
                table.insert(tree.disconnectedIds,id)
            elseif #z.sets>1 then change="duplicate"
            elseif actual~=z.set then change="import_set_changed"
            elseif not a then change="planner_only"
            elseif prior~=z.set then change="set_changed"
            elseif z.attribute and z.attribute~=a.dn then change="attribute_changed"
            elseif z.manualAttribute and z.manualAttribute~=a.dn then change="attribute_hint_differs"
            elseif z.manualSet and z.manualSet~=prior then change="set_hint_differs" end
            if change then
                tree.changed=tree.changed+1
                if q.section=="nodes" then
                    local n=z and spec.nodes[id] or a
                    local src=spec.tree.nodes[id] or b.spec.tree.nodes[id]
                    table.insert(rows,{id=id, gameId=src.stringId, name=n.isAttribute and "Attribute" or n.dn,
                        change=change, baseSet=prior, targetSet=z and z.set,
                        manualSet=z and z.manualSet, manualAttribute=z and z.manualAttribute,
                        requestedSets=z and #z.sets>1 and sample(z.sets) or nil, importedSet=actual,
                        baseAttribute=a and a.isAttribute and a.dn or nil,
                        targetAttribute=z and z.attribute})
                end
            end
        end
        table.sort(tree.disconnectedIds)
        tree.disconnectedIds=sample(tree.disconnectedIds)
        if tree.manualAttributes>0 then
            warn("Manual attribute hints are compared separately and never change PoB allocations.")
        end
    end

    if skills.included then
        -- Process socket groups in an independent list, never add them to the
        -- base skill set. Preserve active gems in trigger sockets as well.
        local groupSet={socketGroupList={}}
        local imported, unknown=pcall(api.ImportSkills,b.skillsTab,groupSet,plan)
        if not imported then return {error="planner_skill_import_failed"} end
        skills.unknown,skills.unknownCount=sample(unknown),#unknown
        if #unknown>0 then warn("Unresolved gems were skipped. At most 20 unknown IDs are shown.") end
        local targets={}
        local entries=final(plan.skills)
        skills.filtered=#plan.skills-#entries
        for _,entry in ipairs(entries) do
            if data.gemsByGameId[entry.id] then targets[#targets+1]=entry end
        end
        if #targets~=#groupSet.socketGroupList then return {error="planner_skill_alignment_failed"} end
        local function collect(groups,base)
            local all, occurrences={},{}
            for i,g in ipairs(groups) do
                local active=g.gemList[1]
                local key=active and active.gemData and active.gemData.gameId
                if not key or g.enabled==false or active.enabled==false or g.source=="Default Attack" then
                    if base then skills.skippedBase=skills.skippedBase+1 end
                else
                    local ids,names,sets={},{},{}
                    for j=2,#g.gemList do
                        local gem=g.gemList[j]
                        if gem.enabled~=false then
                            table.insert(ids,gem.gemData and gem.gemData.gameId or gem.nameSpec or "?")
                            table.insert(names, gem.gemData and gem.gemData.name or "?")
                        end
                    end
                    table.sort(ids)
                    if base then
                        skills.baseGroups=skills.baseGroups+1
                        for set=1,(b.itemsTab.GetWeaponSetCount and b.itemsTab:GetWeaponSetCount() or 2) do
                            if g["set"..set]~=false then table.insert(sets,set) end
                        end
                    else skills.importedGroups=skills.importedGroups+1 end
                    occurrences[key]=(occurrences[key] or 0)+1
                    all[key.."#"..occurrences[key]]={id=key, index=i, name=active.gemData.name,
                        supports=names, fingerprint=table.concat(ids,"|"), sets=sets,
                        targetSet=not base and targets[i].weapon_set or nil}
                end
            end
            return all
        end
        local current=collect(b.skillsTab.socketGroupList,true)
        local requested=collect(groupSet.socketGroupList,false)
        local union={}
        for k in pairs(requested) do union[k]=true end
        if skills.importedGroups>0 then for k in pairs(current) do union[k]=true end end
        for k in pairs(union) do
            local a,z=current[k],requested[k]
            local change
            if not z then change="base_only"
            elseif not a then change="planner_only"
            elseif a.fingerprint~=z.fingerprint then change="supports_changed"
            elseif z.targetSet and z.targetSet>0 and (#a.sets~=1 or a.sets[1]~=z.targetSet) then change="set_changed" end
            if change then
                skills.changed=skills.changed+1
                if q.section=="skills" then
                    table.insert(rows,{id=(a or z).id,name=(a or z).name,change=change,
                        baseGroup=a and a.index,baseSets=a and a.sets,baseSupports=a and a.supports,
                        targetGroup=z and z.index,targetSet=z and z.targetSet,targetSupports=z and z.supports})
                end
            end
        end
        warn("Enabled groups only. Equal active gems pair in list order. Nested gems include triggered skills. Missing set hints are unspecified.")
    end
    table.sort(rows,function(x,y)
        if x.id~=y.id then return x.id<y.id end
        if q.section=="nodes" then return false end
        return (x.baseGroup or 10000+x.targetGroup)<(y.baseGroup or 10000+y.targetGroup)
    end)
    result.total=#rows
    for i=q.offset+1,math.min(#rows,q.offset+q.limit) do table.insert(result.rows,rows[i]) end
    return result
end
