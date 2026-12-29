-- Detached worker only. Mirror the ItemsTab rune selector on a fresh copy for
-- each trial. An add-mod tooltip would retain the old augment and miss local rolls.
local function evaluateRunes(b, q)
    local tab, env = b.itemsTab, b.calcsTab.mainEnv
    local slot = tab.slots[q.slot]
    local item = slot and tab.items[slot.selItemId]
    if not item then return {error="empty_slot"} end
    if not tab.GetValidRunesForItem or not tab.IsSocketBoundRune or not item.raw
        or not item.UpdateRunes or not env.itemWarnings then return {error="unsupported_runes"} end
    local activeName = q.slot:match("^(Weapon [12])") or q.slot
    if (slot.weaponSet and slot.weaponSet ~= env.weaponSet)
        or env.player.itemList[activeName] ~= item then return {error="inactive_slot"} end
    if not item.itemSocketCount or q.socket < 1 or q.socket > item.itemSocketCount then
        return {error="no_socket"}
    end
    local choices = tab:GetValidRunesForItem(item)
    local byName, sockets = {}, {}
    for _, rune in ipairs(choices) do byName[rune.name] = rune end
    for i=1,item.itemSocketCount do
        local name = item.runes[i] or "None"
        if name ~= "None" and not byName[name] then return {error="unresolved_socket_contents"} end
        sockets[i] = name
    end
    for _, line in ipairs(item.runeModLines or {}) do
        if line.disabled then return {error="disabled_rune_modifier"} end
    end
    local current = sockets[q.socket]
    if tab:IsSocketBoundRune(item, current, choices) then
        return {slot=q.slot, item=item.name, socket=q.socket, current=current, sockets=sockets,
            blocked="socket_bound", total=0, evaluated=0, rows={},
            warnings={"PoB marks this augment as bound. No replacement was tested."}}
    end
    local function finite(v)
        return type(v) == "number" and math.abs(v) < math.huge
    end
    local calc, base = b.calcsTab:GetMiscCalculator()
    local baseline, fullDPS = {}, false
    for _, key in ipairs(q.metrics) do
        if not finite(base[key]) then return {error="unknown_metric:"..key} end
        baseline[key] = base[key]
        if key == "FullDPS" or key == "FullDotDPS" then fullDPS = true end
    end
    local function trial(name)
        -- Reparse just the item. Live item fields can point to the entire
        -- calculation environment, including cached previous candidates.
        local test = new("Item"):Item(item.raw)
        test.id = item.id
        test.runes[q.socket] = name
        test:UpdateRunes()
        test:BuildAndParseRaw()
        if test.itemSocketCount ~= item.itemSocketCount then return nil, "failed" end
        for i=1,item.itemSocketCount do
            if (test.runes[i] or "None") ~= (i == q.socket and name or sockets[i]) then
                return nil, "failed"
            end
        end
        local output = calc({repSlotName=q.slot, repItem=test}, fullDPS)
        local stats = {}
        for key, old in pairs(baseline) do
            if not finite(output[key]) or not finite(output[key]-old) then return nil, "failed" end
            stats[key] = output[key]
        end
        local unsupported = false
        for _, line in ipairs(test.runeModLines or {}) do
            if line.extra or not line.modList or not next(line.modList) then unsupported = true end
        end
        return stats, nil, unsupported
    end
    -- CalcSetup writes violations to mainEnv even during CALCULATOR trials.
    -- Isolate them per candidate. This covers shared limitId groups, active
    -- off-hand weapons and any character rune sockets the build has unlocked.
    local function replace(name)
        local original = env.itemWarnings.augmentLimitWarning
        env.itemWarnings.augmentLimitWarning = nil
        local ok, stats, reason, unsupported = pcall(trial, name)
        local conflicts = env.itemWarnings.augmentLimitWarning
        env.itemWarnings.augmentLimitWarning = original
        if not ok or not stats then return nil, reason or "failed" end
        if conflicts and #conflicts > 0 then return nil, "limit" end
        return stats, nil, unsupported
    end
    local control, reason = replace(current)
    if not control then
        return {error=reason == "limit" and "existing_augment_limit" or "rune_baseline_unavailable"}
    end
    for key, old in pairs(baseline) do
        if math.abs(control[key]-old) > 1e-6 * math.max(1, math.abs(old)) then
            return {error="rune_roundtrip_changed:"..key}
        end
    end
    local without = current == "None" and control or replace("None")
    if not without then return {error="rune_removal_unavailable"} end

    local query, candidates = (q.query or ""):lower(), {}
    local kind = q.kind or "runes"
    for _, rune in ipairs(choices) do
        local include = kind == "all" or kind == rune.type
            or kind == "runes" and (rune.type == "Rune" or rune.type == "SoulCore")
        if include and rune.name ~= "None" and rune.name:lower():find(query,1,true) then
            candidates[#candidates+1] = rune
        end
    end
    table.sort(candidates, function(x,y) return x.name < y.name end)
    local started, count, evaluated = GetTime(), 0, 0
    local rows, exclusions = {}, {current=0,level=0,restricted=0,limit=0,failed=0}
    local primary = q.metrics[1]
    local function evaluate(rune)
        if rune.name == current then return "current" end
        if (rune.req or 0) > b.characterLevel then return "level" end
        -- Some releases omit the corruption flag on the dropdown entry.
        if item.corrupted or item.sanctified then
            local raw = data.itemMods.Runes[rune.name]
            local mod = raw and raw[rune.slot]
            if not mod or not mod.canSocketInCorruptedSanctified then return "restricted" end
        end
        evaluated = evaluated + 1
        local stats, skipped, unsupported = replace(rune.name)
        if not stats then return skipped end
        local delta = {}
        for key, old in pairs(baseline) do delta[key] = stats[key]-old end
        local percent = baseline[primary] ~= 0 and 100 * delta[primary] / math.abs(baseline[primary])
        rows[#rows+1] = {
            name=rune.name, type=rune.type, lines=rune.lines, requiredLevel=rune.req,
            bound=tab:IsSocketBoundRune(item,rune.name,choices), limit=rune.limit,
            stats=stats, delta=delta, percent=finite(percent) and percent or nil,
            unparsedSocketMods=unsupported,
        }
    end
    for _, rune in ipairs(candidates) do
        if GetTime()-started > 70000 then break end
        count = count + 1
        local skipped = evaluate(rune)
        if skipped then exclusions[skipped] = exclusions[skipped] + 1 end
    end
    local function score(row)
        local value = row.delta[primary]
        if q.sort == "loss" then return -value end
        if q.sort == "absolute" then return math.abs(value) end
        return value
    end
    table.sort(rows, function(x,y)
        local a, z = score(x), score(y)
        if a ~= z then return a > z end
        return x.name < y.name
    end)
    local page = {}
    for i=q.offset+1,math.min(#rows,q.offset+q.limit) do page[#page+1]=rows[i] end
    local warnings = {
        "One socket on the selected loadout. Verify other weapon sets, requirements, availability and costs.",
        "A bound augment cannot be replaced. Bonded lines require their unlock. Unparsed socket mods may be missing."
    }
    if count < #candidates then warnings[#warnings+1]="Partial ranking. Narrow the name filter." end
    if exclusions.failed > 0 then warnings[#warnings+1]="Some trials failed or lost a selected stat." end
    if exclusions.restricted > 0 then
        warnings[#warnings+1]="Skipped augments without permission for corrupted or sanctified items in PoB data."
    end
    return {
        slot=q.slot, item=item.name, socket=q.socket, sockets=sockets, current=current, kind=kind,
        baseline=baseline, withoutRune=without, metrics=q.metrics, sort=q.sort, rows=page,
        matched=#candidates, evaluated=evaluated, skipped=count-#rows, exclusions=exclusions,
        truncated=count<#candidates, total=#rows, offset=q.offset, limit=q.limit, warnings=warnings,
    }
end
