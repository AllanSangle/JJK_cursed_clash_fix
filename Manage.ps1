[CmdletBinding()]
param(
    [ValidateSet('Locate','Setup','Install','Update','Mode','Collect','Remove')][string]$Action = 'Install',
    [ValidateSet('Observe','Grace')][string]$Mode = 'Observe',
    [string]$GameDir,
    [switch]$SyncErrorExperiment,
    [switch]$Interactive,
    [switch]$Diagnostics,
    [ValidatePattern('^[A-Za-z0-9_-]{1,32}$')][string]$TestRun = 'manual',
    [ValidateSet('P1','P2','P3','P4')][string]$PlayerLabel = 'P1',
    [ValidateSet('unknown','host','client')][string]$PlayerRole = 'unknown'
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$packageRoot = $PSScriptRoot
$runtimeHash = '251ad0d1381a241750e036f5918cbf2b5d7ec58ebc608cb2dd09d459d0c81e45'

function Write-Utf8([string]$Path, [string]$Content) {
    [IO.File]::WriteAllText($Path, $Content, (New-Object Text.UTF8Encoding $false))
}
function File-Hash([string]$Path) {
    $stream = [IO.File]::OpenRead($Path)
    $sha = [Security.Cryptography.SHA256]::Create()
    try { return ([BitConverter]::ToString($sha.ComputeHash($stream))).Replace('-','').ToLowerInvariant() }
    finally { $stream.Dispose(); $sha.Dispose() }
}
function Safe-Child([string]$Root, [string]$Relative) {
    $fullRoot = [IO.Path]::GetFullPath($Root).TrimEnd('\') + '\'
    $result = [IO.Path]::GetFullPath((Join-Path $fullRoot $Relative))
    if (-not $result.StartsWith($fullRoot, [StringComparison]::OrdinalIgnoreCase)) { throw 'Path leaves its intended directory.' }
    # Refuse junction/symlink traversal before writing, moving or removing files.
    $check = $result
    while ($check -and $check.Length -ge $fullRoot.TrimEnd('\').Length) {
        if (Test-Path -LiteralPath $check) {
            if ((Get-Item -LiteralPath $check -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) {
                throw "Refusing a reparse point: $check"
            }
        }
        $check = [IO.Path]::GetDirectoryName($check)
    }
    return $result
}
function Resolve-Game {
    if ($GameDir) {
        $root = (Resolve-Path -LiteralPath $GameDir).Path
        if (Test-Path -LiteralPath $root -PathType Leaf) {
            if ([IO.Path]::GetFileName($root) -ine 'Jujutsu Kaisen CC.exe') { throw 'Select the Cursed Clash executable or its game folder.' }
            $root = [IO.Path]::GetDirectoryName($root)
        }
        foreach ($relative in @('Jujutsu Kaisen CC.exe','Jujutsu Kaisen CC\Binaries\Win64\Jujutsu Kaisen CC.exe')) {
            $candidate = Safe-Child $root $relative
            if (Test-Path -LiteralPath $candidate -PathType Leaf) { return [IO.Path]::GetDirectoryName($candidate) }
        }
        throw 'GameDir must be the game installation root or its Binaries\Win64 folder.'
    }
    $steam = Get-ItemPropertyValue -LiteralPath 'HKCU:\Software\Valve\Steam' -Name SteamPath -ErrorAction SilentlyContinue
    if (-not $steam) { throw 'Steam was not found. Supply -GameDir with the game folder.' }
    $libraryFile = Join-Path $steam 'steamapps\libraryfolders.vdf'
    $libraries = @($steam)
    if (Test-Path -LiteralPath $libraryFile) {
        $vdf = [IO.File]::ReadAllText($libraryFile)
        $libraries += @([regex]::Matches($vdf, '"path"\s+"([^"]+)"') | ForEach-Object { $_.Groups[1].Value.Replace('\\','\') })
    }
    foreach ($library in ($libraries | Select-Object -Unique)) {
        $candidate = Join-Path $library 'steamapps\common\Jujutsu Kaisen CC\Jujutsu Kaisen CC\Binaries\Win64\Jujutsu Kaisen CC.exe'
        if (Test-Path -LiteralPath $candidate -PathType Leaf) { return [IO.Path]::GetDirectoryName($candidate) }
    }
    throw 'Cursed Clash was not found. Supply -GameDir with the game folder.'
}
function Assert-Closed([string]$Directory) {
    $exe = Join-Path $Directory 'Jujutsu Kaisen CC.exe'
    foreach ($process in @(Get-Process -Name 'Jujutsu Kaisen CC' -ErrorAction SilentlyContinue)) {
        try { $processPath = $process.Path } catch { throw 'Close Cursed Clash before changing the mod.' }
        if (-not $processPath -or $processPath -ieq $exe) { throw 'Close Cursed Clash before changing the mod. No files were changed.' }
    }
}
function Read-State([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path)) { throw 'No JJKNetLab installation record was found.' }
    $record = Get-Content -LiteralPath $Path -Raw | ConvertFrom-Json
    if ($record.product -ne 'JJKNetLab' -or $record.version -notin @('0.1.0','0.1.1','0.1.2','0.1.3','0.1.4','0.1.5','0.2.0')) { throw 'Unrecognized installation record.' }
    return $record
}
function Uses-SharedRuntime($Record) {
    return ($null -ne $Record.PSObject.Properties['runtimeOwnership'] -and $Record.runtimeOwnership -eq 'shared')
}
function Check-ExistingRuntime([string]$Directory) {
    # Recognize the actual binaries, not just a proxy DLL's filename.
    $known = @{
        'dwmapi.dll' = '21fafb3e49958e2b16721d57d5c1af3efcaaae6d91a430bb6124a67e80f5fb42'
        'ue4ss\UE4SS.dll' = '3843d81a8280096b0de3c750eebf15507e374c250dc551cbf07e7be7acc1e2ba'
    }
    $recognized = $false
    foreach ($relative in @('UE4SS.dll','UE4SS-settings.ini','override.txt')) {
        if (Test-Path -LiteralPath (Safe-Child $Directory $relative)) {
            throw "Existing $relative uses a different UE4SS layout. Preserving it; automatic reuse supports UE4SS v4.0.0 in the ue4ss folder."
        }
    }
    foreach ($relative in $known.Keys) {
        $path = Safe-Child $Directory $relative
        if (Test-Path -LiteralPath $path) {
            if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "Expected a file at $relative. No game files were changed." }
            $hash = File-Hash $path
            if ($hash -ne $known[$relative]) {
                throw "Existing $relative is not the supported UE4SS v4.0.0 binary (SHA256: $hash). This installer will not overwrite it. Share this error for compatibility review."
            }
            $recognized = $true
        }
    }
    $runtimeDir = Safe-Child $Directory 'ue4ss'
    if ((Test-Path -LiteralPath $runtimeDir) -and -not $recognized) {
        throw 'An existing ue4ss folder was found, but no supported UE4SS binary could be identified. Its contents were preserved.'
    }
    $settingsPath = Safe-Child $Directory 'ue4ss\UE4SS-settings.ini'
    if (Test-Path -LiteralPath $settingsPath) {
        $settings = [IO.File]::ReadAllText($settingsPath)
        foreach ($match in [regex]::Matches($settings, '(?im)^[ \t]*[+-]?ModsFolderPaths?[ \t]*=[ \t]*([^;\r\n#]*)')) {
            if ($match.Groups[1].Value.Trim().Trim('"')) {
                throw 'UE4SS uses custom mod directories. Settings were preserved; this installer currently supports its default ue4ss\Mods directory only.'
            }
        }
    }
    return $recognized
}
function Save-State($Record, [string]$Path) { Write-Utf8 $Path ($Record | ConvertTo-Json -Depth 8) }
function Set-Mode($Record, [string]$Directory, [string]$StatePath) {
    $relative = 'ue4ss\Mods\JJKNetLab\Scripts\settings.lua'
    $file = Safe-Child $Directory $relative
    $entry = @($Record.files | Where-Object { $_.path -eq $relative })
    if ($entry.Count -ne 1 -or -not (Test-Path -LiteralPath $file)) { throw 'Settings installation record is incomplete.' }
    if ((File-Hash $file) -ne $entry[0].sha256) { throw 'Settings were edited outside this installer. Preserve your edits before switching modes.' }
    Write-Utf8 $file "return { Mode = `"$Mode`", GraceSeconds = 60 }`n"
    $entry[0].sha256 = File-Hash $file
    $Record.mode = $Mode
    Save-State $Record $StatePath
    Write-Output "Mode set to $Mode. Start the game normally."
}

try { $binaryDir = Resolve-Game }
catch {
    if (-not $Interactive) { throw }
    Write-Host 'Cursed Clash could not be located automatically.'
    Write-Host 'In Steam: right-click the game > Manage > Browse local files.'
    Write-Host 'Paste that folder path below (or drag the game EXE here).'
    $GameDir = (Read-Host 'Game folder; press Enter to cancel').Trim().Trim('"')
    if (-not $GameDir) { throw 'Cancelled. No files were changed.' }
    $binaryDir = Resolve-Game
}
if ($Action -eq 'Locate') { Write-Output $binaryDir; return }
$statePath = Safe-Child $binaryDir 'JJKNetLab-install.json'
if ($Action -eq 'Setup') {
    $Action = if (Test-Path -LiteralPath $statePath) { 'Update' } else { 'Install' }
}
if ($Action -ne 'Collect') { Assert-Closed $binaryDir }
if ($SyncErrorExperiment) {
    $testedHash = 'd12ee78171007e841008a8de41d29148c3a29125fd9f488d64f895120b3b804d'
    if ((File-Hash (Join-Path $binaryDir 'Jujutsu Kaisen CC.exe')) -ne $testedHash) {
        throw 'NoOutOfSyncError experiment is restricted to the inspected game executable. No files were changed.'
    }
}
function Experiment-Settings {
    if (-not $SyncErrorExperiment) { return 'return { Enabled = false }' }
    $status = Safe-Child $binaryDir 'ue4ss\Mods\JJKNetLab\sync-experiment-status.json'
    if ($status.Contains(']==]')) { throw 'Unsupported characters in the installation path.' }
    return "return { Enabled = true, CreateIfMissing = true, StatusPath = [==[$status]==] }"
}
function Diagnostic-Settings {
    $enabled = if ($Diagnostics) { 'true' } else { 'false' }
    return "return { Enabled = $enabled, Run = `"$TestRun`", Player = `"$PlayerLabel`", Role = `"$PlayerRole`" }"
}

switch ($Action) {
    'Install' {
        if (Test-Path -LiteralPath $statePath) {
            Set-Mode (Read-State $statePath) $binaryDir $statePath
            break
        }
        $sharedRuntime = Check-ExistingRuntime $binaryDir
        if (Test-Path -LiteralPath (Safe-Child $binaryDir 'ue4ss\Mods\JJKNetLab')) {
            throw 'JJKNetLab already exists without an installation record. Its files were preserved; review that existing mod before reinstalling.'
        }
        $archive = Join-Path $packageRoot 'vendor\UE4SS_v4.0.0.zip'
        if (-not (Test-Path -LiteralPath $archive) -or (File-Hash $archive) -ne $runtimeHash) {
            throw 'Bundled UE4SS archive is missing or failed SHA-256 verification.'
        }
        $stage = Join-Path $packageRoot ('work\install-' + [Guid]::NewGuid().ToString('N'))
        New-Item -ItemType Directory -Path $stage -Force | Out-Null
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        [IO.Compression.ZipFile]::ExtractToDirectory($archive, (Join-Path $stage 'runtime'))
        $payload = Join-Path $stage 'payload'
        New-Item -ItemType Directory -Path (Join-Path $payload 'ue4ss\Mods\JJKNetLab\Scripts') -Force | Out-Null
        # Only the loader, its config/backend and this mod are enabled. No sample cheat/console mods.
        $runtime = Join-Path $stage 'runtime'
        foreach ($relative in @('dwmapi.dll','ue4ss\UE4SS.dll','ue4ss\LICENSE','ue4ss\UE4SS-settings.ini','ue4ss\UE4SS_SDK_Backends\UE4SS.json')) {
            $dest = Safe-Child $payload $relative
            New-Item -ItemType Directory -Path ([IO.Path]::GetDirectoryName($dest)) -Force | Out-Null
            Copy-Item -LiteralPath (Safe-Child $runtime $relative) -Destination $dest
        }
        foreach ($name in @('main.lua','policy.lua','settings.lua','sync_experiment.lua','sync_settings.lua','diagnostics.lua','diagnostics_settings.lua')) {
            Copy-Item -LiteralPath (Join-Path $packageRoot "mod\Scripts\$name") -Destination (Join-Path $payload "ue4ss\Mods\JJKNetLab\Scripts\$name")
        }
        if ($sharedRuntime) {
            # v4 starts enabled.txt mods independently of mods.txt. Leave shared lists byte-for-byte intact.
            Write-Utf8 (Join-Path $payload 'ue4ss\Mods\JJKNetLab\enabled.txt') ''
        } else {
            Write-Utf8 (Join-Path $payload 'ue4ss\Mods\mods.txt') "JJKNetLab : 1`n"
        }
        Write-Utf8 (Join-Path $payload 'ue4ss\Mods\JJKNetLab\Scripts\settings.lua') "return { Mode = `"$Mode`", GraceSeconds = 60 }`n"
        Write-Utf8 (Join-Path $payload 'ue4ss\Mods\JJKNetLab\Scripts\sync_settings.lua') (Experiment-Settings)
        Write-Utf8 (Join-Path $payload 'ue4ss\Mods\JJKNetLab\Scripts\diagnostics_settings.lua') (Diagnostic-Settings)
        $files = @()
        $copyFiles = @()
        foreach ($file in Get-ChildItem -LiteralPath $payload -Recurse -File) {
            $relative = $file.FullName.Substring($payload.Length + 1)
            $destination = Safe-Child $binaryDir $relative
            $modFile = $relative.StartsWith('ue4ss\Mods\JJKNetLab\', [StringComparison]::OrdinalIgnoreCase)
            if ($sharedRuntime -and -not $modFile -and (Test-Path -LiteralPath $destination)) { continue }
            if (Test-Path -LiteralPath $destination) { throw "Destination unexpectedly exists: $relative" }
            $entry = [pscustomobject]@{ path=$relative; sha256=(File-Hash $file.FullName) }
            $copyFiles += $entry
            # When completing an existing loader, its shared runtime remains after mod uninstall.
            if (-not $sharedRuntime -or $modFile) { $files += $entry }
        }
        $ownership = if ($sharedRuntime) { 'shared' } else { 'owned' }
        $record = [pscustomobject]@{product='JJKNetLab';version='0.2.0';mode=$Mode;runtimeOwnership=$ownership;files=$files}
        # Write a recovery record before copying. Install the proxy last, after all payload files.
        Save-State $record $statePath
        foreach ($entry in @($copyFiles | Sort-Object @{Expression={if ($_.path -eq 'dwmapi.dll') {1} else {0}}})) {
            $dest = Safe-Child $binaryDir $entry.path
            New-Item -ItemType Directory -Path ([IO.Path]::GetDirectoryName($dest)) -Force | Out-Null
            Copy-Item -LiteralPath (Safe-Child $payload $entry.path) -Destination $dest
        }
        Write-Output "Installed JJKNetLab in $Mode mode. Start the game normally."
        if ($sharedRuntime) { Write-Output 'Recognized existing UE4SS v4.0.0. Preserved its settings, mod lists and other mods; completed any missing runtime files.' }
        Write-Output 'This is an experimental mod. A successful install is not evidence that disconnects are fixed.'
    }
    'Update' {
        $record = Read-State $statePath
        if (Uses-SharedRuntime $record) {
            if (-not (Check-ExistingRuntime $binaryDir)) { throw 'The shared UE4SS runtime is no longer available.' }
            foreach ($relative in @('dwmapi.dll','ue4ss\UE4SS.dll')) {
                if (-not (Test-Path -LiteralPath (Safe-Child $binaryDir $relative))) { throw "Shared runtime file missing: $relative. Restore the existing UE4SS installation first." }
            }
        }
        foreach ($entry in $record.files) {
            $file = Safe-Child $binaryDir $entry.path
            if (-not (Test-Path -LiteralPath $file) -or (File-Hash $file) -ne $entry.sha256) {
                throw "Installed file changed or missing; preserving it: $($entry.path)"
            }
        }
        foreach ($name in @('sync_experiment.lua','sync_settings.lua','diagnostics.lua','diagnostics_settings.lua')) {
            $relative = "ue4ss\Mods\JJKNetLab\Scripts\$name"
            $entry = @($record.files | Where-Object { $_.path -eq $relative })
            if ($entry.Count -eq 0 -and (Test-Path -LiteralPath (Safe-Child $binaryDir $relative))) {
                throw "Unmanaged experiment file exists; preserving it: $name"
            }
        }
        $backup = Join-Path $packageRoot ('work\update-backup-' + [Guid]::NewGuid().ToString('N'))
        New-Item -ItemType Directory -Path $backup -Force | Out-Null
        Copy-Item -LiteralPath $statePath -Destination (Join-Path $backup 'JJKNetLab-install.json')
        foreach ($name in @('main.lua','policy.lua','sync_experiment.lua','sync_settings.lua','diagnostics.lua','diagnostics_settings.lua')) {
            $relative = "ue4ss\Mods\JJKNetLab\Scripts\$name"
            $file = Safe-Child $binaryDir $relative
            if (Test-Path -LiteralPath $file) { Copy-Item -LiteralPath $file -Destination (Join-Path $backup $name) }
            Copy-Item -LiteralPath (Join-Path $packageRoot "mod\Scripts\$name") -Destination $file
            if ($name -eq 'sync_settings.lua') { Write-Utf8 $file (Experiment-Settings) }
            if ($name -eq 'diagnostics_settings.lua') { Write-Utf8 $file (Diagnostic-Settings) }
            $entry = @($record.files | Where-Object { $_.path -eq $relative })
            if ($entry.Count -eq 0) {
                $record.files = @($record.files) + [pscustomobject]@{path=$relative;sha256=(File-Hash $file)}
            } else { $entry[0].sha256 = File-Hash $file }
        }
        $record.version = '0.2.0'
        Save-State $record $statePath
        Set-Mode $record $binaryDir $statePath
        Write-Output 'Updated JJKNetLab to 0.2.0.'
        Write-Output "NoOutOfSyncError experiment requested: $($SyncErrorExperiment.IsPresent)"
    }
    'Mode' { Set-Mode (Read-State $statePath) $binaryDir $statePath }
    'Collect' {
        $reportDir = Join-Path $packageRoot ('reports\' + (Get-Date).ToUniversalTime().ToString('yyyyMMdd-HHmmss') + '-' + [Guid]::NewGuid().ToString('N').Substring(0,6))
        New-Item -ItemType Directory -Path $reportDir -Force | Out-Null
        $logPath = Safe-Child $binaryDir 'ue4ss\UE4SS.log'
        $lines = @()
        if (Test-Path -LiteralPath $logPath) {
            $lines = @(Get-Content -LiteralPath $logPath | Where-Object { $_.Contains('[JJKNetLab]') })
        }
        Write-Utf8 (Join-Path $reportDir 'JJKNetLab-events.log') ($lines -join "`n")
        $hashes = @()
        foreach ($name in @('Jujutsu Kaisen CC.exe','OnlineFix64.dll','winmm.dll','dwmapi.dll','ue4ss\UE4SS.dll',
            'ue4ss\Mods\JJKNetLab\Scripts\main.lua','ue4ss\Mods\JJKNetLab\Scripts\diagnostics.lua')) {
            $path = Safe-Child $binaryDir $name
            if (Test-Path -LiteralPath $path) {
                $hashes += [pscustomobject]@{file=$name;sha256=(File-Hash $path);bytes=(Get-Item -LiteralPath $path).Length}
            }
        }
        $modeName = 'not-installed'
        if (Test-Path -LiteralPath $statePath) { $modeName = (Read-State $statePath).mode }
        $version = if (Test-Path -LiteralPath $statePath) { (Read-State $statePath).version } else { 'not-installed' }
        $meta = [pscustomobject]@{product='JJKNetLab';version=$version;mode=$modeName;eventLines=$lines.Count;hashes=$hashes}
        $syncPath = Safe-Child $binaryDir 'ue4ss\Mods\JJKNetLab\Scripts\sync_settings.lua'
        $diagPath = Safe-Child $binaryDir 'ue4ss\Mods\JJKNetLab\Scripts\diagnostics_settings.lua'
        $syncEnabled = (Test-Path -LiteralPath $syncPath) -and ([IO.File]::ReadAllText($syncPath) -match 'Enabled\s*=\s*true')
        $diagEnabled = (Test-Path -LiteralPath $diagPath) -and ([IO.File]::ReadAllText($diagPath) -match 'Enabled\s*=\s*true')
        $meta | Add-Member -NotePropertyName syncExperimentConfigured -NotePropertyValue $syncEnabled
        $meta | Add-Member -NotePropertyName diagnosticsConfigured -NotePropertyValue $diagEnabled
        Write-Utf8 (Join-Path $reportDir 'metadata.json') ($meta | ConvertTo-Json -Depth 5)
        Write-Output "Report saved: $reportDir"
        if ($lines.Count -eq 0) { Write-Output 'No mod events found. Runtime compatibility/loading is not verified; this does not mean the connection is healthy.' }
    }
    'Remove' {
        $record = Read-State $statePath
        $sharedRuntime = Uses-SharedRuntime $record
        # Preflight every file before deleting any. Changed files are preserved.
        foreach ($entry in $record.files) {
            $file = Safe-Child $binaryDir $entry.path
            if ((Test-Path -LiteralPath $file) -and (File-Hash $file) -ne $entry.sha256) {
                throw "Installed file changed; preserving it: $($entry.path)"
            }
        }
        # Remove the proxy first. No game, OnlineFix, save, Engine.ini or Steam files are touched.
        foreach ($entry in @($record.files | Sort-Object @{Expression={if ($_.path -eq 'dwmapi.dll') {0} else {1}}})) {
            $file = Safe-Child $binaryDir $entry.path
            if (Test-Path -LiteralPath $file) { Remove-Item -LiteralPath $file }
        }
        Remove-Item -LiteralPath $statePath
        # Keep runtime-created logs/cache but free the original directory for reinstall.
        $runtimeDir = if ($sharedRuntime) { Safe-Child $binaryDir 'ue4ss\Mods\JJKNetLab' } else { Safe-Child $binaryDir 'ue4ss' }
        if (Test-Path -LiteralPath $runtimeDir) {
            $archiveName = 'JJKNetLab-logs-' + [Guid]::NewGuid().ToString('N')
            $archivePath = Safe-Child $binaryDir $archiveName
            if (Test-Path -LiteralPath $archivePath) { throw 'Archive destination unexpectedly exists.' }
            if ($sharedRuntime) {
                # Both absolute paths are checked by Safe-Child; move only this mod's residual logs/cache.
                Move-Item -LiteralPath $runtimeDir -Destination $archivePath
            } else {
                Rename-Item -LiteralPath $runtimeDir -NewName $archiveName
            }
        }
        if ($sharedRuntime) {
            Write-Output 'JJKNetLab removed. Shared UE4SS, its settings, mod lists and other mods were preserved. Restart the game normally.'
        } else {
            Write-Output 'JJKNetLab and its loader removed. Logs/cache were kept in a JJKNetLab-logs folder. Restart the game normally.'
        }
    }
}
