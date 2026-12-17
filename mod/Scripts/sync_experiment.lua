-- Explicit opt-in experiment for the inspected executable only.
-- Native setter target: AbramsGameInstance.GameDebugManager, NOT DebugParameter.
local M = {}
local config = require("sync_settings")
local phase, readyAt, managerAddress = "waiting", nil, nil
local lastWarning = nil

local function valid(obj)
    local ok, value = pcall(function() return obj and obj:IsValid() end)
    return ok and value == true
end

local function writeStatus(value, address)
    if not config.StatusPath then return end
    local file = io.open(config.StatusPath, "w")
    if not file then return end
    file:write(string.format('{"phase":"%s","manager_address":"%X"}\n', value, address or 0))
    file:close()
end

local function createManager(instance, log)
    local world = instance:GetWorld()
    if not valid(world) then return nil end
    local cls = StaticFindObject("/Script/Abrams.GameDebugManager")
    local statics = StaticFindObject("/Script/Engine.Default__GameplayStatics")
    if not valid(cls) or not valid(statics) then error("debug_actor_types_unavailable") end
    local transform = {
        Rotation = {X=0, Y=0, Z=0, W=1},
        Translation = {X=0, Y=0, Z=0},
        Scale3D = {X=1, Y=1, Z=1},
    }
    local actor = nil
    local ok, result = pcall(function()
        actor = statics:BeginDeferredActorSpawnFromClass(world, cls, transform, 1, nil)
        if not valid(actor) then error("debug_actor_spawn_failed") end
        if not actor:IsA("/Script/Abrams.GameDebugManager") then error("unexpected_manager_class") end
        actor:SetActorTickEnabled(false)
        actor:SetActorHiddenInGame(true)
        actor:SetActorEnableCollision(false)
        local finished = statics:FinishSpawningActor(actor, transform)
        if not valid(finished) then error("debug_actor_finish_failed") end
        actor:SetActorTickEnabled(false)
        actor:SetActorHiddenInGame(true)
        actor:SetActorEnableCollision(false)
        return actor
    end)
    if not ok then
        if valid(actor) then pcall(function() actor:K2_DestroyActor() end) end
        error(result)
    end
    instance.GameDebugManager = result
    log("sync_error_experiment=created_debug_manager tick=false collision=false hidden=true")
    return result
end

function M.tick(log)
    if config.Enabled ~= true then return end
    local ok, err = pcall(function()
        local instance = FindFirstOf("AbramsGameInstance")
        if not valid(instance) then return end
        local widget = StaticFindObject("/Script/Abrams.Default__DebugMenuWidget")
        if not valid(widget) then error("debug_widget_default_unavailable") end
        local manager = instance.GameDebugManager
        if not valid(manager) then
            if config.CreateIfMissing ~= true then return end
            manager = createManager(instance, log)
            if not valid(manager) then return end
        end
        if not manager:IsA("/Script/Abrams.GameDebugManager") then error("unexpected_manager_class") end
        local address = manager:GetAddress()
        if managerAddress ~= address then
            managerAddress, readyAt, phase = address, os.time(), "ready"
            writeStatus("ready", address)
            log("sync_error_experiment=ready native_setter_pending=true")
            return
        end
        if phase == "applied" or os.time() - readyAt < 20 then return end
        widget:OnSetDebugNetworkNoOutOfSyncError(true)
        phase = "applied"
        writeStatus("applied", address)
        log("sync_error_experiment=native_setter_called value=true readback_required=true")
    end)
    if not ok and lastWarning ~= tostring(err) then
        lastWarning = tostring(err)
        log("sync_error_experiment=call_failed")
        writeStatus("failed", managerAddress)
    end
end

return M
