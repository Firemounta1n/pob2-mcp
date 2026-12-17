-- Optional bridge to PoB's own Trader. No HTTP client or login data in the MCP process.
local market = {}
do
local json=require("dkjson")
local batch
local refresh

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
    market.refreshState()
    if refresh and refresh.state=="pending" then return "busy" end
    if batch and batch.state=="pending" then return "busy" end
    if batch and batch.state=="complete" and not batch.collected then return "review_previous_run" end
    if not b.importTab.lastLeague or b.importTab.lastLeague=="" then return "missing_league" end
    if not (main.api and main.api.authToken) then return "login_required" end
    if b.itemsTab.tradeQuery.gearLinked then return "legacy_link_active" end
    return "ready"
end

local function cached()
    local file=io.open("./poe_api_response.json","rb")
    if not file then return end
    local raw=file:read(16777217)
    file:close()
    if raw and #raw<=16777216 then return raw end
end

function market.refreshState()
    if refresh and refresh.state=="pending" and os.time()-refresh.started>90 then
        refresh.state="unconfirmed"
    end
    return refresh
end

-- This runs on the main frame stack. Only PoB performs the authenticated
-- request and writes its usual cache. Never import into the open build.
function market.refresh(b,id)
    local status=market.status(b)
    if status~="ready" then return {error=status} end
    local hash,league=b.importTab.lastCharacterHash,b.importTab.lastLeague
    if not hash then return {error="missing_character"} end
    local doc=json.decode(cached() or "{}")
    local name
    if type(doc)=="table" then
        for _,ch in ipairs(doc.characters or {doc.character}) do
            if ch.realm=="poe2" and ch.league==league and type(ch.name)=="string"
                and common.sha1(ch.name)==hash then name=ch.name end
        end
    end
    if not name or name:find("[/%c\\?#]") then return {error="wrong_character"} end
    local job={id=id,state="pending",started=os.time()}
    refresh=job
    local function finish(body,err)
        if refresh~=job or job.state~="pending" then return end
        job.state="failed"
        if err or type(body)~="string" or #body>16777216 then return end
        local data=json.decode(body)
        local ch=type(data)=="table" and data.character
        local raw=cached()
        if not (ch and ch.realm=="poe2" and ch.league==league and ch.name==name
                and ch.equipment and ch.passives and ch.skills and raw
                and raw:gsub("\r\n","\n")==body:gsub("\r\n","\n")) then return end
        local current=main.mode=="BUILD" and main.modes.BUILD
        if current~=b or current.importTab.lastCharacterHash~=hash then return end
        job.state="complete"
    end
    local ok=pcall(main.api.DownloadCharacter,main.api,"poe2",name,finish)
    if not ok then job.state="failed" end
    return job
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
    if os.time()-t.started>t.timeout then return fail(t,"timeout") end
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
        if job.custom then
            assert(parsed.sort.price=="asc" and query.stats[1].type=="and")
            assert(#query.stats[1].filters>0 and #query.stats[1].filters<=30)
        else
            assert(query.stats[1].type=="weight" and #query.stats[1].filters>0)
            assert(parsed.sort["statgroup.0"]=="desc")
        end
    end
    -- Share PoB's rate limiter with the manual UI but keep the job queues separate.
    local queue=new("TradeQueryRequests"):TradeQueryRequests(b.itemsTab.tradeQuery.tradeQueryRequests.rateLimiter)
    local pages=q.pages
    if pages==nil then pages=2 end
    assert(type(pages)=="number" and pages>=1 and pages<=10 and pages==math.floor(pages))
    queue.maxFetchPerSearch=10*pages
    local t={id=q.id,tab=b.itemsTab,revision=b.outputRevision,league=q.league,limit=q.limit,
        timeout=math.max(150,15*#q.jobs*(pages+1)),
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
