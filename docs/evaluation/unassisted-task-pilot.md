# Unassisted task completion pilot

Status **blocked on human sessions and qualified task clips**. The protocol in Section 7.6 of the implementation plan and the qualification checklist provide the existing formative study outline. This pilot uses the task-specific targets below. The repository has no completed participant rows for either condition.

## Conditions and assignment

Use the same ToneScope build and audio system for both conditions. In the footer, choose **Microscope** or **Controls + spectrum** under **Workspace view**. The comparator uses the same effect controls, transport, selection times, dry/processed playback and optional RMS matching. Its spectrum shows the processed signal. Use the same headphones, playback level, window size and input method. Close unrelated tools. Both conditions start paused with the full range, processed audition, the same match setting and the same initial selection bounds for equivalent clips. Keep the workspace view fixed during the trial.

Begin with the existing plan's 5–8 musicians. Give each musician both tasks in both conditions. Alternate condition order by enrollment: odd IDs start with Microscope and even IDs with Controls + spectrum. Reverse that order for the second task. Swap task order every two IDs. For each task use two matched clips, A and B, with A first for IDs 1–2, B first for IDs 3–4, and repeat. Use a fresh saved session per trial. This balances the condition-by-clip assignments across each block of four while limiting recall of exact settings. Report any imbalance.

Before enrollment, independently listen to the clips, confirm the paired versions are comparable and freeze the source/session hashes, scoring key, timeout, and setup. Use short clips under 10 seconds. Use 300 seconds per trial unless the preflight establishes a different common limit before enrollment. Use distinct practice audio for a common orientation to transport and control entry only. Keep the test scoring key and settings used to create the clips hidden. Disable any external help and use a local offline configuration with no provider access. Obtain consent and assign anonymous IDs. Any recording requires separate consent and private storage.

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
