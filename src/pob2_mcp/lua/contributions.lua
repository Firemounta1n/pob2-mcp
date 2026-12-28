-- Capture each group's identity on the original detached XML, before any
-- equipment, tree or weapon changes. Native grant reconciliation can shift
-- indices or create a different group with exactly the same display name.
local function anchorFullDPS(b,q)
    if not q then return end
    if q.full_dps_groups and q.groups then return nil,"conflicting_full_dps_groups" end
    local ids=q.full_dps_groups or q.groups
    if not ids then return end
    if #ids<1 or #ids>32 then return nil,"invalid_full_dps_group" end
    local refs={}
    for i,id in ipairs(ids) do
        local group=b.skillsTab.socketGroupList[id]
        local gem=group and group.gemList[1]
        if not gem or not gem.enabled or not group.enabled or refs[group] then
            return nil,"invalid_full_dps_group"
        end
        refs[group]={index=i,source=group.source,slot=group.slot}
    end
    return {refs=refs,ids=ids}
end

local function selectFullDPS(b,full)
    local found=0
    for _,group in ipairs(b.skillsTab.socketGroupList) do
        local ref=full.refs[group]
        group.includeInFullDPS=ref~=nil
        if ref then
            if group.source~=ref.source or group.slot~=ref.slot then return "lost_full_dps_group" end
            found=found+1
        end
    end
    if found~=#full.ids then return "lost_full_dps_group" end
end

-- Full DPS uses the composed active list, which can include effects on a
-- different weapon set. Check the actual effect, not its name or damage:
-- a valid utility skill can contribute zero damage.
local function checkFullDPS(b,full,env,touched)
    local active={}
    for _,skill in ipairs(env.player.activeSkillList) do
        local group=skill.socketGroup
        if full.refs[group] then
            local flags=(skill.activeEffect.statSet or {}).skillFlags or skill.skillFlags or {}
            local count,enabled=b.calcsTab.calcs.getActiveSkillCount(skill)
            if enabled and count>0 and not flags.disable and not skill.disableReason then
                active[group]=true
            end
        end
    end
    local count=b.itemsTab.GetWeaponSetCount and b.itemsTab:GetWeaponSetCount() or 2
    local found,shifted,positions=0,false,{}
    for id,group in ipairs(b.skillsTab.socketGroupList) do
        local ref=full.refs[group]
        if (not not group.includeInFullDPS)~=(ref~=nil) then return "full_dps_selection_changed" end
        if ref then
            if group.source~=ref.source or group.slot~=ref.slot then return "lost_full_dps_group" end
            -- Fast trade trials reuse item IDs and skip grant reconciliation.
            -- A new item cannot be the original source of a checked group.
            if touched and group.sourceItem and touched[group.sourceItem.id] then
                return "lost_full_dps_group"
            end
            local set=group.usingSkillSet or env.weaponSet
            local gem=group.gemList[1]
            if not group.enabled or not gem or not gem.enabled or gem.errMsg or not active[group]
                or set<1 or set>count or group["set"..set]==false then
                return "inactive_full_dps_group"
            end
            positions[ref.index]=id
            if full.ids[ref.index]~=id then shifted=true end
            found=found+1
        end
    end
    if found~=#full.ids then return "lost_full_dps_group" end
    return nil,shifted and positions or nil
end

-- Only consume the authoritative Full DPS pass. A group can include several
-- effects, independent minions or one shared DoT contribution.
local function evaluateContributions(b,q)
    local list=b.skillsTab.socketGroupList
    local result={groups={}, rows={}, warnings={}, resources={},
        simulated=q.groups~=nil or q.full_dps_groups~=nil}
    for id,group in ipairs(list) do
        if group.includeInFullDPS then
            local gem=group.gemList[1]
            table.insert(result.groups,{group=id,name=gem and gem.nameSpec,enabled=group.enabled,
                weaponSet=group.usingSkillSet})
        end
    end
    local o=b.calcsTab.mainOutput
    if type(o.SkillDPS)~="table" or type(o.FullDPS)~="number" or not (math.abs(o.FullDPS)<math.huge) then
        return {error="full_dps_unavailable"}
    end
    result.fullDPS=o.FullDPS
    result.fullDotDPS=o.FullDotDPS
    result.total=#o.SkillDPS
    local function scalar(v)
        if type(v)=="number" and math.abs(v)<math.huge then return v end
        if type(v)=="string" then return StripEscapes(v) end
    end
    for i,entry in ipairs(o.SkillDPS) do
        if i>128 then result.truncated=true;break end
        local row={}
        for _,key in ipairs({"name","skillPart","trigger","count","dps","source"}) do
            row[key]=scalar(entry[key])
        end
        if type(row.dps)=="number" and type(row.count)=="number" then
            row.contribution=scalar(row.dps*row.count)
        end
        table.insert(result.rows,row)
    end
    for key,values in pairs(o) do
        if type(key)=="string" and key:match("WarningList$") and type(values)=="table" then
            for _,name in ipairs(values) do
                if #result.resources>=64 then result.truncated=true;break end
                table.insert(result.resources,{warning=key,skill=scalar(name)})
            end
        end
    end
    table.sort(result.resources,function(a,c)
        if a.warning==c.warning then return tostring(a.skill)<tostring(c.skill) end
        return a.warning<c.warning
    end)
    if #result.groups==0 then
        table.insert(result.warnings,"No groups selected. Set groups explicitly to model an inclusion list.")
    elseif #result.rows==0 then
        table.insert(result.warnings,"PoB returned no damaging contributions for these groups.")
    end
    table.insert(result.warnings,"PoB counts and simultaneous uptime are assumptions. Do not add Full DoT or burst damage to Full DPS.")
    return result
end
