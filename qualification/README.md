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
   and scoped runtime counter deltas. Investigate every discontinuity before
   attributing it. Scope deadline misses alone cannot establish the dropout
   count. Keep elapsed time, failures and abort reason with each record.

Listening/usability: obtain consent, recruit initial 5–8 guitarists/audio practitioners, counterbalance tasks, match comparison levels and conceal presets. Compare microscope workflow to effects-knobs-plus-spectrum baseline. Tasks: locate harsh passage, reduce harshness preserving attack, explain compressor response. Record task completion count/time, wrong adjustments, confidence and comments. Proposed target >=80% completion and no unresolved critical task blocker; report counts and uncertainty, not population claims. A person must listen. Include participants with relevant access needs for accessibility claims; record keyboard, Narrator and scale task results separately. Keep private recordings outside public evidence and follow consent retention.

Installation: independent reviewer checks clean Windows install, launch/offline behavior, upgrade preserving sessions, rollback, recovery, uninstall, notices and licensing/signature verification. Retain actual OS/build and logs. Release requires the explicit reviewer decision at the exact commit plus complete hashed evidence.

AI: replay and live are separate gates. Locked original-source split, tool correctness and validation, grounded measurements, no-op/subjective/impossible tasks, adversarial content, service failures, cost/latency and human preferences require real evidence. Minimum proposed corpus is 240 tasks (120 development / 60 validation / 60 locked) plus 60 adversarial/failure cases. Approved credentials, budget and locked corpus are prerequisites; unavailable is blocked. Never treat a mock as live evaluation.
