# Qualification evidence protocol

Status: **blocked — no hardware, human, installation or model qualification has been performed.** Synthetic CLI tests establish only their stated numerical and contract assertions.

Use a separate immutable JSON record per run: `schema_version: 1`, `record_id`, `kind` (`hardware`, `listening`, `accessibility`, `installation`), `status` (`pass`, `fail`, `blocked`), `operator`, `date` (UTC), `profile_id`, `observations`, `evidence` (file paths and SHA-256), `failures`, `limitations`. Keep raw logs with the record. Include every failure and aborted run. Passing records need measured observations and actual operator identity; a generated template is not evidence. Hash records into the release manifest.

Hardware: record CPU, RAM, Windows build, power policy, compiler/build flags, backend, physical interface and driver, sample rate, block size and graph. Test 44.1/48 kHz at 128/256/512 frames, and supported 96 kHz buffers. Release timing with separately measured instrumentation overhead must achieve p99.9 <50% and observed max <80% of the callback period over 30 minutes; record deadline misses separately. Run two-hour soak: zero app-caused underruns/crashes/unbounded queues and <10 MiB post-warmup memory growth. Qualify developer laptop and external interface as distinct profiles. Full-chain 4x is a stress graph. Instrument callback allocation/free/forbidden calls separately from timing. Measure physical loopback round-trip latency with method and uncertainty; callback period is not round-trip latency. No timing qualification from CI/VM.

### Live-playability setup and evidence

1. Confirm a physical full-duplex interface, driver version, and exact input and
   output channels. Use a line-level stimulus source and a synchronous
   two-channel recorder or analyzer. Split the stimulus to the ToneScope input
   and the analyzer reference. Route the ToneScope line output only to the
   analyzer return. Disable direct monitoring, OS input listen, and speaker
   routes. Verify the cable map and levels with monitoring off before enabling
   the confirmed route.
2. Record graph parameters and declared delay, interface, backend, driver, rate,
   and actual period in frames for each run. Measure physical round trip from
   the reference and returned waveform across repeated stimuli. Retain both
   channels, individual delays, and uncertainty. The preferred interface
   target is at most 15 ms. Qualify the stress graph separately from the
   preferred playable graph if their settings differ.
3. For the 30-minute full-chain 4x stress window, take consistent callback
   reports at the start and end of continuous live processing. Keep the device,
   settings, and profiling state fixed. Retain timestamps, compare device and
   graph identities, and verify continuous return signal. Subtract the starting
   callback count, unknown-period count, half-period count, and
   observed-scope deadline misses from the ending counts. Require at least 1000
   samples, no unknown periods in the window, and at most floor(window count /
   1000) scopes at or above 50%. Reject saturation, a reset, or an interruption.
   Use the ending maximum and the minimum known period as conservative bounds
   for the strict 80% limit. If setup callbacks dominate those bounds, collect
   stress-only timing before deciding the maximum gate.
4. Start the two-hour soak only with verified physical routing. Set a separate
   130-minute hard cap on the run. Retain the continuous reference and return,
   driver underrun evidence where available, process and memory observations,
   and scoped runtime counter deltas. Detect and attribute every discontinuity
   as described below. Scope deadline misses alone cannot establish the dropout
   count. Keep elapsed time, failures and abort reason with each record.

### Detecting and attributing a dropout

A **dropout** is a discontinuity in the audio that comes back from the app:
missing, repeated, inserted or silent samples. An **xrun** is a driver or host
report that a buffer was not serviced in time. Neither implies the other, and
`scope_deadline_misses` (one callback body took longer than its period) is a
third thing. A pass needs all of the sources below; no single one is enough.

**Stimulus and recording.** Use a steady sine that repeats every 97 recorded
samples (494.845 Hz when recording at 48 kHz) through a graph without
modulation. Record reference and return as two channels of one PCM or 32-bit
float WAV, on a recorder separate from the interface under test. The recorder's
nominal rate sets the period. Files must stay under 4 GiB (RF64 is not read);
two hours of 48 kHz 24-bit stereo is about 2.1 GB. Then run:

```text
loopback_check soak.wav --reference 1 --return 2 > soak-discontinuities.json
```

Exit 0 means no events, 1 means events, 2 means the file cannot be judged
(truncated, too quiet, or not repeating at the period in the learning window),
which is a blocked run, never a pass. The first second is ignored and the next
second sets the tone level, so start recording after monitoring has settled and
stop it before stopping the app. Check `duration_seconds` against the logged
start and stop times. Events closer than 100 ms are merged.

The check compares each sample with the one a period earlier (limit 3% of the
tone peak) and flags sustained loss of level. It cannot see a clean splice of an
exact multiple of 97 samples, or a fault too small to cross the limit. A
recorder or source that is itself faulty can hide or create events.

**Counters.** Export callback observations at the start and end of the soak, and
about every 5 minutes between (export does not stop audio), then compare deltas.
Exports carry a UTC time, which narrows when a counter moved; nothing timestamps
individual events.

| Field | What it observes | What it misses |
|---|---|---|
| `runtime_observations.driver_reported_xruns` | JUCE's device count. Windows Audio (WASAPI) backends: input packets flagged discontinuous. ASIO: driver overload messages, if supported. DirectSound: an estimate from the output side. | On WASAPI, output underruns are not counted at all. Null means unavailable, not zero. This build does not enable ASIO. |
| `runtime_observations.host_callback_overruns` | JUCE callbacks (app body plus wrapper) whose wall time exceeded the period. | Late-starting callbacks; the cause of a slow one. |
| `scope_deadline_misses` | The app's callback body alone exceeded the period. | The same, plus wrapper time. |
| `stream_starvation_stops`, `source_worker_failures`, `capture_overflows`, `control_queue_full_events`, `device_control_fault_notifications` | App-detected faults. | Anything the app does not notice. |

Both xrun counts restart when the device restarts, so a restart, rate or buffer
change, or fault during the soak voids the deltas and the run. Record Windows
System and audio event-log entries for the interval. The two JUCE fields
have not been exercised against a real device.

**Attribution.** Classify every event; record the evidence used.

1. **Shared** (`shared_with_reference`: the reference shows it at the same time
   or up to 100 ms earlier): the source or recorder is implicated. It is not
   counted against the app, but the app path is unobserved there, so rerun the
   soak. Reference-only events are measurement faults and are handled the same
   way.
2. **Return only, app evidence** (a host overrun, deadline miss or app fault
   count rose in the same export interval): app-caused unless a system trace
   shows the callback was preempted or blocked by something outside the app.
   A wall-time overrun alone does not say which.
3. **Return only, no app evidence**: unattributed. A driver xrun delta, device
   or power event, or a trace (Windows Performance Recorder, showing DPC/ISR or
   scheduling delay) can establish a system cause. A control run with the same
   interface, backend, rate and buffer but without ToneScope processing, which
   reproduces the fault, also supports one.
4. **Counter rose, no event**: record it; check whether it falls in the splice
   blind spot or outside the recording. It is not by itself a dropout.

"Zero app-caused dropouts" passes only with a usable recording covering the full
two hours, no return-only event left app-caused or unattributed, and no
unexplained counter delta. Absence of evidence for the app does not make an
event system-caused. With any unattributed event, record `blocked` or `fail`.

Listening/usability: obtain consent, recruit initial 5–8 guitarists/audio practitioners, counterbalance tasks, match comparison levels and conceal presets. Compare microscope workflow to effects-knobs-plus-spectrum baseline. Tasks: locate harsh passage, reduce harshness preserving attack, explain compressor response. Record task completion count/time, wrong adjustments, confidence and comments. Proposed target >=80% completion and no unresolved critical task blocker; report counts and uncertainty, not population claims. A person must listen. Include participants with relevant access needs for accessibility claims; record keyboard, Narrator and scale task results separately. Keep private recordings outside public evidence and follow consent retention.

Installation: independent reviewer checks clean Windows install, launch/offline behavior, upgrade preserving sessions, rollback, recovery, uninstall, notices and licensing/signature verification. Retain actual OS/build and logs. Release requires the explicit reviewer decision at the exact commit plus complete hashed evidence.

AI: replay and live are separate gates. Locked original-source split, tool correctness and validation, grounded measurements, no-op/subjective/impossible tasks, adversarial content, service failures, cost/latency and human preferences require real evidence. Minimum proposed corpus is 240 tasks (120 development / 60 validation / 60 locked) plus 60 adversarial/failure cases. Approved credentials, budget and locked corpus are prerequisites; unavailable is blocked. Never treat a mock as live evaluation.
