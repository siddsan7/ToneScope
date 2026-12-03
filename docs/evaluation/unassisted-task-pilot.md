# Unassisted task completion pilot

Status **blocked on the Audacity setup rehearsal, independent listening and human sessions**. Four candidate ToneScope sessions are generated and checked in software; [the evidence summary](unassisted-task-evidence.md) records what was run. The repository has no completed participant rows.

**The first run, with 5–8 musicians, is formative.** It reports where people fail and why. It does not test or report the 90% or 15-point targets below.

## Conditions

| Condition | Role | Tool |
| --- | --- | --- |
| `microscope` | Product under test | ToneScope, **Workspace view > Microscope**, assistant disabled |
| `audacity` | Baseline for every comparative gate | Audacity **3.7.9**, Windows 64-bit portable zip `audacity-win-3.7.9-64bit.zip`, SHA-256 `6ace99628c02ae345690183950bf76ee7aeacdaa1a3693e98a6f971642cd2da7` as published on its GitHub release |

**Decision: the baseline is external.** ToneScope's own **Controls + spectrum** view is not an ordinary-tool equivalent and is not used in any gate. Compared with Microscope it removes the waveform and drag selection, the dry spectrum trace, the dynamics and gain-reduction traces, band and residual audition, the passage comparison, the selection measurements and the assistant. An ordinary editor shows a waveform with selection, and Audacity's compressor shows gain reduction. Both ToneScope views also draw their spectrum from one 2048-point window at the selection start, not a live analyzer. It may be run as a separate ablation (a test of what removing those parts costs), reported under that name and never as a baseline.

Audacity 3.7.9 is chosen because it is free, widely used, and was on 2026-11-30 the latest listed release of the 3.x line that [the Audacity manual](https://manual.audacityteam.org/) documents. Audacity 4 is newer; record this choice as a limitation.

The participant may use every stock Audacity feature, including the waveform and spectrogram views, selection, loop, undo, [Plot Spectrum](https://manual.audacityteam.org/man/plot_spectrum.html), [Filter Curve EQ](https://manual.audacityteam.org/man/filter_curve_eq.html), Graphic EQ and the [Compressor](https://manual.audacityteam.org/man/compressor.html) with its live graph. No third-party or AI plugins. Audacity can apply EQ to a selected passage only and ToneScope's EQ acts on the whole clip. Allow this and report it.

The official portable archive matched the pinned hash and started with an isolated profile. The [setup rehearsal](unassisted-task-evidence.md#recheck-on-2026-12-02) stopped before importing or exporting a clip. Complete the freeze checks below before enrollment.

### Same clips and audio chain

Both conditions use the same WAV bytes from `trials/`, the same computer, Windows output device, headphones, system volume, window size and input method. Application volume is 100%, track gain 0 dB, project rate 48 kHz, with no master effects. Confirm that unprocessed playback sounds equally loud in both before the first session. The effect processing itself differs between the two programs; that is part of the tool comparison.

### Audacity starting state

For each clip the facilitator saves a project from the verified WAV, and opens a fresh copy for every trial, paused at the start with the whole clip visible.

- Harshness clips: no effects.
- Compressor clips: the stock Compressor as a realtime track effect with threshold -26 dB, ratio 5:1, knee 0 dB, attack 45 ms, release 220 ms, lookahead 0 ms and make-up gain 0 dB.

**Compressor freeze check.** The same settings do not guarantee the same behavior. Export each Audacity compressor clip and compare it with `private-review/C-?-processed.wav`, measuring reduction as the 10 ms RMS level of the dry clip minus that of the processed clip. Require peak reduction in the loud passage within 2 dB, the time to half of that peak within 25 ms, and the return below 1 dB within 100 ms. An independent listener must give the same three scored answers for both renders. If Audacity cannot be set to meet this, the compressor comparison stays blocked.

## Sample size

Each musician attempts a task in both conditions, so the test is an exact McNemar test: a two-sided binomial test on the discordant pairs (success in one condition only). `python qualification/usability/power.py` computes power exactly, without simulation, at alpha 0.05. Pairs needed for 80% power when the true gain is 15 points:

| True Microscope / baseline rate | Best case: nobody succeeds with the baseline only | Outcomes independent within a musician |
| --- | ---: | ---: |
| **0.90 / 0.75** | 52 | **112** |
| 0.95 / 0.80 | 52 | 83 |
| 0.80 / 0.65 | 52 | 151 |
| 0.575 / 0.425 | 52 | 187 |

- **Plan a confirmatory study for 112 paired musicians per task** (0.90 against 0.75, independent outcomes). 52 is the floor and holds only if no one ever succeeds with the baseline while failing with Microscope. The same musicians can supply both tasks.
- At 5 pairs the test cannot reach p ≤ 0.05 whatever happens (all five favoring one side gives p = 0.0625). At 8 pairs, power under these rates is at most 1.1%.
- A significant result shows that the two rates differ. It does not show that the true gain is at least 15 points, and the sizes above are not designed to show that.
- The two tasks are tested and reported separately. A claim about both needs both to pass. The speed route below has no power calculation.
- The calculation ignores order, clip and carryover effects. Before a confirmatory study, freeze the primary analysis and revisit the assumed rates using the formative results.

## Formative run and assignment

Begin with the existing plan's 5–8 musicians (Section 7.6 of the implementation plan). Give each musician both tasks in both conditions. Alternate condition order by enrollment: odd IDs start with Microscope and even IDs with Audacity. Reverse that order for the second task. Swap task order every two IDs. For each task use clips A and B, with A first for IDs 1–2, B first for IDs 3–4, and repeat. This balances the condition-by-clip assignments across each block of four. Report any imbalance.

Give each tool the same length of orientation (suggested 10 minutes) on separate practice audio, covering transport, selection, the analyzer and entering effect values. Record each musician's prior experience with Audacity, other editors and ToneScope.

Report per task and condition: attempts, completions, and each failure point with what the musician did and said. With 5–8 people one musician is worth 12.5–20 points, so report counts, not a gate decision.

## Prepare the candidate bundle

Build the pinned desktop app and renderer. Then fetch the two frozen recordings (about 20 MB each, free, CC BY 4.0) and generate the bundle:

```powershell
$cli = 'build/windows-dev/tonescope_cli_artefacts/Release/tonescope_cli.exe'
$app = 'build/windows-dev/ToneScope_artefacts/Release/ToneScope.exe'
$bundle = 'artifacts/task-study-candidates'
python qualification/usability/acquire.py --output .tools/public-corpus/pilot
python qualification/usability/prepare.py --recordings .tools/public-corpus/pilot --cli $cli --output $bundle
./tests/ui/usability-preflight.ps1 -Executable $app -Bundle $bundle -Probe
```

Use a fresh output directory per generation. Each JSON under `trials/` references the adjacent WAV by name and SHA-256. The bundle manifest binds generated files to the renderer, generator and stimulus lock. The desktop identity binds the hardware-free session probe to the bundle manifest and desktop binary.

**Participant machines receive `trials/` only** (with its attribution notice), plus the facilitator's Audacity projects. Never give participants `private-review/`, `manifest.json`, evidence folders or this repository: the scoring key is in `private-review/`, and the generator source reveals where the seeded passages are. Do not enroll anyone who has worked with this repository.

### Stimulus coverage

| Study | Clips | Player | Recording |
| --- | --- | --- | --- |
| This pilot | H-A, C-A | P1 | Guitar-TECHS scales, C, direct input |
| This pilot | H-B, C-B | P2 | Guitar-TECHS scales, G, direct input |
| Audible-success listening study | its two originals | P3 | Guitar-TECHS music, direct input 11 and 08 |

`qualification/usability/stimuli.json` freezes the files, hashes and excerpt spans. The two human studies now share no player or recording. Limits that remain: one dataset, three players, electric guitar direct input only, and scales instead of repertoire for this pilot. Clip A always comes from P1 and clip B from P2, so clip difficulty and player cannot be separated; counterbalancing spreads both across conditions.

The harshness clips are eight-second excerpts driven by the listening study's drive settings, each with an equalized passage in a different location. Samples outside the seeded interval match the unseeded reference exactly. The compressor clips use quieter, louder, then quieter repeats of a 1.5-second phrase, with the loud phrase starting at a different time in each.

Before viewing the key, have an independent listener mark the harsh passage and describe the compressor response in each clip. Then give the listener the private key and matched candidate edits in randomized order. Ask them to check location agreement, harshness reduction, retained pick attack, off-target tone, clearly audible compressor attack/release, comparable difficulty across A and B, and that the seeded passage is not given away by the pitch of the scale. Reject or revise clips that fail. Freeze the accepted clips and scoring windows before enrollment.

## Before enrollment

Independently listen to the clips and freeze the source/session/project hashes, scoring key, timeout and setup. Use 300 seconds per trial unless the preflight establishes a different common limit before enrollment. Disable external help. Obtain consent and assign anonymous IDs. Any recording requires separate consent and private storage.

## Launch without the assistant

Close any existing ToneScope instance before launching the study build. Use `./tests/ui/usability-preflight.ps1 -Executable $app` for normal playback. The launcher assigns `TONESCOPE_NODE_PATH` to a fresh, absent executable. The native host gives this setting priority over bundled or installed Node and leaves the assistant unavailable. In Microscope the Assistant tab must show **SERVICE UNAVAILABLE** with no prompt. The hardware-free probe opens all four sessions through the native dialog, verifies Microscope and the ablation view, submits a direct assistant request in each, and checks that no assistant data directory was created.

For each ToneScope trial, open its starting JSON, select Microscope, turn Loop off, and rewind to the start. Check that Processed and Full range are selected and that Freeze RMS match is off. Make these setup checks before handing over to the participant.

## Prompts and scoring

Read only the quoted prompt. Start the clock when the ready interface is handed over. Stop when the musician submits their final response or at the frozen timeout. Ask neutral procedural questions only, such as whether the response is final. Withhold scoring feedback until both conditions are finished. Any task-related hint invalidates unaided completion. A timeout, incorrect answer, abandonment, hint, or switch to another tool or view counts in the attempted denominator as an unaided failure. Record technical interruptions separately and keep the original row. Re-run only a documented equipment failure with a fresh equivalent clip.

**Harshness and pick attack**

> Find the harsh passage. Tell me where it is, then reduce the harshness while keeping the pick attack clear. Tell me when you are finished.

Freeze the accepted location interval and listening rubric for each clip. Score the final location, audible harshness reduction and preservation of pick attack separately. All three must pass. Use blinded playback of the starting and final audio at matched listening levels for the two sound judgments; export the final audio from either tool, so the rater cannot tell which was used. Preserve settings and audio for review. A quieter output or a spectral change alone cannot establish success.

**Compressor explanation**

> Explain which part of this clip the compressor turns down, when the reduction starts relative to the note attack, and what happens after the louder part ends. Leave the settings as you found them.

Freeze the correct passage, attack behavior and release behavior from independent render inspection and listening. Score those three claims and verify that the final settings match the starting settings. All four must pass. Accept plain-language explanations, without requiring control names, exact dB, or use of a specific view.

## Record and compare

Keep one private CSV row per attempt. Use this header:

```csv
participant_id,task,clip_id,condition,trial_order,build_id,session_hash,elapsed_seconds,outcome,unaided_correct,wrong_adjustments,wrong_adjustment_log,score_items,confidence_1_to_5,notes
```

Use `harshness` or `compressor` for task and `microscope` or `audacity` for condition. Log committed control changes, applied effects and undo operations with time, control and values. Count each deliberate adjustment that moves the result away from the frozen rubric. For explanation, every committed effect change is a wrong adjustment. Count a continuous drag once at its committed endpoint. Keep the scoring key and blinded audio ratings with the record. Ask for confidence after timing ends.

For each task, report the paired cohort size, numerator and denominator per condition, percentage-point difference, wrong adjustments per condition, and median elapsed seconds among participants who complete correctly in both conditions. Keep failed attempts and their times visible. Report how many pairs contributed to each median. Give raw counts alongside percentages and describe the sampling and order limitations.

## Targets for a confirmatory study

These apply only to a study sized as above, separately to each task:

- Microscope must reach **at least 90% unaided completion** and lead Audacity by **at least 15 percentage points**. Report the exact McNemar p-value and a confidence interval for the difference with the point estimate.
- When both rates **exceed 90%**, the speed route also qualifies if the Microscope median is **at least 25% lower** and accuracy is comparable. Comparable means Microscope has at least as many correct outcomes as Audacity on each scored item in the paired cohort. Freeze this definition before collection.

Calculate the speed improvement as `1 - microscope median / audacity median` on jointly correct pairs. Leave a result blocked if those pairs are missing or the baseline median is zero. Report unresolved critical workflow failures alongside the decision.

| Task | Microscope correct / attempted | Audacity correct / attempted | Wrong adjustments | Paired medians | Status |
| --- | --- | --- | --- | --- | --- |
| Harshness and pick attack | 0 / 0 | 0 / 0 | Unobserved | Unobserved | Blocked |
| Compressor explanation | 0 / 0 | 0 / 0 | Unobserved | Unobserved | Blocked |

## Software probe of the ablation view

The embedded probe uses deterministic audio to check controls and trace routing in both ToneScope views. After building the desktop app, run in PowerShell:

```powershell
$env:TONESCOPE_TEST_TASK_COMPARISON = '1'
try { ./scripts/test-embedded.ps1 } finally { Remove-Item Env:TONESCOPE_TEST_TASK_COMPARISON }
```

Keep the probe results outside the participant CSV.
