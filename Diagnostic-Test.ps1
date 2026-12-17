[CmdletBinding()]
param(
    [string]$GameDir,
    [ValidatePattern('^[A-Za-z0-9_-]{1,32}$')][string]$RunId,
    [ValidateSet('P1','P2','P3','P4')][string]$Player,
    [ValidateSet('host','client')][string]$Role,
    [ValidateSet('baseline','flag')][string]$Condition,
    [switch]$MonitorOnly,
    [ValidateRange(0,7200)][int]$DurationSeconds = 0
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

function Ask-Choice([string]$Question, [string[]]$Allowed, [string]$Default) {
    while ($true) {
        $answer = (Read-Host "$Question [$Default]").Trim()
        if (-not $answer) { return $Default }
        if ($answer -in $Allowed) { return $answer }
        Write-Host ('Choose: ' + ($Allowed -join ', '))
    }
}

if (-not $RunId) {
    do {
        $RunId = (Read-Host 'Shared round name: all four use the same name, e.g. round1').Trim()
    } until ($RunId -match '^[A-Za-z0-9_-]{1,32}$')
}
if (-not $Player) { $Player = Ask-Choice 'Your unique player label P1/P2/P3/P4' @('P1','P2','P3','P4') 'P1' }
if (-not $Role) { $Role = Ask-Choice 'Are you the host or a client?' @('host','client') 'client' }
if (-not $Condition) { $Condition = Ask-Choice 'Test condition: baseline (flag OFF), or flag (ON)?' @('baseline','flag') 'baseline' }
$binaryDir = & "$PSScriptRoot\Manage.ps1" -Action Locate -GameDir $GameDir -Interactive
if (-not $MonitorOnly) {
    Write-Host 'Close Cursed Clash before continuing. This test keeps normal timeout settings.'
    $setup = @{Action='Setup';Mode='Observe';GameDir=$binaryDir;Diagnostics=$true;
               TestRun=$RunId;PlayerLabel=$Player;PlayerRole=$Role}
    if ($Condition -eq 'flag') { $setup.SyncErrorExperiment = $true }
    & "$PSScriptRoot\Manage.ps1" @setup
}
$workDir = Join-Path $PSScriptRoot ('work\capture-' + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $workDir -Force | Out-Null
$capturePath = Join-Path $workDir 'system-samples.jsonl'
$writer = New-Object IO.StreamWriter($capturePath, $false, (New-Object Text.UTF8Encoding $false))
$writer.AutoFlush = $true
$trial = [ordered]@{schema=1;run=$RunId;player=$Player;role=$Role;condition=$Condition;
    monitorOnly=[bool]$MonitorOnly;startedUtc=[DateTime]::UtcNow.ToString('o');
    clockFrequency=[Diagnostics.Stopwatch]::Frequency;markerUtc=$null;stopReason='unknown';
    frameRateLimit=$null;vSync=$null;interfaceStatsAvailable=$false}
$settingsPath = Join-Path $env:LOCALAPPDATA 'Jujutsu Kaisen CC\Saved\Config\Windows\GameUserSettings.ini'
if (Test-Path -LiteralPath $settingsPath) {
    $settings = [IO.File]::ReadAllText($settingsPath)
    foreach ($pair in @(@('FrameRateLimit','frameRateLimit'),@('bUseVSync','vSync'))) {
        $match = [regex]::Match($settings, '(?m)^' + $pair[0] + '=([A-Za-z0-9.]+)\s*$')
        if ($match.Success) { $trial[$pair[1]] = $match.Groups[1].Value }
    }
}
$clock = [Diagnostics.Stopwatch]::StartNew()
$game = $null
$previousCpu = $null
$previousTime = $null
$sample = 0
$markedAt = $null
$captureStarted = $null
$adapterStats = $null
Write-Host ''
Write-Host 'Start the game normally and play the agreed private match. Leave this window open.'
Write-Host 'After a network error: Alt+Tab here and press E. Capture ends 15 seconds later.'
Write-Host 'After a successful test: press Q here to finish and save. Closing the game also saves.'
Write-Host 'Reports contain numeric diagnostics, no player IDs, IPs, chat or packet payloads.'
try {
    while ($true) {
        if (-not $game) {
            foreach ($candidate in @(Get-Process -Name 'Jujutsu Kaisen CC' -ErrorAction SilentlyContinue)) {
                if ($candidate.Path -ieq (Join-Path $binaryDir 'Jujutsu Kaisen CC.exe')) { $game=$candidate; break }
            }
            if (-not $game) {
                if ($clock.Elapsed.TotalMinutes -ge 10) { $trial.stopReason='game_not_started'; break }
                Start-Sleep -Milliseconds 500
                continue
            }
            $captureStarted=$clock.Elapsed.TotalSeconds
            Write-Host 'Game detected. Recording this session.'
        }
        $game.Refresh()
        if ($game.HasExited) { $trial.stopReason='process_exit'; break }
        $now = $clock.Elapsed.TotalSeconds
        $sampleUtc = [DateTime]::UtcNow.ToString('o')
        $cpu = $game.TotalProcessorTime.TotalSeconds
        $cpuPercent = $null
        if ($null -ne $previousCpu -and $now -gt $previousTime) {
            $cpuPercent = [Math]::Round(100 * ($cpu-$previousCpu) / ($now-$previousTime) / [Environment]::ProcessorCount, 2)
        }
        $previousCpu=$cpu; $previousTime=$now
        if ($sample % 5 -eq 0) {
            try {
                $stats = @(Get-NetAdapterStatistics -ErrorAction Stop)
                $adapterStats = [ordered]@{}
                foreach ($field in @('ReceivedPacketErrors','OutboundPacketErrors','ReceivedDiscardedPackets','OutboundDiscardedPackets')) {
                    $adapterStats[$field] = ($stats | Measure-Object -Property $field -Sum).Sum
                }
                $trial.interfaceStatsAvailable=$true
            } catch { $adapterStats=$null }
        }
        $row = [ordered]@{utc=$sampleUtc;elapsed_s=[Math]::Round($now,3);
            cpu_percent=$cpuPercent;working_set_mb=[Math]::Round($game.WorkingSet64/1MB,1);
            responding=$game.Responding;interface_totals=$adapterStats}
        $writer.WriteLine(($row | ConvertTo-Json -Compress -Depth 5))
        $sample++
        if (-not [Console]::IsInputRedirected -and [Console]::KeyAvailable) {
            $key=[Console]::ReadKey($true).Key
            if ($key -eq 'E' -and $null -eq $markedAt) {
                $markedAt=$now; $trial.markerUtc=[DateTime]::UtcNow.ToString('o')
                Write-Host 'Error marked. Capturing another 15 seconds, then saving automatically.'
            }
            if ($key -eq 'Q') { $trial.stopReason='user_finished'; break }
        }
        if ($null -ne $markedAt -and $now-$markedAt -ge 15) { $trial.stopReason='error_marked'; break }
        if ($DurationSeconds -gt 0 -and $now-$captureStarted -ge $DurationSeconds) { $trial.stopReason='duration_limit'; break }
        if ($now-$captureStarted -ge 7200) { $trial.stopReason='two_hour_limit'; break }
        Start-Sleep -Milliseconds 1000
    }
} finally {
    $writer.Dispose()
    $trial.finishedUtc=[DateTime]::UtcNow.ToString('o')
    $output = @(& "$PSScriptRoot\Manage.ps1" -Action Collect -GameDir $binaryDir)
    $line = @($output | Where-Object { $_ -like 'Report saved: *' })
    if ($line.Count -eq 1) {
        $reportDir = $line[0].Substring('Report saved: '.Length)
        Copy-Item -LiteralPath $capturePath -Destination (Join-Path $reportDir 'system-samples.jsonl')
        [IO.File]::WriteAllText((Join-Path $reportDir 'trial.json'), ($trial | ConvertTo-Json -Depth 5), (New-Object Text.UTF8Encoding $false))
        $zipPath = Join-Path (Split-Path $reportDir) ($RunId + '-' + $Player + '-' + (Split-Path $reportDir -Leaf) + '.zip')
        Compress-Archive -LiteralPath $reportDir -DestinationPath $zipPath
        Write-Host ''
        Write-Host "SEND THIS ZIP: $zipPath"
    } else { Write-Host "Capture kept at $workDir. Run COLLECT-LOGS.cmd for game events." }
}
