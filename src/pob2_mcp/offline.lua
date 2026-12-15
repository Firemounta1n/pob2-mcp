-- Reconstruct each candidate from the same XML. Never poll a live bridge here.
local function evaluate(changes)
    app.main:SetMode("BUILD", false, request.name, request.xml)
    frame()
    local b = app.main.modes.BUILD
    if app.main.mode ~= "BUILD" or app.main.popups[1] or not b.spec then
        return {error="unsupported_build"}
    end
    b.abortSave = true
    if request.market then return evaluateMarket(b,request.market) end
    if changes and #changes>0 then
        local ok, err = pcall(offlineApply, b, {mode="edit", changes=changes})
        if not ok then return {error=type(err)=="table" and err.code or "invalid_change"} end
        frame()
    end
    if request.query then return offlineNodes(b, request) end
    local result = heroSnapshot(b)
    if result.hero then result.hero.unsaved=nil end
    if request.export then result.xml=assert(b:SaveDB("MCP")) end
    return result
end

if request.variants then
    local rows = {}
    local function score(changes, index)
        local data = evaluate(changes)
        local value = data.stats and data.stats[request.metric]
        local row = {index=index}
        if type(value)=="number" then row.value=value
        else row.error=data.error or "unknown_metric" end
        table.insert(rows,row)
    end
    score({},0)
    for i,changes in ipairs(request.variants) do score(changes,i) end
    return json.encode({rows=rows, metric=request.metric})
end
return json.encode(evaluate(request.changes))
