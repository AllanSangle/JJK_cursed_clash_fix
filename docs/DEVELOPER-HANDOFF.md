# Developer handoff

Updated December 17, 2026. Current release:0.2.0. The original flag experiment failed a user-confirmed four-player match; two logs showed near-simultaneous teardown with recent receive-counter activity but no failure reason. The new diagnostic mode is observational and must not be described as a proven fix.

## New diagnostic workflow

Run DIAGNOSE.cmd. Diagnostic-Test.ps1 configures a baseline (flag off) or flag-on run, labels the trial, captures external process/interface counters, and packages a ZIP after E/error, Q/finish or process exit. There are no packet payloads, external probes or automatic uploads. README and docs/DIAGNOSTIC-TEST.md describe the controlled four-player protocol.

mod/Scripts/diagnostics.lua adds fourteen hooks to the existing seven: input receive/send/ack counters, travel/menu reasons, beacon EndPlay and lobby controls. It samples all exposed driver connections, phase/session state and engine frame counts. Hooks are read-only and never return an override. Traffic is aggregated once per second; data bodies are not inspected. A 500ms poll shares the existing one-job queue. Object IDs stay local, with bounded caches and inactive traffic expiry. Unavailable features are explicitly logged.

IMPORTANT: world time paused/reset during real loading. Frame rate is therefore calculated from global engine frame count over >=5-second wall-clock windows (os.time, 1-second resolution), not from world-time deltas. Sampling-gap warnings use wall time too. World time remains contextual data and may reset. These are coarse engine FPS estimates, not GPU frame captures.

The final build reached the main menu and stayed responsive; all21 hooks registered. Independent native readback confirmed GameDebugManager absent in baseline. Frame windows and phase changes logged. The external monitor produced process/interface samples and a ZIP. Input streams/session-termination diagnosis still need a four-player reproduction.

tools/analyze_reports.py compares folders/ZIPs/legacy logs, checks trial consistency and binary/script hashes, and distinguishes observed failure categories from underlying cause. It does not assume synchronized clocks or infer a culprit from sub-second timestamp differences. If reflected hooks still miss the close reason, targeted native tracing is a separate future task.

Installer ownership now includes diagnostics.lua and diagnostics_settings.lua (thirteen files for a clean install, eight mod-only files for a shared runtime). Updates from0.1.x add these files to the manifest. Ordinary INSTALL.cmd opts out of detailed diagnostics and enables the original flag; DIAGNOSE.cmd is required for controlled tests. Local reports/scratch captures are excluded from Git and release packages.

## Outcome and next step

`NoOutOfSyncError` was enabled and independently read back as `1` on the original test PC. A subsequent enabled four-player experiment disconnected. Next: controlled diagnostic tests with matching builds and per-player reports. Do not equate a successful flag readback with a permanent disconnect fix.

The original group reported immediate mid-match network errors on all four PCs. Changing hosts and earlier generic troubleshooting did not resolve them. All four reported using OnlineFix. The user requested a custom server/mod, suggested FPS coupling, and ultimately requested this specific flag experiment. No custom server or render/simulation decoupling was implemented. FPS as the cause remains unproven.

## Runtime design

`main.lua` schedules polling every two seconds with at most one pending game-thread job. It calls the sync experiment on initialization and roughly every ten seconds. Driver discovery uses object notifications and cached wrappers with validity checks, with periodic rediscovery. `Observe` leaves timeout properties unchanged.

The opted-in sync experiment:

1. Finds the live `AbramsGameInstance` and the default `DebugMenuWidget` receiver.
2. Reads `instance.GameDebugManager`. If missing, creates a real actor using `GameplayStatics.BeginDeferredActorSpawnFromClass` and `FinishSpawningActor` in the valid game world. Tick/collision are disabled and the actor is hidden; incomplete spawn failures attempt actor destruction.
3. Validates the `GameDebugManager` class and assigns the reflected game-instance reference.
4. Writes local status `phase=ready`, retaining only a numeric address for change detection. Waits at least 20 seconds to allow baseline inspection.
5. Calls `OnSetDebugNetworkNoOutOfSyncError(true)` and writes `phase=applied`.
6. Repeats when the manager changes, such as during world transitions.

The module uses reflected calls/properties, not raw offset writes. Actor creation has broader unknown effects even though tick and collision are disabled. The constructor already sets this flag to `1`; the main experimental difference is introducing the normally absent manager.

Disable and restart to restore normal initialization. Setting the flag false on a newly created manager is not equivalent to the original no-manager baseline. Hot reload is disabled; update scripts/config only with the game closed.

## Critical correction

An earlier 0.1.2 interpretation incorrectly assumed the native getter returned a debug manager and that its `+0x268` pointer was `DebugParameter`. The getter actually returns **AbramsGameInstance**, and that pointer is **GameDebugManager**. The earlier experiment never reached live activation. Version 0.1.3 corrected the target and successfully activated it. Do not reproduce the old interpretation.

## Exact-build findings

All RVAs below are specific to SHA256 `d12ee78171007e841008a8de41d29148c3a29125fd9f488d64f895120b3b804d`, executable size 111301392, manifest build 20777871. Rebase against the live executable module; never reuse them on a different build.

| Item | Finding |
| --- | --- |
| Reflected setter | `/Script/Abrams.DebugMenuWidget:OnSetDebugNetworkNoOutOfSyncError` |
| Exec thunk â†’ handler | RVA `0xEBBB90` â†’ `0x15E6840` |
| Native game-instance getter | RVA `0x1017BD0` |
| Manager pointer | `AbramsGameInstance + 0x268` |
| Flag / adjacent snapshot | `GameDebugManager + 0x776` / `+0x777` |
| Constructor sets flag to 1 | Code at RVA `0x12ED1C9` |
| Copies flag to adjacent byte | Code at RVA `0x12EE0D1`; full snapshot semantics unknown |
| Separate timeout flag | `+0x77E`; not enabled by this experiment |
| Weak singleton / resolver | RVA `0x637D0E8` / `0x1AB2120` |
| FUObjectArray chunks / count | RVA `0x64D6CE0` / `0x64D6CF4` |
| FName pool / ToString | RVA `0x6413BC0` / `0x19020F0` |

The weak pointer has 32-bit index/serial. Object-array items are 24 bytes, 65536 per chunk; item serial at `+0x10`, flags at `+8`, reject mask `0x30200000`. UObject class is at `+0x10`, FName at `+0x18`, flags at `+8`; class-default flag is `0x10`. FName pool block pointers start at `+0x10`: high16 bits choose block, low16 times2 choose entry. Header is16-bit; length is `header >> 6`, wide-string flag bit0.

Two independent read-only inspections confirmed the live flag: one used the address emitted in the local mod status, the other followed the native weak singleton and verified its class/serial and manager class. Both found flag1 and adjacent byte1. The process remained responsive. Local session logs, runtime addresses, and process IDs are intentionally not published.

## Optional live verification

Use 64-bit Python on Windows. Leave the game running, preferably at the main menu, and find its PID in Task Manager's Details tab:

```powershell
python tools/verify_sync_flag.py --pid YOUR_GAME_PID
```

The verifier discovers the actual process image and base address, hashes that image, validates the native singleton and manager classes, and only reads process memory. It does not write memory, inject code, or save addresses. Its output is evidence for that process at that moment, not a multiplayer test. Loading/travel can invalidate a read; retry in a stable menu. Python is not required for normal installation.

## Installation and packaging

`INSTALL.cmd` calls `Manage.ps1 -Action Setup -Mode Observe -SyncErrorExperiment -Interactive`. `Setup` chooses fresh install or update based on the ownership manifest. Missing automatic Steam discovery falls back to a folder prompt. An EXE path, game root, or `Binaries/Win64` is accepted. Unknown loader binaries, custom mod-directory layouts, edited owned files, unsupported executable hashes, and a running game block mutations.

The installer verifies the bundled UE4SS archive hash, installs only the required runtime files and this mod, and puts a new proxy in place last. A clean install tracks thirteen owned files. For an existing supported UE4SS runtime, `runtimeOwnership=shared` tracks only the seven mod scripts and `enabled.txt`; existing settings, mod lists and other mods are never overwritten. Missing runtime support files are added but retained on mod removal. Updates preserve backups under local `work`. Original game binaries, OnlineFix DLLs, saves and network settings are not modified. Updates without `-SyncErrorExperiment` disable it. Timeout-only `Mode` changes do not disable it.

The loader is recognized by exact proxy/runtime hashes, not the existence of a file named `dwmapi.dll`. Both binaries must match if present. The standard `ue4ss` layout with default mod directories is supported. Unsupported binaries return their SHA256 without replacing them. Existing mod-directory overrides or an unmanaged `JJKNetLab` folder are preserved and rejected before writes. Legacy manifests without the ownership field remain fully-owned installs.

Shared installs use `enabled.txt` so no shared `mods.txt` rewrite/restore is needed. UE4SS v4's [start_mods implementation](https://github.com/UE4SS-RE/RE-UE4SS/blob/v4.0.0/UE4SS/src/UE4SSProgram.cpp) has a separate enabled.txt pass after parsing mod lists, skipping mods already started. Shared uninstall removes only owned mod files and archives only the JJKNetLab residual directory; it never renames the whole shared `ue4ss` tree.

`COLLECT-LOGS.cmd` includes only JJKNetLab-tagged events and hashes of the game executable, OnlineFix64.dll and winmm.dll when present. The separate local status JSON contains an address and is excluded from reports. Uninstall checks hashes before deleting owned files and archives residual loader logs/cache.

Build with `python tools/build_release.py`; outputs go to `dist`. The archive includes source, tests, developer docs, launcher buttons and the verified upstream runtime. It excludes `.git`, local reports, scratch data and Python caches. Do not add proprietary game binaries or networking/authentication DLLs.

## Test strategy and remaining investigation

Automated checks use Lua mocks and disposable Windows game fixtures. They cover runtime scheduling, positive-only timeout changes, opt-in activation/spawn cleanup, fresh install/update/removal, ownership, path containment, interactive fallback, and build rejection. They cannot establish shipping multiplayer behavior.

A prior baseline match closed the beacon and removed it about four seconds later, without a registered `HandleNetworkError` callback. Timeout settings were45 seconds and initial timeout15. The user described immediate disconnection. That did not establish timeout causation. `hook_ready` means registration, not invocation; receive-counter inactivity is not proven packet loss.

Next investigations should identify the actual shipping failure path if the flag experiment fails, rather than adding speculative bypasses. Keep timeout mode `Observe` for the sync experiment. The separate `Grace` test is unverified in live multiplayer. Compare health, hits, match outcomes and reports across clients; suppression of an error is insufficient if simulations diverge.

See [third-party notices](../THIRD-PARTY-NOTICES.md) for exact upstream commits. Public C++ method bodies consulted were generated stubs, not implementations of the game's network protocol.
