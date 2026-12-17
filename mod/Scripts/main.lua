-- JJKNetLab 0.2.0. Experimental UE4SS mod; not a replacement server.
-- Uses reflected properties only, with no hard-coded addresses or packet changes.
local settings = require("settings")
local policy = require("policy")
local syncExperiment = require("sync_experiment")
local diagnostics = require("diagnostics")
local dirty = true
local hooks = {}
local hookAttempts = 0
local objects = {}
local nextId = 0
local lastEvent = {}
local warnings = {}

local function log(message)
    print("[JJKNetLab] " .. os.date("!%Y-%m-%dT%H:%M:%SZ") .. " " .. message .. "\n")
end

local function valid(obj)
    local ok, result = pcall(function() return obj and obj:IsValid() end)
    return ok and result == true
end

local function read(obj, key)
    local ok, result = pcall(function() return obj[key] end)
    if ok then return result end
    return nil
end

local function unwrap(param)
    local ok, result = pcall(function() return param:get() end)
    if ok then return result end
    return nil
end

local function event(name, detail)
    local now = os.time()
    -- Sync-wait calls may repeat every frame. Bound the logging cost.
    if lastEvent[name] == nil or now - lastEvent[name] >= 2 then
        log("event=" .. name .. (detail and (" " .. detail) or ""))
        diagnostics.event(name, detail)
        lastEvent[name] = now
    end
    dirty = true
end

local function warning(key, message)
    if not warnings[key] then warnings[key] = true; log(message) end
end

local function record(obj, kind)
    if not valid(obj) then return nil end
    local ok, address = pcall(function() return obj:GetAddress() end)
    if not ok then return nil end
    local nameOk, name = pcall(function() return obj:GetFullName() end)
    if not nameOk or name:find("Default__", 1, true) then return nil end
    local key = tostring(address)
    local rec = objects[key]
    if rec and rec.name == name then return rec end
    nextId = nextId + 1
    rec = {object = obj, name = name, kind = kind, id = nextId, seen = {}}
    objects[key] = rec
    -- Never emit the full object name, player IDs, addresses or packet payloads.
    log("object=" .. rec.id .. " kind=" .. kind .. " discovered")
    return rec
end

local function timeout(rec, property, allowWrite)
    local current = read(rec.object, property)
    if type(current) ~= "number" then
        warning(rec.kind .. property, "unavailable_property=" .. property .. " kind=" .. rec.kind)
        return
    end
    local target = policy.target(current, allowWrite == false and "Observe" or settings.Mode, settings.GraceSeconds)
    if target then
        local ok = pcall(function() rec.object[property] = target end)
        local after = read(rec.object, property)
        if ok and after == target then
            log("object=" .. rec.id .. " changed=" .. property .. " from=" .. current .. " to=" .. target)
            current = after
        else
            warning(rec.kind .. property .. "write", "write_failed=" .. property .. " kind=" .. rec.kind)
        end
    end
    if rec.seen[property] ~= current then
        log("object=" .. rec.id .. " property=" .. property .. " value=" .. tostring(current))
        rec.seen[property] = current
    end
end

local function discover()
    for _, spec in ipairs({{"NetDriver", "driver"}, {"OnlineBeacon", "beacon"}}) do
        local ok, found = pcall(FindAllOf, spec[1])
        if ok and found then
            for _, obj in ipairs(found) do record(obj, spec[2]) end
        elseif not ok then
            warning(spec[1], "discovery_failed=" .. spec[1])
        end
    end
end

local function connectionSample(rec, connection, state)
    if not valid(connection) then return end
    local value = read(connection, "LastReceiveTime")
    if type(value) ~= "number" then
        warning("LastReceiveTime", "unavailable_property=LastReceiveTime")
        return
    end
    local now = os.time()
    local ok, address = pcall(function() return connection:GetAddress() end)
    if not ok then return end
    if rec.receiveConnection ~= address then
        rec.receiveConnection = address
        rec.receiveValue = nil
        rec.receiveSince = nil
        rec.receiveBucket = 0
    end
    if rec.receiveValue ~= value then
        if rec.receiveSince and now - rec.receiveSince >= 6 then
            log("object=" .. rec.id .. " receive_counter_resumed after_seconds=" .. (now - rec.receiveSince))
        end
        rec.receiveValue = value
        rec.receiveSince = now
        rec.receiveBucket = 0
    end
    local age = math.max(0, now - rec.receiveSince)
    local bucket = age >= 45 and 45 or age >= 30 and 30 or age >= 15 and 15 or age >= 6 and 6 or 0
    if bucket > rec.receiveBucket then
        log("object=" .. rec.id .. " receive_counter_unchanged_seconds=" .. age .. " beacon_state=" .. tostring(state))
        rec.receiveBucket = bucket
    end
    if rec.seen.state ~= state then
        log("object=" .. rec.id .. " receive_counter_age_at_state_change=" .. age)
    end
end

local function sample()
    -- Follow the game's beacon-to-driver relationship. Driver instance names can
    -- differ from the generic Unreal names; observe all, only modify linked ones.
    local linked = {}
    for _, rec in pairs(objects) do
        if rec.kind == "beacon" and valid(rec.object) then
            local driver = read(rec.object, "NetDriver")
            if valid(driver) then
                local ok, address = pcall(function() return driver:GetAddress() end)
                if ok then linked[tostring(address)] = true end
            end
        end
    end
    for key, rec in pairs(objects) do
        if not valid(rec.object) then
            local age = rec.receiveSince and math.max(0, os.time() - rec.receiveSince) or "unknown"
            log("object=" .. rec.id .. " removed receive_counter_age=" .. tostring(age))
            objects[key] = nil
        elseif rec.kind == "driver" then
            local nameObj = read(rec.object, "NetDriverName")
            local ok, driverName = pcall(function() return nameObj:ToString() end)
            local label = ok and tostring(driverName):gsub("[^%w_]", "_"):sub(1,80) or "unavailable"
            if rec.seen.driverName ~= label then
                log("object=" .. rec.id .. " driver_name=" .. label .. " linked_to_beacon=" .. tostring(linked[key] == true))
                rec.seen.driverName = label
            end
            local allowWrite = linked[key] == true or (ok and (driverName == "BeaconNetDriver" or driverName == "GameNetDriver"))
            timeout(rec, "ConnectionTimeout", allowWrite)
            timeout(rec, "InitialConnectTimeout", allowWrite)
        else
            timeout(rec, "BeaconConnectionTimeout")
            timeout(rec, "BeaconConnectionInitialTimeout")
            local state = read(rec.object, "ConnectionState")
            connectionSample(rec, read(rec.object, "BeaconConnection"), state)
            if type(state) == "number" and rec.seen.state ~= state then
                log("object=" .. rec.id .. " beacon_state=" .. state)
                rec.seen.state = state
            end
        end
    end
end

local hookSpecs = {
    {"/Script/Engine.GameInstance:HandleNetworkError", function(_, failure, isServer)
        event("network_error", "type=" .. policy.failure(unwrap(failure)) .. " is_server=" .. tostring(unwrap(isServer)))
    end},
    {"/Script/Abrams.GameOnlineBeaconClient:ClientOtherClientDisconnected", function(_, index)
        event("peer_disconnected", "slot=" .. tostring(unwrap(index)))
    end},
    {"/Script/Abrams.GameOnlineBeaconClient:ClientConnectedMessage", function(_, packet)
        local value = unwrap(packet)
        local ok, code = pcall(function() return value.StatusCode end)
        event("connected_message", "status_code=" .. (ok and tostring(code) or "unavailable"))
    end},
}

for _, method in ipairs({"ClientReceiveSyncWait", "ServerSendSyncWait", "ClientResumeSyncInput", "ServerSendRequestResumeSyncInput"}) do
    local eventName = method
    hookSpecs[#hookSpecs + 1] = {"/Script/Abrams.GameOnlineBeaconClient:" .. method, function()
        event(eventName)
    end}
end

local function installHooks()
    hookAttempts = hookAttempts + 1
    for _, spec in ipairs(hookSpecs) do
        if not hooks[spec[1]] then
            local ok, pre, post = pcall(RegisterHook, spec[1], spec[2])
            if ok and type(pre) == "number" and type(post) == "number" then
                hooks[spec[1]] = {pre, post}
                log("hook_ready=" .. spec[1])
            elseif hookAttempts == 12 then
                log("hook_unavailable=" .. spec[1])
            end
        end
    end
end

log("version=0.2.0 mode=" .. tostring(settings.Mode) .. " grace_seconds=" .. tostring(settings.GraceSeconds))
log("experimental=true disconnect_cause_and_multiplayer_effect_not_yet_validated")
diagnostics.start(log)

for _, class in ipairs({"/Script/Engine.NetDriver", "/Script/OnlineSubsystemUtils.OnlineBeacon"}) do
    local ok = pcall(NotifyOnNewObject, class, function() dirty = true end)
    if not ok then log("construction_notification_unavailable=" .. class) end
end

-- At most one pending game-thread job. Never inspect or change Unreal objects on
-- the timer thread, and never queue an unbounded backlog while the game is paused.
local pending = false
local ticks = 0
local interval = diagnostics.enabled and 500 or 2000
local multiplier = diagnostics.enabled and 4 or 1
LoopAsync(interval, function()
    if pending then return false end
    pending = true
    local queued = pcall(ExecuteInGameThread, function()
        local ok = pcall(function()
            ticks = ticks + 1
            if ticks == 1 or ticks % (5 * multiplier) == 0 then syncExperiment.tick(log) end
            if hookAttempts < 12 and (ticks == 1 or ticks % (5 * multiplier) == 0) then installHooks() end
            if dirty or ticks % (30 * multiplier) == 0 then dirty = false; discover() end
            sample()
            local diagnosed = pcall(diagnostics.tick, objects)
            if not diagnosed then warning("diagnostics", "diagnostics_sample_failed=true") end
            if ticks % (30 * multiplier) == 0 then
                local count, ready = 0, 0
                for _ in pairs(objects) do count = count + 1 end
                for _ in pairs(hooks) do ready = ready + 1 end
                log("heartbeat objects=" .. count .. " hooks=" .. ready)
            end
        end)
        if not ok then warning("tick", "sample_failed=true") end
        pending = false
    end)
    if not queued then pending = false; warning("queue", "game_thread_queue_failed=true") end
    return false
end)
