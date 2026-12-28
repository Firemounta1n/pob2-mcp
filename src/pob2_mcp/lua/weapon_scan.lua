-- One prepared context for the exact baseline and all local path estimates.
-- Each final plan gets its own fresh copy, even when several share a worker.
local function weaponReport(b,q)
    if not b.spec.GetAllocationPath or not b.itemsTab.GetWeaponSetCount then
        return {error="unsupported_weapon_paths"}
    end
    local snapshot=heroSnapshot(b)
    local data={points=weaponPoints(b), stats=snapshot.stats, nodes={}, gear={}, names={}, descriptions={}}
    fillZeroRequirements(data.stats,b.calcsTab.mainOutput)
    for _,node in ipairs(snapshot.passives) do
        local key=tostring(node.id)
        data.nodes[key]=node.set or 0
        data.names[key]=node.name
        data.descriptions[key]=node.stats
    end
    for slot,item in pairs(snapshot.equipment) do data.gear[slot]=item.id end
    if q.modeName=="weapon_check" then return data end
    for _,scope in ipairs(q.lockCommon and {"weapon"} or {"common","weapon"}) do
        local paths={}
        data[scope]=paths
        for _,action in ipairs({"add","refund"}) do
            local distance=action=="add" and q.distance or q.refunds
            if distance>0 then
                local scan=evaluatePower(b,{
                    mode=action=="add" and "unallocated" or "allocated",scope=scope,
                    distance=distance,metrics=q.metrics,sort="gain",limit=1200,offset=0,routesOnly=true
                })
                if scan.error then return scan end
                for _,row in ipairs(scan.rows) do
                    for _,id in ipairs(row.path) do
                        local n=b.spec.nodes[id]
                        data.names[tostring(id)]=n.dn
                        data.descriptions[tostring(id)]=n.sd
                    end
                    row.stats, row.x, row.y, row.single=nil,nil,nil,nil
                end
                paths[action]=scan
            end
        end
    end
    return data
end
