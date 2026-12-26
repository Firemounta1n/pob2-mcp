-- Detached build only. Use CalcsTab's node calculator for both the standalone
-- effect and the whole path, as in PowerBuilder / PathPowerBuilder.
local function evaluatePower(b, q)
    local spec, env = b.spec, b.calcsTab.mainEnv
    local calc, base = b.calcsTab:GetMiscCalculator()
    local active = env.weaponSet or 1
    local weapon = q.scope == "weapon"
    local removing = q.mode == "allocated"
    local query = (q.query or ""):lower()
    local primary = q.metrics[1]
    local baseline, fullDPS = {}, false
    local function finite(v)
        return type(v) == "number" and math.abs(v) < math.huge
    end
    for _, key in ipairs(q.metrics) do
        if not finite(base[key]) then return {error="unknown_metric:"..key} end
        baseline[key] = base[key]
        if key == "FullDPS" or key == "FullDotDPS" then fullDPS = true end
    end

    local function allowed(mode)
        return mode == 0 or (weapon or q.scope == "active") and mode == active
    end
    local function global(n)
        return n.type == "Keystone" or n.type == "Socket" or n.containJewelSocket
    end
    local function eligible(n)
        return not n.ascendancyName and not n.isQuestReward and not n.isGrantedPassive
            and not env.grantedPassives[n.id]
            and (n.type == "Normal" or n.type == "Notable" or n.type == "Keystone")
    end
    local function addition(n)
        if not n.path then return end
        if weapon and global(n) then return end
        -- Radius jewels can allow allocation independent of the ordinary path.
        for _, leap in ipairs(n.intuitiveLeapLikesAffecting or {}) do
            if leap.alloc and allowed(leap.allocMode or 0) then
                return {n}, weapon and active or 0, leap.id
            end
        end
        if weapon and #(n.intuitiveLeapLikesAffecting or {}) > 0 then return end
        if #n.path > q.distance then return end
        local path, root = n.path, n.pathRoot or n.path.root
        local function valid(steps, anchor)
            if not steps or #steps == 0 or #steps > q.distance then return false end
            if weapon and (not anchor or not anchor.alloc) then return false end
            if not allowed(anchor and anchor.allocMode or 0) then return false end
            -- A common root can fund a specialized path. The destination pool
            -- controls the legality of each new step, independently of the root.
            local set = weapon and active or anchor and anchor.allocMode or 0
            for _, step in ipairs(steps) do
                if step.alloc or step.ascendancyName or step.isQuestReward or step.isGrantedPassive
                    or (set == 0 and step.isOnlyWeaponSet) or (set ~= 0 and global(step)) then
                    return false
                end
            end
            return true
        end
        -- The displayed shortest path may start on a different weapon set.
        -- Ask PoB for an alternative instead of promoting a specialised branch.
        if not valid(path, root) then
            if not spec.GetAllocationPath then return end
            path = spec:GetAllocationPath(n, (weapon or q.scope == "active") and active or 0)
            root = path and path.root
            if not valid(path, root) and q.scope == "active" then
                path = spec:GetAllocationPath(n, 0)
                root = path and path.root
            end
            if not valid(path, root) then return end
        end
        local steps = {}
        for i = #path, 1, -1 do steps[#steps + 1] = path[i] end
        return steps, weapon and active or root and root.allocMode or 0, root and root.id
    end
    local function removal(n)
        local mode = n.allocMode or 0
        if weapon and mode ~= active then return end
        if not allowed(mode) or not n.depends or #n.depends > q.distance then return end
        local steps = {n}
        -- Don't combine different point pools or silently unsocket jewels.
        for _, dep in ipairs(n.depends) do
            if (dep.allocMode or 0) ~= mode or not eligible(dep) then return end
            if dep ~= n then steps[#steps + 1] = dep end
        end
        return steps, mode
    end
    -- Optimizer scans only need paths the detached replay can change.
    -- Filter before counting candidates so skipped means a failed calculation.
    local function editable(path)
        for _, step in ipairs(path) do
            if not weaponEditable(spec,env.grantedPassives,step.id) then return false end
        end
        return true
    end
    local route = removing and removal or addition
    local candidates = {}
    for id, n in pairs(spec.nodes) do
        if eligible(n) and (not not n.alloc) == removing
            and (not q.notableOnly or n.type == "Notable")
            and (query == "" or tostring(id) == query or n.dn:lower():find(query, 1, true)) then
            local path, mode, root = route(n)
            if path and (not q.routesOnly or editable(path)) then
                candidates[#candidates + 1] = {node=n, path=path, mode=mode, root=root}
            end
        end
    end
    -- Bound work independently from pagination. Consider nearest paths first,
    -- with stable node IDs breaking ties. Never claim a timed-out scan is complete.
    table.sort(candidates, function(a, c)
        if #a.path == #c.path then return a.node.id < c.node.id end
        return #a.path < #c.path
    end)
    local function change(steps, mode)
        local nodes = {}
        for _, step in ipairs(steps) do
            -- A temporary view preserves weapon conditions without modifying
            -- the passive tree shared by subsequent calculations.
            local node = step
            if not removing and mode ~= 0 then
                node = setmetatable({allocMode=mode}, {__index=step})
            end
            nodes[node] = true
        end
        local override = removing and {removeNodes=nodes} or {addNodes=nodes}
        local ok, output = pcall(calc, override, fullDPS)
        if not ok or not output then return end
        local delta = {}
        for _, key in ipairs(q.metrics) do
            if not finite(output[key]) or not finite(output[key] - baseline[key]) then return end
            delta[key] = output[key] - baseline[key]
        end
        return delta
    end
    local rows, warnings = {}, {}
    local count, started = 0, GetTime()
    for _, entry in ipairs(candidates) do
        if count >= 1200 or GetTime() - started > 70000 then break end
        count = count + 1
        local n, path, mode = entry.node, entry.path, entry.mode
        local single
        if not q.routesOnly or #path == 1 then single = change({n}, mode) end
        local delta = single
        if #path > 1 then delta = change(path, mode) end
        if delta and (single or q.routesOnly) then
            local ids, choice, protected = {}, false, false
            for i, step in ipairs(path) do
                ids[i] = step.id
                local original = spec.tree.nodes[step.id] or step
                if step.isAttribute or original.isAttribute or step.isMultipleChoiceVariant then choice = true end
                if global(step) or global(original) or step.isOnlyWeaponSet or step.isMultipleChoiceVariant
                    or step.isFreeAllocate then protected=true end
            end
            rows[#rows + 1] = {
                id=n.id, name=n.dn, kind=n.type, stats=n.sd, x=n.x, y=n.y, set=mode,
                points=#ids, path=ids, root=entry.root, single=single, delta=delta,
                perPoint=delta[primary]/#ids, hasChoice=choice or nil, protectedPath=protected or nil
            }
        end
    end
    local function score(row)
        local value = row.delta[primary]
        if q.sort == "loss" then return -value end
        if q.sort == "absolute" then return math.abs(value) end
        if q.sort == "per_point" then return row.perPoint end
        return value
    end
    table.sort(rows, function(a, c)
        local left, right = score(a), score(c)
        if left ~= right then return left > right end
        if a.points ~= c.points then return a.points < c.points end
        return a.id < c.id
    end)
    local page = {}
    for i = q.offset + 1, math.min(#rows, q.offset + q.limit) do page[#page + 1] = rows[i] end
    if count < #candidates then
        warnings[#warnings + 1] = "Partial ranking. Narrow the distance or filter by name or node ID."
    end
    if count > #rows then warnings[#warnings + 1] = "Some changes failed or lost a numeric metric." end
    warnings[#warnings + 1] = "Tree estimates for one skill. Check point budget and attribute or variant choices separately."
    if removing then warnings[#warnings + 1] = "Excludes refunds involving sockets or mixed point pools." end
    local hero = heroSnapshot(b).hero
    hero.unsaved = nil
    return {
        hero=hero, baseline=baseline, mode=q.mode, scope=q.scope, distance=q.distance,
        sort=q.sort, metrics=q.metrics, matched=#candidates, evaluated=count,
        skipped=count-#rows, truncated=count<#candidates, total=#rows,
        offset=q.offset, limit=q.limit, rows=page, warnings=warnings
    }
end
