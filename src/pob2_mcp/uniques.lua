-- Match ItemDBControl's replacement calculation, scoped to one active slot.
-- Database templates are deliberately separate from real trade listings.
local function evaluateUniques(b,q)
    local tab=b.itemsTab
    local slot=tab.slots[q.slot]
    if not slot then return {error="bad_slot"} end
    if slot.inactive or (slot.weaponSet and slot.weaponSet~=b.calcsTab.mainEnv.weaponSet)
            or (slot.nodeId and not b.spec.allocNodes[slot.nodeId]) then
        return {error="inactive_slot"}
    end
    if q.slot:match("^Flask") or q.slot:match("^Charm") then
        return {error="unsupported_consumable_slot"}
    end
    local db=app.main.uniqueDB
    if not db or not db.list then return {error="unique_db_unavailable"} end
    -- Main loads templates incrementally. Advance only the local database loader.
    local started=GetTime()
    while db.loading do
        local load=app.main.onFrameFuncs and app.main.onFrameFuncs.LoadItems
        if not load or GetTime()-started>15000 then return {error="unique_db_unavailable"} end
        load()
    end
    local function finite(n) return type(n)=="number" and math.abs(n)<math.huge end
    local calc,base=b.calcsTab:GetMiscCalculator()
    local baseline,full={},false
    for _,k in ipairs(q.metrics) do
        if not finite(base[k]) then return {error="unknown_metric:"..k} end
        baseline[k]=base[k]
        if k=="FullDPS" or k=="FullDotDPS" then full=true end
    end
    local query=(q.query or ""):lower()
    local candidates={}
    for name,item in pairs(db.list) do
        if item.base and not (item.base.flask or item.base.charm) and item.league~="Race Events"
                and item.source~="No longer obtainable" and name:lower():find(query,1,true)
                and tab:IsItemValidForSlot(item,q.slot) then
            candidates[#candidates+1]=name
        end
    end
    table.sort(candidates)
    local primary=q.metrics[1]
    local rows,processed={},0
    local function score(item)
        local out=calc({repSlotName=q.slot,repItem=item},full)
        local row={name=item.name,base=item.baseName,variant=item.variant,
            variantCount=item.variantList and #item.variantList,delta={},stats={},flags={}}
        for _,k in ipairs(q.metrics) do
            if not finite(out[k]) or not finite(out[k]-base[k]) then return end
            row.stats[k],row.delta[k]=out[k],out[k]-base[k]
        end
        if item.requirements and item.requirements.level and item.requirements.level>b.characterLevel then
            row.flags[#row.flags+1]="level"
        end
        for _,attr in ipairs({"Str","Dex","Int"}) do
            if (out[attr] or 0)<(out["Req"..attr] or 0) then row.flags[#row.flags+1]=attr end
        end
        for _,key in ipairs({"SpiritUnreserved","ManaUnreserved"}) do
            if (out[key] or 0)<0 then row.flags[#row.flags+1]=key end
        end
        for _,ele in ipairs({"Fire","Cold","Lightning","Chaos"}) do
            local k="Missing"..ele.."Resist"
            if (out[k] or 0)>math.max(0,base[k] or 0) then row.flags[#row.flags+1]=k end
        end
        return row
    end
    for _,name in ipairs(candidates) do
        if GetTime()-started>70000 then break end
        processed=processed+1
        local ok,row=pcall(score,db.list[name])
        if ok and row then rows[#rows+1]=row end
    end
    local function weight(row)
        local d=row.delta[primary]
        if q.sort=="absolute" then return math.abs(d) end
        if q.sort=="loss" then return -d end
        return d
    end
    table.sort(rows,function(x,y)
        local a,z=weight(x),weight(y)
        if a==z then return x.name<y.name end
        return a>z
    end)
    local page={}
    for i=q.offset+1,math.min(#rows,q.offset+q.limit) do page[#page+1]=rows[i] end
    local item=tab.items[slot.selItemId]
    local warnings={
        "Database defaults, one variant per name. Verify rolls, sockets, availability and price separately.",
        "Single-slot estimate. Recheck skill compatibility, unique limits and requirements with the actual item."
    }
    if processed<#candidates then warnings[#warnings+1]="Partial preview. Narrow the name filter." end
    if processed>#rows then warnings[#warnings+1]="Some candidates failed or lost a selected stat." end
    return {slot=q.slot,current=item and item.name,baseline=baseline,metrics=q.metrics,matched=#candidates,
        evaluated=processed,total=#rows,skipped=processed-#rows,truncated=processed<#candidates,
        offset=q.offset,limit=q.limit,rows=page,warnings=warnings}
end
