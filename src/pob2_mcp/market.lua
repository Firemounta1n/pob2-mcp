-- Optional bridge to PoB's own Trader. No HTTP client or login data in the MCP process.
local market = {}
do
local json=require("dkjson")
local batch

-- Export only calculation sections. ItemsTab:Save normally reparses every live
-- item. Give it a proxy with separate rune display fields instead.
function market.export(b)
    local doc={elem="PathOfBuilding2"}
    for _,key in ipairs({"Build","Config","Party","Tree","Items","Skills","Calcs"}) do
        local node={elem=key}
        local saver=key=="Build" and b or b.savers[key]
        if key=="Items" then
            local tab=setmetatable({items={}}, {__index=saver})
            for id, item in pairs(saver.items) do
                local proxy=setmetatable({runeModLines={}}, {__index=item})
                for k,v in ipairs(item.runeModLines or {}) do
                    proxy.runeModLines[k]=copyTable(v,true)
                end
                function proxy:BuildAndParseRaw() self.raw=self:BuildRaw() end
                tab.items[id]=proxy
            end
            saver=tab
        end
        saver:Save(node)
        table.insert(doc,node)
    end
    return {xml=assert(common.xml.ComposeXML(doc))}
end

function market.status(b)
    if batch and batch.state=="pending" then return "busy" end
    if batch and batch.state=="complete" and not batch.collected then return "review_previous_run" end
    if not b.importTab.lastLeague or b.importTab.lastLeague=="" then return "missing_league" end
    if not (main.api and main.api.authToken) then return "login_required" end
    if b.itemsTab.tradeQuery.gearLinked then return "legacy_link_active" end
    return "ready"
end

function market.lastRun()
    return batch and batch.id
end

local function sameBuild(t)
    local b=main.mode=="BUILD" and main.modes.BUILD
    return b and b.itemsTab==t.tab and b.outputRevision==t.revision
        and b.importTab.lastLeague==t.league and not b.buildFlag
end

local function fail(t, reason)
    t.state,t.reason="failed",reason
    t.queue=nil
end

local function submit(t)
    local job=t.jobs[t.index]
    if not job then
        t.state,t.queue="complete",nil
        return
    end
    local index=t.index
    t.waiting=true
    t.queue:SearchWithQuery("poe2",t.league,job.body,function(items,err)
        if batch~=t or t.state~="pending" or t.index~=index then return end
        if not sameBuild(t) then return fail(t,"build_changed") end
        if err and not tostring(err):find("No Matching Results",1,true) then
            return fail(t,"trader_error")
        end
        local ok=pcall(function()
            local owner=t.tab.tradeQuery
            local rows={}
            for _,item in ipairs(owner:FilterToSafeItems(items or {},job.slot)) do
                local raw=item.item_string
                local amount=tonumber(item.amount)
                if type(raw)=="string" and #raw<=32768 and amount and amount>0
                    and amount<=t.limit and item.currency==t.currency then
                    table.insert(rows,{key=common.sha1(item.id or raw),price=amount,
                        currency=item.currency,raw=raw:gsub("\nUnique ID:[^\n]*","")})
                end
            end
            table.insert(t.results,{slot=job.slot,rows=rows,receivedAt=os.time()})
            t.index,t.waiting=index+1,false
        end)
        if not ok then fail(t,"invalid_result") end
    end)
end

function market.tick()
    local t=batch
    if not t or t.state~="pending" then return end
    if not sameBuild(t) then return fail(t,"build_changed") end
    if os.time()-t.started>150 then return fail(t,"timeout") end
    if t.tab.tradeQuery.gearLinked then return fail(t,"legacy_link_active") end
    if not t.authenticated then return end
    if not main.api.authToken then return fail(t,"login_required") end
    local ok=pcall(function()
        if not t.waiting then submit(t) end
        if t.queue then t.queue:ProcessQueue() end
    end)
    if not ok then fail(t,"queue_error") end
end

function market.results(id)
    if not batch or batch.id~=id then return {error="unknown_run"} end
    return {run_id=id,state=batch.state,reason=batch.reason,results=batch.results}
end

function market.start(b,q)
    if batch and batch.id==q.id then return market.results(q.id) end
    local status=market.status(b)
    if status~="ready" then return {error=status} end
    assert(type(q.id)=="string" and #q.id==24 and q.id:match("^%x+$"))
    assert(q.league==b.importTab.lastLeague and not q.league:find("[/%c\\]"))
    assert(q.limit>0 and q.limit<math.huge and #q.jobs>=1 and #q.jobs<=11)
    assert(q.currency=="divine" or q.currency=="chaos" or q.currency=="exalted")
    local seen={}
    for _,job in ipairs(q.jobs) do
        assert(not seen[job.slot] and b.itemsTab.slots[job.slot] and #job.body<=32000)
        seen[job.slot]=true
        local parsed=assert(json.decode(job.body))
        local query=parsed.query
        local price=query.filters.trade_filters.filters.price
        assert(price.max==q.limit and price.option==q.currency and query.status.option=="securable")
        assert(query.stats[1].type=="weight" and #query.stats[1].filters>0)
        assert(parsed.sort["statgroup.0"]=="desc")
    end
    -- Share PoB's rate limiter with the manual UI but keep the job queues separate.
    local queue=new("TradeQueryRequests"):TradeQueryRequests(b.itemsTab.tradeQuery.tradeQueryRequests.rateLimiter)
    queue.maxFetchPerSearch=20
    local t={id=q.id,tab=b.itemsTab,revision=b.outputRevision,league=q.league,limit=q.limit,
        currency=q.currency,queue=queue,jobs=q.jobs,index=1,started=os.time(),state="pending",results={}}
    batch=t
    local ok=pcall(function()
        main.api:ValidateAuth(function(valid,updated)
            if batch~=t or t.state~="pending" then return end
            if not valid then return fail(t,"login_required") end
            if updated then main.api:UpdateMain() end
            t.authenticated=true
        end)
    end)
    if not ok then fail(t,"auth_error") end
    return market.results(q.id)
end

function market.collect(id)
    if batch and batch.id==id and batch.state=="complete" then batch.collected=true end
    return {ok=true}
end
end
