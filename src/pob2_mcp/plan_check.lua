-- Read-only checks on the final MAIN calculation. Other scenarios can use
-- different weapon sets, so effect membership is specific to the selected skill.
local function checkPlan(b, changes)
    local reasons, seen = {}, {}
    local function reject(reason)
        if not seen[reason] then
            seen[reason] = true
            reasons[#reasons+1] = reason
        end
    end
    local groups = b.skillsTab.socketGroupList
    local env = b.calcsTab.mainEnv
    local main = env.player.mainSkill
    local active = main and main.activeEffect
    local flags = active and ((active.statSet or {}).skillFlags or main.skillFlags) or {}
    if not active or not main.socketGroup or main.socketGroup ~= groups[b.mainSocketGroup]
            or not main.socketGroup.enabled or flags.disable then
        reject("inactive_skill")
    end
    local applied, lineage = {}, {}
    for _, effect in ipairs(main and main.effectList or {}) do
        if effect.grantedEffect.support and effect.srcInstance then applied[effect.srcInstance] = true end
    end
    for _, warning in ipairs((env.itemWarnings or {}).lineageSupportGemLimitWarning or {}) do
        lineage[warning[1]] = true
    end

    local function granted(gem)
        return gem and (gem.grantedEffect or gem.gemData and gem.gemData.grantedEffect)
    end
    local function support(change)
        local group = groups[change.group]
        local gems = group and group.gemList
        local first = gems and gems[1]
        local source = granted(first)
        if not source or not first.enabled or not group.enabled or source.support then return "inactive_skill" end
        if group.noSupports or source.cannotBeSupported then return "cannot_be_supported" end
        local gem = gems[change.gem]
        local ge = granted(gem)
        if not ge or not ge.support or not gem.gemData or ge.hidden or ge.hideFromSideBar or
                ge.legacy or ge.fromItem or ge.fromTree or gem.fromItem or gem.fromTree then
            return "bad_support_socket"
        end
        if gem.errMsg or gem.gemData.name ~= change.name or not gem.enabled or
                (change.level and gem.level ~= change.level) or
                (change.quality and gem.quality ~= change.quality) then return "bad_gem" end
        if (gem.reqLevel or 0) > b.characterLevel then return "level" end
        local count, families = 0, {}
        for _, name in ipairs(ge.gemFamily or {}) do families[name] = true end
        for index, other in ipairs(gems) do
            local gd = granted(other)
            if gd and gd.support and not gd.hidden then
                count = count + 1
                if index ~= change.gem then
                    if gd.id == ge.id or gd.plusVersionOf == ge.id or ge.plusVersionOf == gd.id then
                        return "duplicate"
                    end
                    for _, name in ipairs(gd.gemFamily or {}) do
                        if families[name] then return "family" end
                    end
                end
            end
        end
        if count > 5 then return "support_sockets_full" end
        if lineage[change.name] then return "lineage" end
        if main and main.socketGroup == group and not applied[gem] then return "incompatible" end
    end

    for _, change in ipairs(changes or {}) do
        if change.op == "skill" then
            local reason = support(change)
            if reason then reject(reason..":"..tostring(change.group)..":"..tostring(change.gem)) end
        elseif change.op == "equip" then
            local slot = b.itemsTab.slots[change.slot]
            local id = slot and slot.selItemId
            -- Text imports receive a new internal item id in offlineApply.
            if not id or id == 0 or not b.itemsTab.items[id] or (change.id and change.id ~= id) then
                reject("bad_item:"..tostring(change.slot))
            end
        end
    end
    return reasons
end
