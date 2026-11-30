# Blind harshness listening study

Condition `harshness-study-v2`. Every trial plays an 8-second starting tone and one edit of it, level-matched, as clips A and B. The listener answers which clip is less harsh and which has the clearer pick attack. A judgment is a **win** when the edit is chosen as less harsh and its attack is preferred or tied. The target is that at least 75% of judgments are wins.

Measured design inputs and the current numbers are in [listening-evidence.md](listening-evidence.md).

## Arms

- **Starting tone** (all trials): 18 dB drive at 4× oversampling with a 9 kHz post-drive low-pass cutoff.
- **`tonescope-musician` (product arm).** A guitarist opens the starting session for each recording in ToneScope. They carry out the qualification task "reduce harshness, preserve attack" ([qualification protocol](../../qualification/README.md)) and save the session. The renderer plays back exactly that saved session. Only this arm can support a claim about ToneScope. The assistant cannot make this edit: its offline rules path abstains on harshness requests, and the live model path is unfunded and outside this study.
- **`positive-control`.** The study authors fixed the cutoff change from 9 kHz to 4.5 kHz (`post-drive-tone-cut-v1`). It checks that listeners, playback and ballot can detect a harshness reduction. It says nothing about ToneScope and can never qualify the target.

## Stimuli

[`evals/datasets/listening-stimuli.json`](../../evals/datasets/listening-stimuli.json) freezes 12 recordings from four players. Each gets one excerpt at seconds 4–12. All sources are CC BY 4.0 on Zenodo, with exact hashes. The manifest records how they were selected.

- Guitar-TECHS P3 musical excerpts.
- Guitar-TECHS P1 and P2 scale recordings, because that dataset publishes musical excerpts only for P3.
- The Five guitar dataset: one performer on three electric guitars.

These are public stimuli, not a holdout. A result covers these 12 excerpts and the listener population sampled. It does not cover guitar playing in general.

## Level matching

Each edit is matched to its starting tone by ITU-R BS.1770-4 gated integrated loudness (LUFS, implemented in `evals/loudness.py`). All clips of an excerpt then share one headroom gain, so the sample peak stays at or below 0.95 full scale.

LUFS was chosen over RMS because a high-cut removes energy that RMS counts equally at every frequency. RMS matching would then raise the edit's low mids and make it louder to the ear, which biases "less harsh" answers. K-weighting approximates the ear's frequency dependence, so it removes most of that bias. It is still a model of perceived loudness, not a measurement of it.

`prepare` re-measures the actual PCM16 audition files and rejects any pair more than 0.05 LU apart. Both the loudness gap and the RMS gap are reported. The original dry/processed showcase stays RMS-matched so its frozen bytes do not change; it is a demonstration, not this study.

## Analysis and sample size

Listeners are the independent units. Each listener's win fraction per arm is the mean over their 12 judgments for that arm, and judgments within a listener are allowed to correlate. The bound is a one-sided 95% lower confidence bound on the mean listener win fraction. It uses Hall's (1992) skewness-corrected t statistic, inverted in closed form (`evals/listening_power.py`). The plain t bound was rejected: simulation shows it over-claims (5.7–9.6% false claims at a nominal 5%) because win fractions bunch near 1. Hoeffding's bound is also reported. It is valid without assumptions but would need 150 listeners.

`python evals/listening_power.py` simulates listener and excerpt random effects on the logit scale. It solves for the stated true win rate exactly and records power and false-claim rate.

**Planned sample:** **32 complete listeners**, each judging all 12 excerpts per arm. That is 384 judgments per arm, or 24 trials per listener when both arms run. This size gives at least 80% power to show a lower bound above 75% when the true rate is 85%, under the highest heterogeneity simulated (listener SD 1.5, excerpt SD 1.0 on the logit scale). It holds the false-claim rate within Monte Carlo error of 5%.

Recruit until 32 complete ballots are admitted. Do not look at results before then and do not stop early. Report every non-completion.

A run with fewer listeners is a **formative pilot**. That includes the earlier eight-listener plan, which has 34–60% power and a 7% false-claim rate. `grade` labels such a run `formative_pilot` and returns `target_met: null`. Use it to find playback, wording or stimulus problems. It cannot qualify the target, even if every judgment is a win.

## Run

```powershell
python scripts/listening-study.py acquire --corpus .tools/public-corpus
python scripts/listening-study.py extract --corpus .tools/public-corpus --output artifacts/listening/sources
python scripts/listening-study.py start-sessions --sources artifacts/listening/sources --output artifacts/listening/start-sessions
# Musicians edit in ToneScope from these sessions and save <recording id>.json into artifacts/listening/musician-sessions.
python scripts/listening-study.py render --sources artifacts/listening/sources --cli build/windows-dev/tonescope_cli_artefacts/Release/tonescope_cli.exe --musician-sessions artifacts/listening/musician-sessions --output artifacts/listening/render
python scripts/blind-listening.py prepare --showcase artifacts/listening/render --output artifacts/listening/blind --listeners 32
python scripts/blind-listening.py grade --key artifacts/listening/blind/private-key.json path/to/ballot-*.json
```

- **Acquisition.** It downloads only the allowlisted Zenodo files and checks the published MD5 and the frozen SHA-256 of each.
- **Render.** It records the CLI build, every render manifest, the session hashes, the loudness gains and diagnostics: sampled 2–5 kHz power and attack-window energy, which describe the audio and do not score ballots. Without `--musician-sessions` it renders only the positive control and the product arm stays pending.
- **Participants.** Each consenting listener gets only their folder under `participants`. Trial order is freshly shuffled, and the edit is on side A for half the trials. File names and prompts show only the trial number and A/B. Use one device and a fixed playback level throughout. Keep participants and organizers from sharing clip identities or interim results. Keep `private-key.json`, the render and the musicians' identities with the organizer.

## Grading

Pass only ballots from distinct consenting listeners who finished the protocol. The grader checks codes, completeness, duplicates and valid choices; it cannot tell whether a vote is genuine. For each arm it reports judgments, wins, the mean listener fraction, the Hall and Hoeffding bounds, and the stage. It also breaks results down by excerpt, player and recording.

`target_met` is true only when all of these hold:

- the arm is the product arm;
- at least 32 listeners are admitted;
- the Hall lower bound exceeds 0.75.

If the positive control fails to show a reduction, the study is not sensitive enough and a product-arm null result says nothing. Report the bounds, admitted and assigned listener counts, coverage, and any departure from this protocol with every result.
