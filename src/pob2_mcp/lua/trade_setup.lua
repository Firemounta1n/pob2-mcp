-- Detached setup for a listing. Keep the original selectors for buying the
-- unmodified item, and reparse the actual socket contents for calculation.
local function tradeSetup(b, entries)
    local tab=b.itemsTab
    if not tab.GetValidRunesForItem or not tab.IsSocketBoundRune then
        return {error="unsupported_runes"}
    end
    local selectors=tradeSelectors()
    local function prepare(entry)
        local item=new("Item"):Item(entry.raw)
        if not item.base or not item.name or not item.UpdateRunes or not tab.slots[entry.slot]
                or not tab:IsItemValidForSlot(item,entry.slot) then return {error="bad_item"} end
        item:BuildModList()
        local original=selectors(item,entry.raw)
        if #uncertainAugments(tab,item)>0 then return {error="unverified_limited_augment"} end
        local choices=tab:GetValidRunesForItem(item)
        local valid, expected, changed={},{},{}
        for _,rune in ipairs(choices) do valid[rune.name]=true end
        local count=item.itemSocketCount or 0
        for i=1,count do
            local name=item.runes[i] or "None"
            if name~="None" and not valid[name] then return {error="unresolved_socket_contents"} end
            expected[i]=name
        end
        for _,line in ipairs(item.runeModLines or {}) do
            if line.disabled or not line.modList or line.extra then return {error="unresolved_socket_contents"} end
        end
        for _,r in ipairs(entry.runes) do
            if r.socket>count then return {error="no_socket"} end
            if not valid[r.name] or r.name=="None" then return {error="invalid_rune"} end
            local current=expected[r.socket]
            if current~=r.name then
                if tab:IsSocketBoundRune(item,current,choices) then return {error="socket_bound"} end
                table.insert(changed,r.socket)
                expected[r.socket]=r.name
                item.runes[r.socket]=r.name
            end
        end
        if #changed>0 then
            item:UpdateRunes()
            item:BuildAndParseRaw()
            if item.itemSocketCount~=count then return {error="socket_count_changed"} end
            for i=1,count do
                if (item.runes[i] or "None")~=expected[i] then return {error="socket_mismatch"} end
            end
            for _,line in ipairs(item.runeModLines or {}) do
                if line.disabled or not line.modList or not next(line.modList) or line.extra then
                    return {error="unsupported_rune_modifier"}
                end
            end
        end
        return {raw=#changed>0 and item.raw or entry.raw, original=original, changed=changed}
    end
    local rows={}
    for _,entry in ipairs(entries) do
        local ok,result=pcall(prepare,entry)
        table.insert(rows,ok and result or {error="invalid_socket_setup"})
    end
    return {rows=rows}
end

-- Item IDs are reassigned on import. Compare enabled granted effects by
-- slot and skill instead of comparing transient inventory IDs.
local function tradeGrants(b)
    local names={}
    for _,g in ipairs(b.skillsTab.socketGroupList) do
        local gem=g.gemList and g.gemList[1]
        if g.enabled and gem and gem.enabled and gem.nameSpec and
                type(g.source)=="string" and g.source:match("^Item:") then
            names[#names+1]=(g.slot or "Item").." / "..gem.nameSpec
        end
    end
    return names
end

local function verifyTradeItems(b,changes,issues,details,augments)
    local warnings=b.calcsTab.mainEnv.itemWarnings or {}
    for _,key in ipairs({"jewelLimitWarning","augmentLimitWarning","socketLimitWarning"}) do
        if warnings[key] and next(warnings[key]) then table.insert(issues,key) end
    end
    for _,change in ipairs(changes) do
        local slot=b.itemsTab.slots[change.slot]
        local item=slot and b.itemsTab.items[slot.selItemId]
        if not item or (slot.nodeId and not b.spec.allocNodes[slot.nodeId]) then
            table.insert(issues,"inactive_slot")
        else
            for _,rune in ipairs(uncertainAugments(b.itemsTab,item)) do
                if not augments or #augments==0 then
                    table.insert(issues,"unverified_limited_augment")
                end
                if not augments then return end
                if #augments<12 then
                    augments[#augments+1]={slot=change.slot,name=rune.name,limit=rune.limit}
                end
            end
            local req=item.requirements or {}
            if math.max(req.level or 0,req.runeLevel or 0)>b.characterLevel then
                table.insert(issues,"item_level_requirement")
            end
            for _,kind in ipairs({"implicitModLines","explicitModLines","enchantModLines","runeModLines"}) do
                for index,line in ipairs(item[kind] or {}) do
                    if not line.modList or line.extra or line.disabled then
                        if not details or #details==0 then table.insert(issues,"unparsed_mods") end
                        if not details then return end
                        -- Keep the affected slot and PoB line position, never arbitrary pasted text.
                        table.insert(details,{slot=change.slot,kind=kind,index=index})
                        if #details>=12 then return end
                    end
                end
            end
        end
    end
end
