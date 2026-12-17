local M = {}

function M.target(current, mode, seconds)
    if mode ~= "Grace" then return nil, "observe" end
    if type(seconds) ~= "number" or seconds ~= seconds or seconds < 30 or seconds > 120 then
        return nil, "invalid_target"
    end
    if type(current) ~= "number" or current ~= current or current == math.huge or current == -math.huge then
        return nil, "not_finite"
    end
    -- Zero/negative can mean disabled: never reinterpret it or shorten a timeout.
    if current <= 0 then return nil, "disabled_or_unknown" end
    if current >= seconds then return nil, "already_longer" end
    return seconds, "raise"
end

M.failures = {
    [0] = "NetDriverAlreadyExists", "NetDriverCreateFailure", "NetDriverListenFailure",
    "ConnectionLost", "ConnectionTimeout", "FailureReceived", "OutdatedClient",
    "OutdatedServer", "PendingConnectionFailure", "NetGuidMismatch", "NetChecksumMismatch",
}

function M.failure(value)
    return M.failures[value] or ("Unknown(" .. tostring(value) .. ")")
end

return M
