# Four-player diagnostic test

This is an evidence-gathering build, not another proposed disconnect fix. It aims to identify the first observed failure and distinguish transport inactivity, stalled input progress, game-thread stalls and session-control callbacks. **Some native Steam/game failure paths are not reflected to Lua. An exact cause is not guaranteed; absent evidence remains unknown.**

## Run it

1. All four download the same release and **Extract All into a new folder**. Close Cursed Clash.
2. Each double-clicks **DIAGNOSE.cmd**. Choose the same round name, such as `round1`, and a unique player label `P1`–`P4`. Select who is hosting.
3. All choose **baseline** first. This installs/updates the diagnostic mod, disables the experimental debug manager, and keeps normal timeouts. A restart is required to remove the previously created manager.
4. When prompted, start the game normally. Keep the diagnostic window open and play your agreed private match.
5. If the error appears, **Alt+Tab to the diagnostic window and press E**. It captures another 15 seconds and saves automatically. If the match succeeds, press **Q** there to finish. Closing the game also finishes the capture.
6. Each person sends the ZIP shown after **SEND THIS ZIP**. The files are under the extracted package's `reports` folder. Nothing uploads automatically.

Use the new `DIAGNOSE.cmd`, not the ordinary `INSTALL.cmd`: ordinary installation enables the flag experiment and disables detailed diagnostic mode. If you stop the diagnostic window early, keep the game open and use `COLLECT-LOGS.cmd`; this preserves mod events but may omit the external CPU/interface samples.

No Python, administrator rights, account login, packet capture driver or separate loader download is required for participants. An unrelated/unsupported existing UE4SS binary still needs compatibility review; do not delete other mods to force installation.

## Controlled rounds

| Round | Setting | Keep constant | Purpose |
| --- | --- | --- | --- |
| `baseline1` | All four choose baseline | Same host, four players, map/characters, network and FPS settings | Reproduce with the debug-manager experiment off |
| `baseline2` | Repeat baseline | Same setup | Check repeatability rather than treating one result as proof |
| `flag1` | All four choose flag | Same setup | Compare the original flag experiment with baseline |
| Later, only if needed | Change one host or one performance setting | Everything else | Follow the evidence from the preceding reports |

Use the usual failure-producing session length, with roughly five extra minutes if it remains stable; a short successful match does not prove a fix. Record whether the network error occurs, who saw it first, the characters/map, and any obvious freeze. The external monitor records each PC's existing FPS cap and VSync setting, but does not change them.

Do not combine the separate Grace timeout experiment with these rounds. Do not deliberately uncap FPS or remove synchronization while establishing the baseline. If performance evidence points to FPS, choose a later controlled comparison with the same cap on all PCs and change nothing else. A correlation still needs repeated tests.

Instrumentation itself has overhead. If behavior appears only with diagnostics enabled, compare against logging disabled or a removed mod before attributing it to the original issue. Baseline means the debug-manager experiment is off, not a completely unmodified process.

## What the capture includes

- Existing network/travel failure callbacks and redacted return-to-menu reason categories.
- Beacon EndPlay reason, lobby-return/restart controls, phase changes and session-disconnect state when exposed.
- Every exposed server/client connection on discovered net drivers (up to32 per driver), plus beacon connections. Each gets a local anonymous numeric ID.
- Changes in each connection's LastReceiveTime, inactivity warnings and final sampled receive age.
- Reliable/unreliable input RPC counts, frame-number progression, acknowledgments, batch sizes and numeric header ping/input-delay fields. Raw input/debug bodies are never read or saved.
- Engine frame counter and average frames per wall-clock second, over windows of at least5 seconds. UTC clock resolution is1 second; these are approximate engine rates, not GPU frame-time measurements.
- 500ms game-thread sampling with at most one queued job, detection of long polling gaps, and one-second RPC aggregation rather than per-packet log writes.
- External process CPU/memory/responsiveness samples and aggregate adapter error/discard counters. Adapter counters include other applications and virtual interfaces; they cannot prove game packet loss.
- Versions, selected test condition, player/host labels, selected configuration fields and binary/script hashes for comparison.
- Explicit `diag=unavailable` events when a hook/property/feature cannot be used. Hook registration is not proof that the shipping game invokes it.

No Steam IDs, IP/MAC addresses, chat, credentials, raw packet contents or process memory dumps are collected by these tools. Return-reason text is classified locally and discarded. Local object addresses are replaced by numeric IDs in diagnostic events. Review reports before posting them publicly.

## Interpret the outcome

| Evidence | What it supports | What it does not prove |
| --- | --- | --- |
| Explicit network failure callback | The game reported that failure category | Underlying reason for loss/timeouts |
| One connection's receive counter stops for a long interval before close | Inactivity on that monitored link | Packet loss, or which router/peer caused it |
| Input frame stops advancing while RPCs continue | Repeated/non-advancing input on that observed stream | A desync without ruling out pauses, retries and phase transitions |
| Low frame-rate windows / long sampling gaps near failure | Performance or loading stall coincided with failure | FPS caused the disconnect |
| EndPlay, session-control or return-to-menu callback first within a PC | That observed shutdown path ran | Why unobserved native code initiated it |
| Similar teardown with no failure code on all PCs | Existing hooks still miss the decisive path | A confirmed cause or proof that no network error occurred |

Object IDs and sequence numbers are **local to a PC**. World time may reset on travel. UTC clocks may differ; the earlier reports already showed roughly0.4-second ordering discrepancies. Do not blame the earliest-looking PC based on fractional timestamps. Correlate matching frame numbers, sync-wait events and broader windows. The analyzer does not silently shift clocks or pretend to establish global causal ordering.

## Compare reports

Send the four ZIPs here for analysis, or use Python3 with the included developer tool:

```powershell
python tools/analyze_reports.py P1.zip P2.zip P3.zip P4.zip --output comparison.md
```

Folders containing `JJKNetLab-events.log` and individual legacy logs are also accepted. ZIPs are read without extracting paths. The comparison flags missing instrumentation, mismatched settings/hashes, duplicate player labels and incomplete groups. It reports an observed failure category separately from an exact underlying cause.

If these captures still provide no reason, the next engineering step is targeted native session-close tracing for the inspected executable. That is not included or claimed to work in this Lua build.

## Stop or undo

Close the game, then run `DISABLE-EXPERIMENT.cmd` to return to ordinary logging with both detailed diagnostics and the sync experiment disabled. `UNINSTALL.cmd` removes JJKNetLab; an existing shared UE4SS loader and other mods are preserved. Reports already saved remain in the package folder.
