# Unassisted task completion pilot

Status **blocked on independent listening and human sessions**. Four candidate sessions have passed software preflight. The protocol in Section 7.6 of the implementation plan and the qualification checklist provide the existing formative study outline. This pilot uses the task-specific targets below. The repository has no completed participant rows for either condition.

## Conditions and assignment

Use the same ToneScope build and audio system for both conditions. In the footer, choose **Microscope** or **Controls + spectrum** under **Workspace view**. The comparator uses the same effect controls, transport, selection times, dry/processed playback and optional RMS matching. Its spectrum shows the processed signal. Use the same headphones, playback level, window size and input method. Close unrelated tools. Both conditions start paused with the full range, processed audition, the same match setting and the same initial selection bounds for equivalent clips. Keep the workspace view fixed during the trial.

Begin with the existing plan's 5–8 musicians. Give each musician both tasks in both conditions. Alternate condition order by enrollment: odd IDs start with Microscope and even IDs with Controls + spectrum. Reverse that order for the second task. Swap task order every two IDs. For each task use two matched clips, A and B, with A first for IDs 1–2, B first for IDs 3–4, and repeat. Use a fresh saved session per trial. This balances the condition-by-clip assignments across each block of four while limiting recall of exact settings. Report any imbalance.

Before enrollment, independently listen to the clips, confirm the paired versions are comparable and freeze the source/session hashes, scoring key, timeout, and setup. Use short clips under 10 seconds. Use 300 seconds per trial unless the preflight establishes a different common limit before enrollment. Use distinct practice audio for a common orientation to transport and control entry only. Keep the test scoring key and settings used to create the clips hidden. Disable external help and launch ToneScope as described below. Obtain consent and assign anonymous IDs. Any recording requires separate consent and private storage.

## Prepare the candidate bundle

Build the pinned desktop app and renderer. Use the two verified Guitar-TECHS P3 originals. The listening study's render directory already contains those exact WAVs as `original-1.wav` and `original-2.wav`. The preparation script checks their hashes against the repository's corpus lock. It reuses the listening study's driven-tone settings for the harshness beds, then adds a localized change for this separate task.

```powershell
$cli = 'build/windows-dev/tonescope_cli_artefacts/Release/tonescope_cli.exe'
$app = 'build/windows-dev/ToneScope_artefacts/Release/ToneScope.exe'
$bundle = 'artifacts/task-study-candidates'
python qualification/usability/prepare.py --originals ../audible-success/artifacts/harshness-study-final --cli $cli --output $bundle
./tests/ui/usability-preflight.ps1 -Executable $app -Bundle $bundle -Probe
```

Use a fresh output directory per generation. Each JSON under `trials/` references the adjacent WAV by name and SHA-256. Keep the attribution notice with these assets. The bundle manifest binds generated files to the renderer, source, and generator. The separate desktop identity binds the hardware-free session probe to the bundle manifest and desktop binary. Keep `private-review/` for the facilitator and independent listener. It contains interval keys, native render sidecars, full sampled compressor traces, matched edit examples, and unseeded references.

The harshness pair uses eight-second excerpts, each with an equalized passage in a different location. Samples outside the seeded interval match the unseeded reference exactly. The compressor pair uses quieter, louder, then quieter repeats of a real guitar phrase. The loud phrase starts at a different position in each clip. The native trace checks for delayed reduction, release tail, and recovery. It measures sampled compressor state.

Before viewing the key, have an independent listener mark the harsh passage and describe the compressor response in each clip. Then give the listener the private key and matched candidate edits in randomized order. Ask them to check location agreement, harshness reduction, retained pick attack, off-target tone, clearly audible compressor attack/release, and comparable difficulty across A and B. Reject or revise clips that fail. Freeze the accepted clips and scoring windows before enrollment.

## Launch both arms without the assistant

Close any existing ToneScope instance before launching the study build. Use `./tests/ui/usability-preflight.ps1 -Executable $app` for normal playback. The launcher assigns `TONESCOPE_NODE_PATH` to a fresh, absent executable. The native host gives this setting priority over bundled or installed Node and leaves the assistant unavailable. Use this same process for both views. In Microscope the Assistant tab must show **SERVICE UNAVAILABLE** with no prompt. Controls + spectrum has no Assistant tab. The hardware-free probe opens all four sessions through the native dialog, verifies both interfaces, submits a direct assistant request in each arm, and checks that no assistant data directory was created.

For each trial, open its starting JSON, select the assigned workspace view, turn Loop off, and rewind to the start. Check that Processed and Full range are selected and that Freeze RMS match is off. Make these setup checks before handing over to the participant.

## Prompts and scoring

Read only the quoted prompt. Start the clock when the ready interface is handed over. Stop when the musician submits their final response or at the frozen timeout. Ask neutral procedural questions only, such as whether the response is final. Withhold scoring feedback until both conditions are finished. Any task-related hint invalidates unaided completion. A timeout, incorrect answer, abandonment, hint, or switch to the other view counts in the attempted denominator as an unaided failure. Record technical interruptions separately and keep the original row. Re-run only a documented equipment failure with a fresh equivalent clip.

**Harshness and pick attack**

> Find the harsh passage. Tell me where it is, then reduce the harshness while keeping the pick attack clear. Tell me when you are finished.

Freeze the accepted location interval and listening rubric for each clip. Score the final location, audible harshness reduction and preservation of pick attack separately. All three must pass. Use blinded playback of the starting and final audio at matched listening levels for the two sound judgments. Preserve the raw settings and audio for review. A quieter output or a spectral change alone cannot establish success.

**Compressor explanation**

> Explain which part of this clip the compressor turns down, when the reduction starts relative to the note attack, and what happens after the louder part ends. Leave the settings as you found them.

Use two clips with a preconfigured, enabled compressor and clear changes in gain reduction. Freeze the correct passage, attack behavior and release behavior from independent render inspection and listening. Score those three claims and verify that the final settings match the starting settings. All four must pass. Accept plain-language explanations. Score the response against the clip, without requiring control names, exact dB, or use of a specific view.

## Record and compare

Keep one private CSV row per attempt. Use this header:

```csv
participant_id,task,clip_id,condition,trial_order,build_id,session_hash,elapsed_seconds,outcome,unaided_correct,wrong_adjustments,wrong_adjustment_log,score_items,confidence_1_to_5,notes
```

Use `harshness` or `compressor` for task and `microscope` or `comparator` for condition. Log committed control changes and undo operations with time, control and values. Count each deliberate adjustment that moves the result away from the frozen rubric. For explanation, every committed effect change is a wrong adjustment. Count a continuous drag once at its committed endpoint. Keep the scoring key and blinded audio ratings with the record. Ask for confidence after timing ends.

For each task, report the paired cohort size, numerator and denominator per condition, percentage-point difference, wrong adjustments per condition, and median elapsed seconds among participants who complete correctly in both conditions. Keep failed attempts and their times visible. Report how many pairs contributed to each median. Give raw counts alongside percentages and describe the sampling and order limitations.

Apply the gates separately to each task:

- Microscope must reach **at least 90% unaided completion** and lead Controls + spectrum by **at least 15 percentage points**.
- When both rates **exceed 90%**, the speed route also qualifies if the Microscope median is **at least 25% lower** and accuracy is comparable. For this pilot, comparable means the Microscope has at least as many correct outcomes as the comparator on each scored item in the paired cohort. Freeze this definition before collection.

Calculate the speed improvement as `1 - microscope median / comparator median` on jointly correct pairs. Leave a result blocked if those pairs are missing or the comparator median is zero. Report unresolved critical workflow failures alongside the gate decision. At 5–8 participants, reaching 90% requires every musician to complete the task. Treat results as formative.

| Task | Microscope correct / attempted | Comparator correct / attempted | Wrong adjustments | Paired medians | Gate |
| --- | --- | --- | --- | --- | --- |
| Harshness and pick attack | 0 / 0 | 0 / 0 | Unobserved | Unobserved | Blocked |
| Compressor explanation | 0 / 0 | 0 / 0 | Unobserved | Unobserved | Blocked |

The embedded software probe uses deterministic audio to check controls and trace routing. After building the desktop app, run in PowerShell:

```powershell
$env:TONESCOPE_TEST_TASK_COMPARISON = '1'
try { ./scripts/test-embedded.ps1 } finally { Remove-Item Env:TONESCOPE_TEST_TASK_COMPARISON }
```

Keep the probe results outside the participant CSV.
