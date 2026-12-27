-- Optional bridge to PoB's own Trader. No HTTP client or login data in the MCP process.
local market = {}
do
local json=require("dkjson")
local batch
local refresh
local itemLimiter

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

local function trader(b)
    return b and b.itemsTab and b.itemsTab.tradeQuery
end

function market.status(b,items)
    market.refreshState()
    if refresh and refresh.state=="pending" then return "busy" end
    if batch and batch.state=="pending" then return "busy" end
    if batch and batch.state=="complete" and not batch.collected then return "review_previous_run" end
    if not items and (not b.importTab.lastLeague or b.importTab.lastLeague=="") then return "missing_league" end
    if not (main.api and main.api.authToken) then return "login_required" end
    if trader(b) and trader(b).gearLinked then return "legacy_link_active" end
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
    if t.items then return true end
    local b=main.mode=="BUILD" and main.modes.BUILD
    return b and b.itemsTab==t.tab and b.outputRevision==t.revision
        and b.importTab.lastLeague==t.league and not b.buildFlag
end

-- PoB's equipment parser discards properties such as tablet uses. Keep its
-- search, fetch URLs, queue and rate limiter. Only decode this queue's item
-- fields, never listing messages, accounts, stash positions or session data.
local function listing(entry)
    local item=entry.item
    local price=entry.listing and entry.listing.price
    if not (item and price and item.typeLine and entry.id) then return {} end
    local lines={}
    local function add(s)
        if type(s)=="string" and s~="" then lines[#lines+1]=escapeGGGString(s) end
    end
    if item.rarity then add("Rarity: "..item.rarity) end
    add(item.name)
    add(item.typeLine)
    if item.ilvl then add("Item Level: "..item.ilvl) end
    for _,p in ipairs(item.properties or {}) do
        local line=p.name or ""
        for i,v in ipairs(p.values or {}) do
            local value=tostring(v[1] or "")
            local count
            line,count=line:gsub("{"..(i-1).."}",function() return value end)
            if count==0 then line=line..": "..value end
        end
        add(line)
    end
    for _,k in ipairs({"enchantMods","runeMods","implicitMods","explicitMods",
                      "fracturedMods","desecratedMods","craftedMods","pseudoMods"}) do
        for _,m in ipairs(item[k] or {}) do add(type(m)=="table" and m.description or m) end
    end
    if item.corrupted then add("Corrupted") end
    return {item_string=table.concat(lines,"\n"),id=entry.id,amount=price.amount,currency=price.currency,
        base=item.baseType or item.typeLine,name=item.name,rarity=item.rarity,ilvl=item.ilvl}
end

local function itemBlock(self,url,done)
    table.insert(self.requestQueue.fetch,{url=url,callback=function(body,err)
        if err then return done(nil,err) end
        local data=json.decode(body)
        if not data or type(data.result)~="table" then return done(nil,"invalid_fetch") end
        local rows={}
        for _,entry in ipairs(data.result) do
            local ok,row=pcall(listing,entry)
            rows[#rows+1]=ok and row or {}
        end
        -- FetchResults counts returned rows. Lost listings must not stall a batch.
        local ids=url:match("/fetch/([^?]+)")
        if ids then
            local _,commas=ids:gsub(",","")
            for i=#rows+1,commas+1 do rows[i]={} end
        end
        done(rows)
    end})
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
            local candidates=items or {}
            if not t.items then candidates=t.tab.tradeQuery:FilterToSafeItems(candidates,job.slot) end
            local rows={}
            for _,item in ipairs(candidates) do
                local raw=item.item_string
                local amount=tonumber(item.amount)
                if type(raw)=="string" and #raw<=32768 and amount and amount>0
                    and amount<=t.limit and item.currency==t.currency then
                    local row={key=common.sha1(item.id or raw),price=amount,
                        currency=item.currency,raw=raw:gsub("\nUnique ID:[^\n]*","")}
                    if t.items then
                        row.name,row.base,row.rarity,row.ilvl=item.name,item.base,item.rarity,item.ilvl
                    end
                    table.insert(rows,row)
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
    local owner=trader(main.mode=="BUILD" and main.modes.BUILD)
    if owner and owner.gearLinked then return fail(t,"legacy_link_active") end
    if not t.authenticated then return end
    if not main.api.authToken then return fail(t,"login_required") end
    local ok=pcall(function()
        if not t.waiting then submit(t) end
        if t.queue then t.queue:ProcessQueue() end
    end)
    if not ok then fail(t,"queue_error") end
end

function market.results(id,items)
    if not batch or batch.id~=id or batch.items~=items then return {error="unknown_run"} end
    return {run_id=id,state=batch.state,reason=batch.reason,results=batch.results}
end

function market.start(b,q,items)
    if batch and batch.id==q.id then return market.results(q.id,items) end
    local status=market.status(b,items)
    if status~="ready" then return {error=status} end
    assert(type(q.id)=="string" and #q.id==24 and q.id:match("^%x+$"))
    assert(type(q.league)=="string" and #q.league>0 and #q.league<=128 and not q.league:find("[/%c\\?#]"))
    if items then
        assert(#q.jobs==1 and q.league~="." and q.league~="..")
    else
        assert(q.league==b.importTab.lastLeague)
    end
    assert(q.limit>0 and q.limit<math.huge and #q.jobs>=1 and #q.jobs<=11)
    assert(q.currency=="divine" or q.currency=="chaos" or q.currency=="exalted")
    local seen={}
    for _,job in ipairs(q.jobs) do
        assert(#job.body<=32000)
        if items then
            assert(job.slot==nil)
        else
            assert(not seen[job.slot] and b.itemsTab.slots[job.slot])
            seen[job.slot]=true
        end
        local parsed=assert(json.decode(job.body))
        local query=parsed.query
        local price=query.filters.trade_filters.filters.price
        assert(price.max==q.limit and price.option==q.currency and query.status.option=="securable")
        if items then
            assert(parsed.sort.price=="asc" and #query.stats==1 and query.stats[1].type=="and")
            local count=#query.stats[1].filters
            assert(count<=30 and (count>0 or query.type or query.name or query.filters.type_filters.filters.category))
        elseif job.custom then
            assert(parsed.sort.price=="asc" and query.stats[1].type=="and")
            assert(#query.stats[1].filters>0 and #query.stats[1].filters<=30)
        else
            assert(query.stats[1].type=="weight" and #query.stats[1].filters>0)
            assert(parsed.sort["statgroup.0"]=="desc")
        end
    end
    -- Share PoB's rate limiter with the manual UI but keep the job queues separate.
    local owner=trader(b)
    local limiter=owner and owner.tradeQueryRequests.rateLimiter or itemLimiter
    local queue=new("TradeQueryRequests"):TradeQueryRequests(limiter)
    if items then
        itemLimiter=queue.rateLimiter
        queue.FetchResultBlock=itemBlock
    end
    local pages=q.pages
    if pages==nil then pages=2 end
    assert(type(pages)=="number" and pages>=1 and pages<=10 and pages==math.floor(pages))
    queue.maxFetchPerSearch=10*pages
    local t={id=q.id,items=items,tab=b and b.itemsTab,revision=b and b.outputRevision,league=q.league,limit=q.limit,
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
    return market.results(q.id,items)
end

function market.collect(id,items)
    if batch and batch.id==id and batch.items==items and batch.state=="complete" then batch.collected=true end
    return {ok=true}
end
end
