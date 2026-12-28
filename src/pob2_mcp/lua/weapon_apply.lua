-- Detached worker only. Discard the entire copy if a step fails. A plan must
-- name every refunded node, and list new nodes in allocation order.
local function weaponEditable(spec,granted,id)
    local function ordinary(n)
        return n and (n.type == "Normal" or n.type == "Notable")
            and not (n.ascendancyName or n.containJewelSocket or n.isJewelSocket
                or n.isAttribute or n.isMultipleChoice or n.isMultipleChoiceOption
                or n.isMultipleChoiceVariant or n.variantRequirement or n.isOnlyWeaponSet
                or n.isFreeAllocate or n.isQuestReward or n.isGrantedPassive)
    end
    return ordinary(spec.nodes[id]) and ordinary(spec.tree.nodes[id])
        and not spec.hashOverrides[id] and not granted[id]
end

local function applyWeaponPlan(b, plan, anchors)
    if not b.abortSave then return "detached_tree_required" end
    local spec = b.spec
    if not spec.GetAllocationPath then return "unsupported_weapon_paths" end
    local granted = b.calcsTab.mainEnv.grantedPassives

    -- Check both directions. PoB may prune orphans, remove dependent nodes,
    -- or promote a specialised branch when pathing to a new common node.
    local expected = {}
    for id, n in pairs(spec.allocNodes) do expected[id] = n.allocMode or 0 end
    local function matches()
        for id, mode in pairs(expected) do
            local n = spec.allocNodes[id]
            if not n or (n.allocMode or 0) ~= mode then return false end
        end
        for id in pairs(spec.allocNodes) do
            if not expected[id] then return false end
        end
        return true
    end

    for _, id in ipairs(plan.refund or {}) do
        if not expected[id] or not weaponEditable(spec,granted,id) then return "invalid_weapon_refund" end
        expected[id] = nil
    end
    for _, id in ipairs(plan.refund or {}) do
        local n = spec.allocNodes[id]
        if n then -- A preceding refund can already have removed this dependent.
            for _, dep in ipairs(n.depends) do
                if expected[dep.id] then return "unlisted_weapon_dependency" end
            end
            spec:DeallocNode(n)
        end
    end
    if not matches() then return "unexpected_weapon_refund" end

    for _, step in ipairs(plan.add or {}) do
        local id, mode = step.id, step.set
        local n = spec.nodes[id]
        if expected[id] or not weaponEditable(spec,granted,id) or n.alloc
            or (mode ~= 0 and mode ~= 1 and mode ~= 2 and mode ~= 3) then
            return "invalid_weapon_allocation"
        end
        -- Passing an explicit one-hop path avoids automatic allocation of
        -- connectors and conversion of other point pools.
        local path = spec:GetAllocationPath(n, mode)
        if not path or #path ~= 1 or path[1] ~= n then return "invalid_weapon_path" end
        local root = path.root
        if not root or not (root.connectedToStart or root.type == "ClassStart"
            or root.type == "AscendClassStart") then return "disconnected_weapon_path" end
        anchors[tostring(id)]={id=root.id,name=root.dn,set=root.allocMode or 0}
        local previous = spec.allocMode
        spec.allocMode = mode
        spec:AllocNode(n, path)
        spec.allocMode = previous
        expected[id] = mode
        if not matches() then return "unexpected_weapon_allocation" end
    end
    b:SyncLoadouts()
    b.modFlag, b.buildFlag = true, true
end
