-- Optional read-only diagnostics. Never returns a hook override or changes packets.
local M = {}
local config = require("diagnostics_settings")
M.enabled = config.Enabled == true
local logger, seq, nextId, attempts = nil, 0, 0, 0
local ids, connections, traffic, hooks, warned = {}, {}, {}, {}, {}
local lastClock, lastFrames, lastPhase, lastDisconnect, lastFlush = nil, nil, nil, nil, -1
local lastPollWall, frameWindowWall = nil, nil
local instance, statics, system = nil, nil, nil

local function get(obj, key)
    local ok, value = pcall(function() return obj[key] end)
    if ok then return value end
end
local function valid(obj)
    local ok, value = pcall(function() return obj and obj:IsValid() end)
    return ok and value == true
end
local function unwrap(value)
    local ok, result = pcall(function() return value:get() end)
    if ok then return result end
    return value
end
local function number(value)
    if type(value) == "number" and value == value and math.abs(value) < 1e15 then return value end
end
local function token(value)
    if value == nil then return "unknown" end
    return tostring(value):gsub("[^%w_./:-]", "_"):sub(1,96)
end
local function id(obj)
    if not valid(obj) then return 0 end
    local ok, address = pcall(function() return obj:GetAddress() end)
    if not ok then return 0 end
    local key = tostring(address)
    if not ids[key] then
        nextId = nextId + 1
        if nextId > 4096 then return 0 end
        ids[key] = nextId
    end
    return ids[key]
end
local function clock()
    if valid(instance) and valid(statics) then
        local ok, value = pcall(function() return statics:GetRealTimeSeconds(instance) end)
        if ok then return number(value) end
    end
end
local function emit(kind, fields)
    if not M.enabled or not logger then return end
    seq = seq + 1
    local now = clock()
    local parts = {"diag=" .. kind, "seq=" .. seq, "world_s=" .. (now and string.format("%.3f",now) or "unknown")}
    local keys = {}
    for key in pairs(fields or {}) do keys[#keys+1] = key end
    table.sort(keys)
    for _,key in ipairs(keys) do parts[#parts+1] = key .. "=" .. token(fields[key]) end
    logger(table.concat(parts," "))
end
local function unavailable(feature)
    if not warned[feature] then warned[feature] = true; emit("unavailable",{feature=feature}) end
end
local function arrayCount(array)
    local ok, size = pcall(function() return #array end)
    if ok and number(size) and size >= 0 and size <= 4096 then return size end
end
local function className(obj)
    if not valid(obj) then return "none" end
    local ok, name = pcall(function() return obj:GetClass():GetFName():ToString() end)
    return ok and token(name) or "unknown"
end

function M.event(name, detail)
    if not M.enabled then return end
    -- Existing events contain only our enum/status/slot labels, never chat/IDs.
    emit("event", {name=name, detail=detail or "none"})
end

local function rpc(name, context, parameter, kind)
    local objectId = id(unwrap(context))
    if objectId == 0 then unavailable("rpc_context"); return end
    local key = name .. ":" .. objectId
    local bucket = traffic[key]
    if not bucket then
        local count = 0; for _ in pairs(traffic) do count=count+1 end
        if count >= 128 then unavailable("traffic_capacity"); return end
        bucket = {name=name, object=objectId, count=0, regressions=0}
        traffic[key] = bucket
    end
    bucket.count = bucket.count + 1
    bucket.lastSeen = os.time()
    local value, frame = unwrap(parameter), nil
    if kind == "receive" then
        local header = get(value,"Header")
        frame = number(get(header,"FrameNumber"))
        bucket.ping = number(get(header,"Ping"))
        bucket.delay = number(get(header,"NextInputDelayCount"))
    elseif kind == "ack" then
        frame = number(value)
    else
        local size = arrayCount(value)
        bucket.batch_size = size
        -- Read only the last frame number, never input/debug payloads or IDs.
        if size and size > 0 then frame = number(get(unwrap(get(value,size)),"FrameNumber")) end
    end
    if frame then
        if bucket.frame and frame < bucket.frame then bucket.regressions = bucket.regressions + 1 end
        if frame ~= bucket.frame then bucket.lastAdvance = os.time() end
        bucket.frame = frame
    else unavailable("frame_" .. name) end
end

local function reasonCategory(parameter)
    local value = unwrap(parameter)
    local ok, text = pcall(function() return type(value)=="string" and value or value:ToString() end)
    if not ok or type(text)~="string" then return "unavailable" end
    text = text:lower()
    for _,item in ipairs({{"checksum","checksum"},{"out.of.sync","out_of_sync"},{"desync","desync"},
        {"timed? ?out","timeout"},{"timeout","timeout"},{"connection","connection"},
        {"kick","kicked"},{"host","host"},{"network","network"}}) do
        if text:find(item[1]) then return item[2] end
    end
    return "other_redacted"
end

local function installHooks()
    attempts = attempts + 1
    local specs = {}
    for _,spec in ipairs({{"ClientReliableReceiveInput","receive"},{"ClientUnreliableReceiveInput","receive"},
        {"ClientReliableSendedInput","ack"},{"ClientUnreliableSendedInput","ack"},
        {"ServerReliableSendInput","send"},{"ServerUnreliableSendInput","send"}}) do
        local name, kind = spec[1], spec[2]
        specs[#specs+1] = {"/Script/Abrams.GameOnlineBeaconClient:" .. name,
            function(context,param) rpc(name,context,param,kind) end}
    end
    specs[#specs+1] = {"/Script/Engine.GameInstance:HandleTravelError",function(_,reason)
        emit("travel_error",{code=number(unwrap(reason))})
    end}
    for _,name in ipairs({"ClientReturnToMainMenu","ClientReturnToMainMenuWithTextReason"}) do
        specs[#specs+1] = {"/Script/Engine.PlayerController:" .. name,function(_,reason)
            emit("return_to_menu",{category=reasonCategory(reason)})
        end}
    end
    specs[#specs+1] = {"/Script/Engine.Actor:ReceiveEndPlay",function(context,reason)
        local actor = unwrap(context)
        local ok, isBeacon = pcall(function() return actor:IsA("/Script/OnlineSubsystemUtils.OnlineBeacon") end)
        if ok and isBeacon then emit("beacon_endplay",{object=id(actor),reason=number(unwrap(reason))}) end
    end}
    for _,name in ipairs({"ClientReceiveRequestReturnVisualLobby","ClientReceiveRestartVisualLobby",
        "ServerSendRestartVisualLobby","ClientReceiveDisagreeBattle"}) do
        local eventName = name
        specs[#specs+1] = {"/Script/Abrams.GameOnlineBeaconClient:" .. name,function(context)
            emit("session_control",{name=eventName,object=id(unwrap(context))})
        end}
    end
    for _,spec in ipairs(specs) do
        local path, callback = spec[1], spec[2]
        if not hooks[path] then
            local ok, pre, post = pcall(RegisterHook,path,function(...)
                local worked = pcall(callback,...)
                if not worked then unavailable("callback_" .. path:match(":(.+)$")) end
                -- No return: preserve original function behavior.
            end)
            if ok and type(pre)=="number" and type(post)=="number" then
                hooks[path] = {pre,post}; emit("hook_ready",{name=path:match(":(.+)$")})
            elseif attempts == 12 then unavailable("hook_" .. path:match(":(.+)$")) end
        end
    end
end

function M.start(log)
    logger = log
    if M.enabled then emit("start",{schema=1,run=config.Run,player=config.Player,role=config.Role,sample_ms=500}) end
end

local function sampleConnection(obj, driverId, role, seen)
    local objectId = id(obj)
    if objectId == 0 then return end
    seen[objectId] = true
    local entry = connections[objectId]
    local now = os.time()
    local value = number(get(obj,"LastReceiveTime"))
    if not entry then
        entry = {driver=driverId,role=role,since=now,bucket=0}
        connections[objectId] = entry
        emit("connection",{object=objectId,driver=driverId,role=role})
    end
    if value and entry.value ~= value then
        if entry.value and now-entry.since >= 6 then emit("receive_resumed",{object=objectId,gap_s=now-entry.since}) end
        entry.value, entry.since, entry.bucket = value,now,0
    end
    entry.available = value ~= nil
    if not value then unavailable("LastReceiveTime"); return end
    local age = now-entry.since
    local bucket = age>=45 and 45 or age>=15 and 15 or age>=6 and 6 or 0
    if bucket > entry.bucket then entry.bucket=bucket; emit("receive_stall",{object=objectId,age_s=age}) end
end

function M.tick(records)
    if not M.enabled then return end
    if not valid(instance) then instance=FindFirstOf("AbramsGameInstance") end
    if not valid(statics) then statics=StaticFindObject("/Script/Engine.Default__GameplayStatics") end
    if not valid(system) then system=StaticFindObject("/Script/Engine.Default__KismetSystemLibrary") end
    if attempts<12 then installHooks() end
    local seen = {}
    for _,record in pairs(records or {}) do
        if record.kind=="driver" and valid(record.object) then
            local driverId = id(record.object)
            sampleConnection(get(record.object,"ServerConnection"),driverId,"server",seen)
            local clients=get(record.object,"ClientConnections")
            local count=arrayCount(clients)
            if count then
                for i=1,math.min(count,32) do sampleConnection(unwrap(get(clients,i)),driverId,"client",seen) end
                if count>32 then unavailable("client_limit") end
            else unavailable("ClientConnections") end
        elseif record.kind=="beacon" and valid(record.object) then
            sampleConnection(get(record.object,"BeaconConnection"),id(get(record.object,"NetDriver")),"beacon",seen)
        end
    end
    for objectId,entry in pairs(connections) do
        if not seen[objectId] then
            emit("connection_removed",{object=objectId,driver=entry.driver,role=entry.role,
                receive_age_s=entry.available and os.time()-entry.since or "unknown"})
            connections[objectId]=nil
        end
    end
    local now = clock()
    local frames
    if valid(system) then
        local ok,value=pcall(function() return system:GetFrameCount() end)
        if ok then frames=number(value) end
    end
    if not now then unavailable("world_clock") end
    if not frames then unavailable("engine_frame_count") end
    if lastClock and now and now<lastClock then emit("world_clock_reset",{}) end
    lastClock=now
    local wall=os.time()
    if lastPollWall and wall<lastPollWall then
        emit("wall_clock_adjustment",{}); frameWindowWall=nil; lastFrames=nil
    elseif lastPollWall and wall-lastPollWall>2 then
        emit("sampling_gap",{seconds=wall-lastPollWall,clock="utc_coarse"})
    end
    lastPollWall=wall
    -- Emit aggregate traffic/performance once per UTC second; no per-packet writes.
    if os.time()~=lastFlush then
        lastFlush=os.time()
        if frames then
            emit("frame_clock",{engine_frames=frames,clock="utc_coarse"})
            if not frameWindowWall or not lastFrames or frames<lastFrames then
                frameWindowWall,lastFrames=wall,frames
            elseif wall-frameWindowWall>=5 then
                -- World time can stop/reset during loads. Use wall time over >=5s;
                -- resolution is 1s, explicitly reported rather than pretending sub-ms FPS.
                emit("performance",{interval_s=wall-frameWindowWall,clock="utc_coarse",resolution_s=1,
                    engine_fps=string.format("%.1f",(frames-lastFrames)/(wall-frameWindowWall))})
                frameWindowWall,lastFrames=wall,frames
            end
        end
        for key,entry in pairs(traffic) do
            if os.time()-entry.lastSeen>120 then traffic[key]=nil
            else
                emit("input",{object=entry.object,rpc=entry.name,calls=entry.count,frame=entry.frame or "unknown",
                    frame_age_s=entry.lastAdvance and os.time()-entry.lastAdvance or "unknown",
                    idle_s=os.time()-entry.lastSeen,regressions=entry.regressions,ping=entry.ping,delay=entry.delay,batch=entry.batch_size})
                entry.count,entry.regressions=0,0
            end
        end
        if valid(instance) then
            local phase = className(get(get(instance,"GamePhaseManager"),"ActiveGamePhase"))
            if phase~=lastPhase then lastPhase=phase; emit("phase",{class=phase}) end
        end
        local session=FindFirstOf("OnlineSessionClient")
        if valid(session) then
            local handling=get(session,"bHandlingDisconnect")
            if type(handling)=="boolean" and handling~=lastDisconnect then
                lastDisconnect=handling; emit("session_disconnect",{handling=handling})
            end
        end
    end
end
return M
