-- Detached build only. As in AppendAnointTooltip, replace the enchant on a
-- copy of the equipped amulet. Adding a tree node would keep the old anoint.
local function evaluateAnoints(b, q)
    local tab, spec, env = b.itemsTab, b.spec, b.calcsTab.mainEnv
    local slot = tab.slots.Amulet
    local item = slot and tab.items[slot.selItemId]
    if not item then return {error="no_amulet"} end
    if not tab.anointItem or not tab.getAnoint or not copyTableSafe then return {error="unsupported_anoints"} end
    local current = tab:getAnoint(item)
    if #item.enchantModLines ~= #current then return {error="unsupported_amulet_enchant"} end
    local warnings = {"PoB replacement estimates only. Check requirements, crafting eligibility and prices separately."}
    if #current > 1 then warnings[#warnings + 1] = "Only the first anoint is replaced." end
    if item.corrupted or item.sanctified or item.mirrored then
        warnings[#warnings + 1] = "Modified item is flagged as corrupted, sanctified or mirrored. Simulation only."
    end

    local function finite(v)
        return type(v) == "number" and math.abs(v) < math.huge
    end
    local calc, base = b.calcsTab:GetMiscCalculator()
    local metric, query = q.metric, (q.query or ""):lower()
    local baseline = base[metric]
    if not finite(baseline) then return {error="unknown_metric:"..metric} end
    local fullDPS = metric == "FullDPS" or metric == "FullDotDPS"
    -- anointItem reads only these fields of the ItemsTab. Avoid changing
    -- display state or calling BuildRaw on the equipped object itself.
    local view = {displayItem=copyTableSafe(item, false, true), anointEnchantSlot=1}
    local function replace(node)
        local trial = tab.anointItem(view, node)
        local output = calc({repSlotName="Amulet", repItem=trial}, fullDPS)
        return output[metric]
    end
    local ok, without = pcall(replace, nil)
    if not ok or not finite(without) then return {error="anoint_baseline_unavailable"} end

    -- PoB parses 'Allocates NAME' by name, not ID. Two different notables
    -- can share a name and a score must never be attached to the wrong recipe.
    local names, candidates, matched = {}, {}, 0
    local exclusions = {current=0, allocated=0, ambiguous=0, failed=0}
    for _, node in pairs(spec.tree.nodes) do
        if node.recipe and #node.recipe > 0 then
            names[node.dn] = (names[node.dn] or 0) + 1
            if query == "" or tostring(node.id) == query or node.dn:lower():find(query, 1, true) then
                candidates[#candidates + 1] = node
            end
        end
    end
    if not next(names) then return {error="unsupported_anoints"} end
    local equipped = {}
    for _, name in ipairs(current) do
        equipped[name] = true
        if names[name] ~= 1 then
            warnings[#warnings + 1] = "Existing anoint name is not unique in the recipe data. Verify the baseline."
        end
    end
    table.sort(candidates, function(a, c) return a.id < c.id end)
    local rows, started, evaluated = {}, GetTime(), 0
    for _, node in ipairs(candidates) do
        if GetTime() - started > 70000 then break end
        matched = matched + 1
        if equipped[node.dn] then
            exclusions.current = exclusions.current + 1
        elseif names[node.dn] > 1 then
            exclusions.ambiguous = exclusions.ambiguous + 1
        elseif spec.allocNodes[node.id] or env.grantedPassives[node.id] then
            exclusions.allocated = exclusions.allocated + 1
        else
            evaluated = evaluated + 1
            local success, value = pcall(replace, node)
            if success and finite(value) and finite(value - baseline) then
                local delta = value - baseline
                local percent = baseline ~= 0 and delta / baseline * 100
                rows[#rows + 1] = {
                    id=node.id, name=node.dn, stats=node.sd, recipe=node.recipe,
                    value=value, delta=delta, percent=finite(percent) and percent or nil
                }
            else
                exclusions.failed = exclusions.failed + 1
            end
        end
    end
    local function score(row)
        if q.sort == "loss" then return -row.delta end
        if q.sort == "absolute" then return math.abs(row.delta) end
        return row.delta
    end
    table.sort(rows, function(a, c)
        local left, right = score(a), score(c)
        if left ~= right then return left > right end
        return a.id < c.id
    end)
    local page = {}
    for i = q.offset + 1, math.min(#rows, q.offset + q.limit) do page[#page + 1] = rows[i] end
    if matched < #candidates then warnings[#warnings + 1] = "Partial ranking. Filter by name or node ID." end
    if exclusions.ambiguous > 0 then warnings[#warnings + 1] = "Skipped duplicate notable names." end
    if exclusions.failed > 0 then warnings[#warnings + 1] = "Some replacements could not be calculated." end
    local hero = heroSnapshot(b).hero
    hero.unsaved = nil
    return {
        hero=hero, amulet=item.name, current=current, metric=metric, sort=q.sort,
        baseline=baseline, withoutAnoint=without, matched=#candidates, evaluated=evaluated,
        skipped=matched-#rows, exclusions=exclusions, truncated=matched<#candidates, total=#rows,
        offset=q.offset, limit=q.limit, rows=page, warnings=warnings
    }
end
