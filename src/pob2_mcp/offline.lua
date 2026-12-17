-- Reconstruct each candidate from the same XML. Never poll a live bridge here.
local function evaluate(changes)
    app.main:SetMode("BUILD", false, request.name, request.xml)
    frame()
    local b = app.main.modes.BUILD
    if app.main.mode ~= "BUILD" or app.main.popups[1] or not b.spec then
        return {error="unsupported_build"}
    end
    b.abortSave = true
    if request.character then
        -- Mirror ImportTab's JSON path. Passive-derived equipment permissions
        -- must be active before importing the off hand.
        local ch = request.character
        b.importTab:ImportPassiveTreeAndJewels(ch)
        if request.rewards and next(request.rewards) then
            -- Restore only recognized quest passives on the detached character.
            -- The stock importer has already handled any legacy quest_stats.
            local applied = {}
            for _,quest in ipairs(data.questRewards) do
                local value = request.rewards[quest.Info]
                if value and quest.useConfig then
                    local key = "quest"..quest.Description..quest.Area..quest.Info
                    if quest.Options then value = assert(quest.Options[value]) end
                    b.configTab.input[key] = value
                    applied[quest.Info] = true
                end
            end
            for key in pairs(request.rewards) do
                if not applied[key] then return {error="unsupported_quest_reward"} end
            end
            b.configTab:BuildModList()
            b.configTab:UpdateControls()
        end
        b.calcsTab:BuildOutput()
        b.importTab:ImportItemsAndSkills(ch)
        b.importTab.lastLeague = ch.league
        b.buildFlag = true
        frame()
        -- Use the group numbers of the serialized build, including item skills.
        local xml = assert(b:SaveDB("MCP"))
        app.main:SetMode("BUILD", false, request.name, xml)
        frame()
        b = app.main.modes.BUILD
        b.abortSave = true
        if request.group or request.skill then
            local selected
            for i, group in ipairs(b.skillsTab.socketGroupList) do
                local gem = group.gemList[1]
                if group.enabled and gem and (not request.group or request.group == i)
                    and (not request.skill or request.skill == gem.nameSpec) then
                    if selected then return {error="ambiguous_skill"} end
                    selected = i
                end
            end
            if not selected then return {error="inactive_skill"} end
            b.mainSocketGroup = selected
            b.buildFlag = true
            frame()
        end
    end
    if request.profiles then return evaluateProfiles(b,request.profiles) end
    if request.market then return evaluateMarket(b,request.market) end
    local stats = b.calcsTab.mainOutput
    local before = {ChaosInoculation=stats.ChaosInoculation,
        MissingChaosResist=stats.MissingChaosResist,ChaosResistTotal=stats.ChaosResistTotal}
    if changes and #changes>0 then
        local ok, err = pcall(offlineApply, b, {mode="edit", changes=changes})
        if not ok then return {error=type(err)=="table" and err.code or "invalid_change"} end
        frame()
    end
    if request.query then return offlineNodes(b, request) end
    local result = heroSnapshot(b)
    if changes and #changes>0 then result.before=before end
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
