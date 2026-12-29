-- Detached worker only. The imported CompareEntry is a second build, not a
-- source of settings for the primary build. Never return the entry or its XML.
local function evaluateComparison(b, q)
    local tab = b.compareTab
    if not (tab and tab.ImportBuild and tab.GetActiveCompare and data.powerStatList
            and data.powerStatList.GetFromOutput) then
        return {error="compare_unavailable"}
    end
    local ok, imported = pcall(tab.ImportBuild, tab, q.xml, "Target")
    local target = ok and imported and tab:GetActiveCompare()
    if not (target and target.spec and target.calcsTab and target.calcsTab.mainEnv) then
        return {error="unsupported_comparison_build"}
    end
    if q.targetSkill or q.targetGroup then
        local err = selectSkill(target, {skill=q.targetSkill, group=q.targetGroup})
        if err then return {error="target_"..err} end
    end
    local function number(value)
        return type(value) == "number" and math.abs(value) < math.huge
    end
    local function label(value)
        if type(value) ~= "string" then return nil end
        value = StripEscapes(value):gsub("%c", " ")
        if #value <= 160 then return value end
        -- Avoid cutting through a multi-byte character.
        return value:sub(1,157):gsub("[\192-\255][\128-\191]*$", "").."..."
    end
    local power = {stat=q.metric}
    local function stat(output)
        local v = data.powerStatList.GetFromOutput(output, power)
        if number(v) then return v end
    end
    local function summary(build)
        local env = build.calcsTab.mainEnv
        local effect = env.player.mainSkill.activeEffect
        local output = build.calcsTab.mainOutput
        local minion = q.metric:match("^Minion(.+)")
        local hasStat = q.metric == "FullDPS" or (not minion and number(output[q.metric]))
            or (minion and output.Minion and number(output.Minion[minion]))
        return {level=build.characterLevel, class=build.spec.curClassName,
            ascendancy=build.spec.curAscendClassName, weaponSet=env.weaponSet,
            skill=label(effect.grantedEffect.name), skillLevel=effect.level, group=build.mainSocketGroup,
            part=env.player.mainSkill.skillPart, statSet=effect.statSet and effect.statSet.index,
            treeVersion=build.spec.treeVersion, config=build.configTab.activeConfigSetId,
            itemSet=build.itemsTab.activeItemSetId, skillSet=build.skillsTab.activeSkillSetId,
            value=hasStat and stat(output) or nil}
    end
    local result = {section=q.section, metric=q.metric, base=summary(b), target=summary(target),
        notes={}, rows={}, offset=q.offset}
    local rows = {}
    local function note(s) table.insert(result.notes, s) end
    local function add(row, delta, baseline)
        if number(delta) then
            row.delta = delta
            baseline = baseline or result.base.value
            if number(baseline) and baseline ~= 0 then
                local pc = 100 * delta / math.abs(baseline)
                if number(pc) then row.percent = pc end
            end
        end
        table.insert(rows, row)
    end
    if not result.base.value then return {error="unknown_metric"} end
    if result.base.value ~= b.calcsTab.mainOutput[q.metric]
            or result.target.value ~= target.calcsTab.mainOutput[q.metric] then
        note("Selected values follow PoB power rules, including minion DPS or FullDPS fallback. Overview rows are raw.")
    end
    if result.base.skill ~= result.target.skill or result.base.weaponSet ~= result.target.weaponSet
            or result.base.part ~= result.target.part or result.base.statSet ~= result.target.statSet then
        note("The selected skills, parts or weapon sets differ.")
    end
    local function custom(build)
        local tab = build.configTab
        local cfg = tab.configSets[tab.activeConfigSetId]
        local active = {}
        for _, block in ipairs(cfg and cfg.customModsList or {}) do
            if block.enabled ~= false and block.text and block.text ~= "" then table.insert(active,block.text) end
        end
        return (table.concat(active,"\n"):gsub("\r\n","\n"))
    end
    result.customModifiersDiffer = custom(b) ~= custom(target)
    if result.customModifiersDiffer then note("Enabled custom modifier text differs. Text is withheld.") end
    local settings = {}
    if tab.NormalizeConfigVals then
        for _, option in ipairs(tab.configOptions or {}) do
            local key = option.var
            if key and option.apply and option.type ~= "text" then
                local x, y = b.configTab.input[key], target.configTab.input[key]
                local a, z = tab:NormalizeConfigVals(option,x,y)
                if a ~= z then table.insert(settings,{option=option, x=x, y=y, before=a, after=z}) end
            end
        end
        result.configDifferences = #settings
        if #settings > 0 then
            note("Active configurations differ. Inspect the config section before ranking changes.")
        end
    end
    if q.section == "overview" then
        note("Independent active setups, including their own configuration. Delta is target minus base.")
        local a, z = b.calcsTab.mainOutput, target.calcsTab.mainOutput
        local seen = {}
        for _, output in ipairs({a,z}) do
            for name in pairs(output) do
                if type(name) == "string" and not seen[name] and a[name] ~= z[name]
                        and (number(a[name]) or number(z[name])) then
                    seen[name] = true
                    local x, y = number(a[name]) and a[name] or nil, number(z[name]) and z[name] or nil
                    add({name=label(name), before=x, after=y}, x and y and y-x, x)
                end
            end
        end
    else
        note("Independent impacts on the base build, not additive. Missing delta means unscored.")
        local categories = {nodes="treeNodes", skills="skillGems", supports="supportGems", config="config"}
        local category = categories[q.section]
        local impacts = {}
        if category then
            if not tab.ComparePowerBuilder then return {error="compare_power_unavailable"} end
            wipeGlobalCache()
            local success = pcall(tab.ComparePowerBuilder, tab, target, power, {[category]=true})
            if not success or not tab.comparePowerResults then return {error="compare_power_failed"} end
            -- ComparePowerBuilder scales percentages for display and omits rounded zeros.
            local scale = 1
            for _, ds in ipairs(b.displayStats) do
                if ds.stat == q.metric then
                    scale = (ds.pc or ds.mod) and 100 or 1
                    break
                end
            end
            for _, r in ipairs(tab.comparePowerResults) do
                local key = r.nodeId or r.name
                if impacts[key] == nil then impacts[key] = r.impact / scale
                else impacts[key] = false end
            end
            note("PoB Compare omits zero or rounded-to-zero impacts and can skip unsupported differences.")
        end
        local function union(a, z, fn)
            for key, x in pairs(a) do fn(key, x, z[key]) end
            for key, y in pairs(z) do if a[key] == nil then fn(key, nil, y) end end
        end
        if q.section == "nodes" then
            note("Impacts add the target node alone, without path costs, passing nodes or a weapon-set swap.")
            local function node(spec, n)
                if not n then return nil end
                local choice = spec.hashOverrides and spec.hashOverrides[n.id]
                return {set=n.allocMode or 0, variant=choice and choice.variantIndex,
                    stats=label(table.concat(n.sd or {}, " / "))}
            end
            union(b.spec.allocNodes, target.spec.allocNodes, function(id, x, y)
                local a, z = node(b.spec,x), node(target.spec,y)
                if not a or not z or a.set ~= z.set or a.variant ~= z.variant or a.stats ~= z.stats then
                    local n = b.spec.nodes[id]
                    local dist = n and n.pathDist
                    add({name=label((y or x).dn), nodeId=id, before=a, after=z,
                        distance=not x and dist and dist < 1000 and dist or nil}, impacts[id])
                end
            end)
        elseif q.section == "items" or q.section == "jewels" then
            note("Same-slot trials with actual rolls. No path allocation or best-socket search. Check requirements.")
            local calc, baseline = b.calcsTab:GetMiscCalculator()
            local function slots(build)
                local selected = {}
                for name, slot in pairs(build.itemsTab.slots) do
                    if (not not slot.nodeId) == (q.section == "jewels") then
                        selected[name] = build.itemsTab.items[slot.selItemId]
                    end
                end
                return selected
            end
            local function raw(item)
                if item then return ((item.raw or ""):gsub("\r\n","\n"):gsub("\nUnique ID:[^\n]*","")) end
            end
            local function itemInfo(item)
                if item then return {name=label(item.name), base=label(item.baseName), rarity=label(item.rarity)} end
            end
            union(slots(b), slots(target), function(name, x, y)
                if raw(x) == raw(y) then return end
                local slot = b.itemsTab.slots[name]
                local row = {name=label(name), before=itemInfo(x), after=itemInfo(y), nodeId=slot and slot.nodeId}
                if not slot or (slot.nodeId and not b.spec.allocNodes[slot.nodeId]) then
                    row.reason = "unavailable_slot"
                elseif slot.weaponSet and slot.weaponSet ~= result.base.weaponSet then
                    row.reason = "inactive_weapon_set"
                else
                    local success, impact = pcall(function()
                        local item
                        if y then
                            item = new("Item"):Item(y.raw)
                            assert(item.base and b.itemsTab:IsItemValidForSlot(item, name))
                        end
                        local output = calc({repSlotName=name, repItem=item}, q.metric == "FullDPS")
                        return stat(output) - stat(baseline)
                    end)
                    if success then add(row, impact, stat(baseline)) return end
                    row.reason = "incompatible_item_or_skill"
                end
                add(row)
            end)
        elseif q.section == "config" then
            note("Applied non-text options only. Defaults are normalized by CompareTab.")
            local function safe(v)
                if type(v) == "boolean" or number(v) then return v end
                return label(v)
            end
            local function display(option, value)
                return tab:FormatConfigValue(option,value):gsub("%^%x", ""):gsub("%^x%x%x%x%x%x%x", "")
            end
            if not tab.NormalizeConfigVals then return {error="compare_config_unavailable"} end
            for _, change in ipairs(settings) do
                local option = change.option
                local title = (option.label or option.var):gsub(":$", "")
                local name = title.."  ("..display(option,change.x).." -> "..display(option,change.y)..")"
                add({name=label(title), key=option.var, before=safe(change.before),
                    after=safe(change.after)}, impacts[name])
            end
        elseif q.section == "skills" or q.section == "supports" then
            local supports = q.section == "supports"
            note(supports and "Main groups only. Impact appends a support, without freeing a socket."
                or "Impact adds the target group alongside existing groups. It does not replace the main skill.")
            local function entries(build)
                local map, counts = {}, {}
                local function put(name, value, nativeName)
                    counts[name] = (counts[name] or 0) + 1
                    local key = name.."\0"..counts[name]
                    map[key] = {name=name, value=value, nativeName=nativeName or name}
                end
                for index, group in ipairs(build.skillsTab.socketGroupList) do
                    if not supports or index == build.mainSocketGroup then
                        local gems, active = {}, {}
                        for _, gem in ipairs(group.gemList or {}) do
                            local effect = tab:GetGemGrantedEffect(gem)
                            local name = effect and effect.name or gem.nameSpec or "?"
                            if effect and not effect.support then table.insert(active, name) end
                            local set = effect and gem.statSet and gem.statSet[effect.id]
                            local desc = label(name).." "..(gem.level or 0).."/"..(gem.quality or 0)
                                ..(gem.enabled == false and " (off)" or "")
                                ..(gem.skillPart and " part="..gem.skillPart or "")
                                ..(set and " stat="..set or "")
                            if supports and effect and effect.support then put(name, desc) end
                            table.insert(gems, desc)
                        end
                        if not supports then
                            local sets = (group.set1 ~= false and "1" or "")..(group.set2 ~= false and "2" or "")
                                ..(group.set3 ~= false and "3" or "")
                            local nativeName = tab:GetSocketGroupLabel(group)
                            local name = #active > 0 and table.concat(active," + ") or nativeName
                            put(name, {gems=gems, sets=sets, enabled=group.enabled}, nativeName)
                        end
                    end
                end
                return map, counts
            end
            local a, left = entries(b)
            local z, right = entries(target)
            union(a, z, function(key, x, y)
                local from, to = x and x.value, y and y.value
                if from == to or (not supports and x and y and from.sets == to.sets and from.enabled == to.enabled
                        and table.concat(from.gems,"\0") == table.concat(to.gems,"\0")) then return end
                local name = (y or x).name
                local score = y and right[name] == 1 and (left[name] or 0) <= 1 and impacts[y.nativeName]
                add({name=label(name), index=tonumber(key:match("(%d+)$")), before=from, after=to}, score)
            end)
        else
            return {error="unknown_compare_section"}
        end
    end
    table.sort(rows, function(a, z)
        if (a.delta == nil) ~= (z.delta == nil) then return a.delta ~= nil end
        local x, y = a.delta or 0, z.delta or 0
        if q.sort == "absolute" then x,y = math.abs(x),math.abs(y) end
        if x ~= y then
            if q.sort == "loss" then return x < y end
            return x > y
        end
        if a.name ~= z.name then return (a.name or "") < (z.name or "") end
        return (a.nodeId or a.key or a.index or "") < (z.nodeId or z.key or z.index or "")
    end)
    result.total = #rows
    -- Count the full native result before paging. A missing impact is not a zero.
    result.unscored = 0
    for _, row in ipairs(rows) do
        if row.delta == nil then result.unscored = result.unscored + 1 end
    end
    for i=q.offset+1,math.min(#rows,q.offset+q.limit) do table.insert(result.rows,rows[i]) end
    return result
end
