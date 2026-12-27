-- Loaded inside Modules/Main.lua, after heroSnapshot. Never evaluate client code.
local heroPoll, offlineApply, offlineNodes, heroNative
do
local json = require("dkjson")
-- Portable PoB resolves Modules, Builds and bridge files from its working directory.
-- Headless workers use script path stubs. Only tests provide a separate absolute root.
local path, fallback = GetScriptPath()
local native = INPUT_JSON == nil and (not debug or not debug.getinfo or debug.getinfo(GetScriptPath, "S").what == "C")
local base = native and "." or (path or fallback or "")
heroNative = native or base:match("^%a:[/\\]")
local root = base .. "/PobMcp/bridge/"
local lastState
local function mark(state)
    if lastState == state then return end
    local f = io.open(root.."bridge.status","wb")
    if f then
        f:write(state," ",tostring(os.time()))
        f:close()
        lastState=state
    end
end
local session, pending, nextPoll = {}, nil, 0
local views = {TREE=true, ITEMS=true, SKILLS=true, CALCS=true, CONFIG=true,
    COMPARE=true, NOTES=true, IMPORT=true, PARTY=true}
local flags = {"modFlag", "searchFlag"}
local function check(value, code)
    if not value then error({code=code}, 0) end
    return value
end

-- Keep the user's existing in-memory work. SaveDB reparses every item, so it
-- is only called on an explicit Save, never to implement history or reads.
local function capture(b)
    local s = {tree=b.treeTab.activeSpec, n=#b.treeTab.specList, spec=b.spec:CreateUndoState(),
        jewels=copyTable(b.spec.jewels), skills=b.skillsTab:CreateUndoState(),
        items=b.itemsTab:CreateUndoState(), config=b.configTab.activeConfigSetId,
        configs=copyTable(b.configTab.configSets), order=copyTable(b.configTab.configSetOrderList),
        view=b.viewMode, dirty={}, level=b.characterLevel}
    for _, obj in ipairs({b,b.spec,b.treeTab,b.itemsTab,b.configTab,b.skillsTab}) do
        s.dirty[obj] = {}
        for _, key in ipairs(flags) do s.dirty[obj][key] = obj[key] end
    end
    return s
end

local function restore(b, s)
    local t, i, c = b.treeTab, b.itemsTab, b.configTab
    if t.activeSpec ~= s.tree then t:SetActiveSpec(s.tree, true) end
    while #t.specList > s.n do table.remove(t.specList) end
    b.spec.jewels = s.jewels
    b.spec:RestoreUndoState(s.spec)
    i:RestoreUndoState(s.items)
    i.activeItemSet = nil
    i:SetActiveItemSet(s.items.activeItemSetId, true)
    c.configSets, c.configSetOrderList = s.configs, s.order
    c:SetActiveConfigSet(s.config, false, true)
    b.skillsTab:RestoreUndoState(s.skills)
    b.viewMode, b.characterLevel, b.buildFlag = s.view, s.level, true
    for obj, values in pairs(s.dirty) do
        for _, key in ipairs(flags) do obj[key] = values[key] end
    end
end

local function copySets(b, title)
    check(type(title)=="string" and #title<=160 and title:match("%S") and not title:find("[%c{}%^]"), "bad_title")
    local t,i,g,c = b.treeTab,b.itemsTab,b.skillsTab,b.configTab
    for _, list in ipairs({t.specList,i.itemSets,g.skillSets,c.configSets}) do
        for _, set in pairs(list) do check(set.title ~= title, "duplicate_title") end
    end
    local tree = t:CopyTree(t.activeSpec, title)
    local items = i:CopyItemSet(i.activeItemSetId, title)
    local skills = g:CopySkillSet(g.activeSkillSetId, title)
    local config = c:CopyConfigSet(c.activeConfigSetId, title)
    b:SetActiveLoadout({specId=tree.id,itemSetId=items.id,skillSetId=skills.id,configSetId=config.id})
end

local function switchSets(b, a)
    local t,i,g,c = b.treeTab,b.itemsTab,b.skillsTab,b.configTab
    local tree,items = a.tree or t.activeSpec,a.items or i.activeItemSetId
    local skills,config = a.skills or g.activeSkillSetId,a.config or c.activeConfigSetId
    check((a.tree or a.items or a.skills or a.config) and t.specList[tree] and i.itemSets[items]
        and g.skillSets[skills] and c.configSets[config], "bad_set")
    b:SetActiveLoadout({specId=tree,itemSetId=items,skillSetId=skills,configSetId=config})
end

local function treeChange(b, a)
    local spec = b.spec
    local node = check(spec.nodes[a.node], "bad_node")
    check(node.type ~= "ClassStart" and node.type ~= "AscendClassStart" and
        not node.isGrantedPassive and not node.isFreeAllocate, "bad_node")
    if a.action == "allocate" then
        check(not node.alloc and node.path, "bad_path")
        spec:AllocNode(node)
        check(spec.allocNodes[a.node], "bad_path")
    elseif a.action == "remove" then
        check(node.alloc, "bad_node")
        spec:DeallocNode(node)
        check(not spec.allocNodes[a.node], "bad_node")
    else
        check(node.alloc and node.isAttribute and a.action=="attribute", "bad_node")
        local index = spec:GetAttributeIndexForNodeId(a.node, a.attribute)
        check(index>0, "bad_attribute")
        spec:SwitchAttributeNode(a.node, index)
        check(spec.hashOverrides[a.node] and spec.hashOverrides[a.node].dn==a.attribute, "bad_attribute")
        spec:BuildAllDependsAndPaths()
    end
end

local function equip(b, a)
    local i = b.itemsTab
    local slot = check(i.slots[a.slot], "bad_slot")
    check(not slot.nodeId or b.spec.allocNodes[slot.nodeId], "bad_slot")
    check((a.text~=nil) ~= (a.id~=nil), "bad_item")
    local item
    if a.text then
        check(type(a.text)=="string" and #a.text<=32768 and not a.text:find("%z"), "bad_item")
        item = new("Item"):Item(a.text)
    elseif a.id ~= 0 then
        item = check(i.items[a.id], "bad_item")
    end
    if item then
        check(item.base and i:IsItemValidForSlot(item, a.slot, i.activeItemSet), "bad_item")
        if a.text then i:AddItem(item, true) end
        for _, other in pairs(i.slots) do
            check(other==slot or other.selItemId~=item.id, "duplicate_item")
        end
    end
    local id = item and item.id or 0
    slot:SetSelItemId(id)
    i:PopulateSlots()
    check(slot.selItemId==id, "bad_item")
end

local function skill(b, a)
    local tab = b.skillsTab
    local group = check(tab.socketGroupList[a.group], "bad_group")
    if a.main then b.mainSocketGroup = a.group end
    if a.group_enabled ~= nil then group.enabled = a.group_enabled end
    if a.gem then
        check(not (a.gem==1 and (group.source or group.sourceItem or group.sourceNode))
            and a.gem>=1 and a.gem<=#group.gemList+1, "bad_gem")
        local gem = group.gemList[a.gem]
        if a.remove then
            check(gem and a.gem>1, "bad_gem")
            table.remove(group.gemList, a.gem)
        else
            if a.name then
                local found
                for _, data in pairs(b.data.gems) do
                    if data.name == a.name and data.grantedEffect and not data.grantedEffect.hideFromSideBar
                        and (not not data.grantedEffect.support)==(a.gem>1) then
                        check(not found, "ambiguous_gem")
                        found = data
                    end
                end
                check(found, "bad_gem")
                gem = {nameSpec=found.name,gemId=found.id,level=found.naturalMaxLevel or 1,
                    quality=0,enabled=true,enableGlobal1=true,enableGlobal2=true,count=1,
                    corrupted=false,corruptLevel=0}
                group.gemList[a.gem] = gem
            end
            check(gem, "bad_gem")
            if a.level then gem.level = a.level end
            if a.quality then gem.quality = a.quality end
            if a.enabled ~= nil then gem.enabled = a.enabled end
            tab:ProcessSocketGroup(group)
            check(gem.gemData and not gem.errMsg and (not a.level or gem.level==a.level), "bad_gem")
        end
    end
    tab:SetDisplayGroup(group)
end

local toggles = {bannerPlanted=true, conditionEnemyShocked=true, conditionEnemyElectrocuted=true,
    usePowerCharges=true, useFrenzyCharges=true, useEnduranceCharges=true, conditionEnemyRareOrUnique=true}
local counts = {enemyLevel=85, conditionShockEffect=100, multiplierRage=999,
    overridePowerCharges=99, overrideFrenzyCharges=99, overrideEnduranceCharges=99}
local bosses = {None=true,Boss=true,Pinnacle=true,Uber=true}
local function config(b, a)
    local c = b.configTab
    for key,v in pairs(a.values) do
        check((toggles[key] and type(v)=="boolean") or (key=="enemyIsBoss" and bosses[v])
            or (counts[key] and type(v)=="number" and v%1==0 and v<=(counts[key]) and
                v>=(key=="enemyLevel" and 1 or 0)), "bad_config")
        c.input[key] = v
    end
    c:UpdateControls()
    c:BuildModList()
end

local actions = {tree=treeChange, equip=equip, skill=skill, config=config, sets=switchSets}
local function apply(b, q)
    if q.mode=="preview" then copySets(b, q.title) end
    check(type(q.changes)=="table" and #q.changes<=64 and (#q.changes>0 or q.mode=="preview"), "bad_changes")
    for _, a in ipairs(q.changes) do
        -- A single history record captures the active spec, so switching sets
        -- must be a separate transaction and cannot escape a preview.
        check(a.op~="sets" or (q.mode=="edit" and #q.changes==1), "bad_set")
        check(actions[a.op], "bad_changes")(b, a)
    end
    b:SyncLoadouts()
    b.modFlag, b.buildFlag = true, true
end

local function identity(b)
    return table.concat({tostring(b.itemsTab), b.buildName, tostring(b.dbFileName), b.outputRevision,
        b.treeTab.activeSpec,b.itemsTab.activeItemSetId,b.skillsTab.activeSkillSetId,b.configTab.activeConfigSetId,
        tostring(not not b.unsaved), tostring(b.spec.undo[1]), tostring(b.itemsTab.undo[1]),
        tostring(b.skillsTab.undo[1]),tostring(b.configTab.undo[1])}, "|")
end

local function searchNodes(b, q)
    local rows = {}
    local query = q.query:lower()
    for id,node in pairs(b.spec.nodes) do
        if node.dn and (tostring(id)==query or node.dn:lower():find(query,1,true)) then
            local path = {}
            if not node.alloc and node.path then
                for _, step in ipairs(b.spec:GetEffectiveAllocationPath(node) or {}) do
                    if not step.alloc then table.insert(path,step.id) end
                end
            end
            local slot = b.itemsTab.sockets[id]
            table.insert(rows,{id=id,name=node.dn,stats=node.sd,allocated=not not node.alloc,
                path=path,slot=slot and slot.slotName,kind=node.type})
        end
    end
    table.sort(rows,function(x,y) return x.id<y.id end)
    local total=#rows
    while #rows>40 do table.remove(rows) end
    return {nodes=rows,total=total,token=q.token}
end

offlineApply, offlineNodes = apply, searchNodes

local function snapshot(b, id)
    local data = heroSnapshot(b)
    if not data.hero then session = {} return data end
    local key = identity(b)
    if session.key ~= key then
        session = {key=key,token=id,undo={},redo={}}
    end
    local h = data.hero
    h.token,h.undo,h.redo,h.bridgeVersion = session.token,#session.undo,#session.redo,2
    h.hasFile = not not b.dbFileName
    if market then h.trade,h.tradeRun=market.status(b),market.lastRun() end
    if market then
        h.characterRefresh=market.refreshState()
        h.maxTradePages=10
        h.itemTrade=market.status(b,true)
    end
    return data
end

local function push(stack, state)
    table.insert(stack, state)
    if #stack>6 then table.remove(stack,1) end
end

local function run(app, b, q, id)
    if not q then return snapshot(b, id) end
    -- Standalone price queries have no access to the build or the gear queue's results.
    if market then
        if q.mode=="trade_items_status" then
            return {trade=market.status(b,true),league=b and b.importTab and b.importTab.lastLeague or nil}
        end
        if q.mode=="trade_items_start" then
            check(not (app.newMode or app.popups[1]), "busy")
            return market.start(b,q,true)
        end
        if q.mode=="trade_items_results" then return market.results(q.id,true) end
        if q.mode=="trade_items_collect" then return market.collect(q.id,true) end
    end
    check(b and b.spec and b.itemsTab, "no_build")
    check(not (app.newMode or app.popups[1] or b.buildFlag or b.actionOnSave), "busy")
    check(session.token and q.token==session.token and session.key==identity(b), "stale")
    if q.mode == "nodes" then return searchNodes(b,q) end
    if market then
        if q.mode=="character_refresh" then return market.refresh(b,id) end
        if q.mode=="character_match" then
            check(q.hash and q.hash==b.importTab.lastCharacterHash, "wrong_character")
            return {matched=true}
        end
        if q.mode=="trade_export" then return market.export(b) end
        if q.mode=="trade_start" then return market.start(b,q) end
        if q.mode=="trade_results" then return market.results(q.id) end
        if q.mode=="trade_collect" then return market.collect(q.id) end
    end
    if q.mode == "save" then
        -- Only Python can publish a file. The path never comes from the client.
        local xml = check(b:SaveDB("MCP"), "save_failed")
        session.export = {hash=common.sha1(xml),id=id}
        return {xml=xml, ticket=id, file=b.dbFileName, build=b.buildName}
    elseif q.mode == "saved" then
        check(session.export and q.ticket==session.export.id and b.dbFileName, "stale")
        check(common.sha1(b:SaveDB("MCP"))==session.export.hash, "stale")
        b:ResetModFlags()
        b.unsaved=false
        session={}
        return snapshot(b,id)
    elseif q.mode == "open" then
        check(not b.unsaved, "unsaved")
        check(type(q.name)=="string" and #q.name<=240 and not q.name:find('[\\/:*?"<>|%c]'), "bad_title")
        local dir = base .. "/Builds/"
        if q.external then
            dir = check(app.buildPath, "bad_build_folder"):gsub("\\", "/"):gsub("/+$", "") .. "/"
            check(common.sha1(dir:lower())==q.external, "bad_build_folder")
        end
        local file = dir .. q.name .. ".xml"
        local f = check(io.open(file,"rb"), "bad_file")
        local body = f:read("*a")
        f:close()
        check(common.sha1(body)==q.hash, "bad_file")
        b.abortSave = true
        app:SetMode("BUILD", file, q.name)
        session={}
        return {queued=true}
    elseif q.mode == "view" then
        b.viewMode = check(views[q.view] and q.view, "bad_view")
        session.token = id
        return snapshot(b,id)
    end
    check(q.mode=="preview" or q.mode=="edit" or q.mode=="undo" or q.mode=="redo", "bad_changes")
    local from, to
    if q.mode=="undo" or q.mode=="redo" then
        from = session[q.mode]
        to = session[q.mode=="undo" and "redo" or "undo"]
        check(#from>0, "no_history")
    end
    local before = capture(b)
    local ok, err = pcall(function()
        if from then restore(b,from[#from]) else apply(b,q) end
    end)
    if not ok then
        check(pcall(restore,b,before), "rollback_failed")
    end
    -- Wait for the next native frame to rebuild mainOutput before reporting.
    pending = {id=id, tab=b.itemsTab, before=before, from=from, to=to, failed=not ok, err=err}
end

local function finish(b, p)
    check(b and b.itemsTab==p.tab, "stale")
    if not p.failed then
        if p.from then
            table.remove(p.from)
            push(p.to,p.before)
        else
            push(session.undo,p.before)
            session.redo={}
        end
    end
    session.key,session.token,session.export=identity(b),p.id,nil
    if p.failed then error(p.err,0) end
    local result = snapshot(b,p.id)
    local old,added,removed = {},{},{}
    for _,id in ipairs(p.before.spec.hashList) do
        old[id]=true
        if not b.spec.allocNodes[id] then table.insert(removed,id) end
    end
    for id in pairs(b.spec.allocNodes) do if not old[id] then table.insert(added,id) end end
    table.sort(added)
    table.sort(removed)
    result.nodes={added=added,removed=removed}
    return result
end

local function respond(path, ok, data)
    if not ok then data={error=type(data)=="table" and data.code or "operation_failed"} end
    local encoded, body = pcall(json.encode,data)
    local out = assert(io.open(path .. ".tmp","wb"))
    local written = out:write(encoded and body or '{"error":"snapshot_failed"}')
    if out:close() and written then os.rename(path .. ".tmp",path .. ".json") end
end

-- SimpleGraphic skips OnFrame outside the foreground unless a coroutine
-- is suspended. Common.lua tracks coroutines weakly, so keep our worker
-- reachable from the frame hook. Restore the engine's idle delay only
-- in the background. Never activate a window or change input focus.
local function backgroundWorker()
    local ffi = require("ffi")
    ffi.cdef[[
        void * __stdcall GetActiveWindow(void);
        void * __stdcall GetForegroundWindow(void);
        void __stdcall Sleep(unsigned long ms);
    ]]
    local user = ffi.load("user32")
    local sleep = ffi.C.Sleep
    while true do
        local active = user.GetActiveWindow()
        if active == nil or active ~= user.GetForegroundWindow() then sleep(100) end
        coroutine.yield()
    end
end
local worker
heroPoll = function(app)
    if native and coroutine._list and worker ~= false then
        worker = worker or coroutine.create(backgroundWorker)
        if not coroutine.resume(worker) then
            worker = false
            mark("background_unavailable")
        end
    end
    if not lastState then mark("started") end
    if market then market.tick() end
    local b = app.mode=="BUILD" and app.modes.BUILD
    if pending then
        local p = pending
        pending=nil
        respond(root .. p.id, pcall(finish,b,p))
        return
    end
    local now = GetTime()
    if now < nextPoll and nextPoll-now<=200 then return end
    nextPoll=now+200
    local f = io.open(root.."read","rb")
    if not f then return end
    local ticket = f:read(131073) or ""
    f:close()
    local id, expiry, command = ticket:match("^(%x+):(%d+)(.*)$")
    if not id or #id~=32 or #ticket>131072 then return mark("invalid_ticket") end
    if tonumber(expiry)<os.time() then return mark("expired_ticket") end
    if not os.remove(root.."read") then return mark("claim_failed") end
    mark("active")
    local ok, data = pcall(function()
        local q
        if command~="" then
            q = json.decode(command)
            check(type(q)=="table", "bad_changes")
        end
        return run(app,b,q,id)
    end)
    if not pending then respond(root..id,ok,data) end
end
end
