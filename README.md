# JJKNetLab â€” Cursed Clash disconnect experiment

A Windows mod for testing the game's `NoOutOfSyncError` flag when a private multiplayer group gets mid-match network errors.

**Experimental: the flag has been enabled and independently verified on one PC. A fix for multiplayer disconnects has not yet been demonstrated.** This does not create a server or remove frame synchronization.

## Investigate the disconnect â€” new in v0.2.0

**Download the ZIP, extract it, close the game, and run `DIAGNOSE.cmd` on all four PCs.** Choose the same round name, unique `P1`â€“`P4` labels, and **baseline** for the first test. Launch the game normally and leave the diagnostic window open. After the error, press **E in that window**; it saves a ZIP automatically after 15 seconds. Send all four ZIPs for comparison.

The diagnostic build records connection activity, input-frame progress, engine frame-rate windows, shutdown hooks and external system samples. The first baseline test turns the unsuccessful flag experiment off. Read the [complete test instructions and limits](docs/DIAGNOSTIC-TEST.md). It can narrow the cause but cannot guarantee an exact reason from native code the hooks do not observe.

## Install in three steps

1. **[Download JJKNetLab.zip](https://github.com/AllanSangle/JJK_cursed_clash_fix/releases/latest/download/JJKNetLab.zip)** and choose **Extract All**. Open the extracted `JJKNetLab` folder.
2. Close Cursed Clash. Double-click **`INSTALL.cmd`** and wait for the success message.
3. Start the game normally. Allow about **30 seconds** after the mod initializes, then try a private match.

That's the whole installation. The button installs or updates the loader and mod, **enables the sync-error experiment**, and leaves timeouts unchanged. No Python, Git, separate mod-loader download, or manual DLL copying is needed. Run it from the extracted folder, not inside the ZIP.

Steam libraries are detected automatically. If detection fails, the installer asks for the game folder: in Steam, right-click the game â†’ **Manage â†’ Browse local files**, then paste that folder's path. Keep the extracted package for the buttons below.

For an equivalent four-player test, **all four friends should install this version on the same supported build**. The experiment is currently only verified on the original test PC; installing it on one PC does not establish its behavior on other clients.

## Launcher buttons

| Button | What it does |
| --- | --- |
| `INSTALL.cmd` | Installs or updates and enables the experiment. Close the game first. |
| `DIAGNOSE.cmd` | Sets up a controlled baseline/flag test and automatically packages its report. |
| `DISABLE-EXPERIMENT.cmd` | Disables the experiment, keeps logging. Close the game and restart afterward. |
| `COLLECT-LOGS.cmd` | Saves a local report under `reports`. Can run while the game is open. |
| `UNINSTALL.cmd` | Removes this package's files and preserves original game files. Close the game first. |

If UE4SS was already installed, uninstall removes only JJKNetLab and keeps the shared loader, settings and other mods. Residual JJKNetLab logs/cache are kept in a `JJKNetLab-logs-*` folder next to the game executable. Reports are never uploaded automatically.

## Supported build

Windows PC only. The experiment requires the exact executable inspected during development:

```text
Steam manifest build: 20777871
Executable: Jujutsu Kaisen CC.exe (111301392 bytes)
SHA256: d12ee78171007e841008a8de41d29148c3a29125fd9f488d64f895120b3b804d
```

The installer checks the hash before changing files. **A different build is refused.** Do not bypass that check. The original test group used OnlineFix, but no OnlineFix files, game executable, or authentication modifications are included. Compatibility with other builds or networking setups is unverified.

**Already have UE4SS? Version 0.1.5 recognizes and reuses the supported UE4SS v4.0.0 binaries.** It preserves existing settings, `mods.txt`, and other mods byte-for-byte, and enables JJKNetLab with its own `enabled.txt`. A matching loader with missing runtime files is completed automatically. Shared runtime files remain after uninstall.

An unrelated or different-version `dwmapi.dll`/UE4SS binary is identified by its hash and left untouched. Custom mod-directory overrides and older flat layouts still need compatibility review. Do not delete your loader to work around a mismatch; report the new error, which includes the unknown binary's SHA256. Original game files and saves remain untouched.

## What this changes

The experiment creates the normally absent `GameDebugManager` actor through Unreal's actor lifecycle, hides it, disables its tick and collision, and calls `OnSetDebugNetworkNoOutOfSyncError(true)`. Independent memory reads verified the correct manager's flag as `1`.

The newly created manager already initialized that flag to `1`; **creating the manager is the main experimental change**. Whether shipping multiplayer code honors the flag, and the broader effects of introducing this actor, remain unknown. Avoid treating conflicting health, hits, or match results as a successful fix just because no error appears.

Changes are applied again each launch while enabled. Disabling and restarting restores normal initialization. Timeout mode stays `Observe`; the separate timeout experiment under `advanced` is not needed for this test.

## If it still disconnects

Run `COLLECT-LOGS.cmd` on each available player's PC **before restarting the game**. Reports contain tagged mod events and hashes of relevant binaries, not saves, account IDs, IP addresses, or the complete loader log. Review any report before posting it.

[Open an issue](https://github.com/AllanSangle/JJK_cursed_clash_fix/issues/new) with the mod version, number of players, approximate time until disconnection, which player failed first, and whether every client had the experiment enabled. No permanent fix is promised.

## Troubleshooting

| Message/problem | Action |
| --- | --- |
| Close Cursed Clash | Exit the game, then run the button again. The installer does not terminate it. |
| Restricted to the inspected executable | Your build differs. This experiment cannot be installed on it. |
| Existing dwmapi.dll found (old installer) | Download v0.1.5 or newer into a new folder and rerun `INSTALL.cmd`. Recognized UE4SS v4.0.0 is now reused. |
| Unsupported UE4SS binary / different layout | Keep that setup intact and report the filename/hash shown. Automatic reuse currently supports the bundled v4.0.0 binaries in the `ue4ss` layout. |
| Custom mod directories | The installer preserves that configuration; it currently supports the default `ue4ss/Mods` directory. |
| Installed file changed | Preserve your edits and review the conflict. The installer refuses to overwrite them. |
| Game folder not found | Paste the folder opened by Steam's **Browse local files**, or the game EXE's path. |
| Access denied writing the game folder | Use an account with write access to that game folder. |
| No mod events in report | Loader compatibility/loading is unverified. Do not assume the experiment is active. |

## Development and evidence

- [Developer handoff and exact-build findings](docs/DEVELOPER-HANDOFF.md)
- [Validation results](TEST-RESULTS.txt)
- [Third-party notices](THIRD-PARTY-NOTICES.md)
- `mod/Scripts`: Lua sources; `Manage.ps1`: installer; `tests`: automated checks.
- `tools/verify_sync_flag.py`: optional read-only live verifier; Python is only needed for development tools/tests.
- `tools/build_release.py`: creates the distributable ZIP, excluding local reports and scratch files.

To run the tests on Windows with Python:

```powershell
python -m pip install -r requirements-dev.txt
python -m unittest discover -s tests -p "test_*.py" -v
```

JJKNetLab source is MIT licensed. The bundled UE4SS runtime retains its own license. This project is not affiliated with the game's publishers or developers.
