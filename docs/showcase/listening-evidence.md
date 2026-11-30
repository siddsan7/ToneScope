# Harshness study design evidence

This page records the measured inputs behind the [blind listening protocol](blind-listening.md). **No one has listened.** Every count below comes from software or from simulation.

## Why the earlier design could not qualify

The earlier design had 8 listeners, 4 P3 excerpts and a Hoeffding interval. The interval's half-width was √(ln 40 / 16) = 0.48, so even 32 wins out of 32 only showed a rate above 52%. A one-sided Hoeffding bound at an observed 85% would need 150 listeners to clear 75%.

## Sample size (`python evals/listening_power.py`, 8000 runs per cell, seed 20261130)

The simulation model is: logit P(win) = a + listener effect + excerpt effect. It uses 12 excerpts per arm and a claim of "one-sided 95% lower bound > 0.75". Power is computed at a true rate of 85%. The false-claim rate is computed at a true rate of exactly 75%; the accepted limit is 5.5%, which is 5% plus two Monte Carlo standard errors.

| Listeners (judgments per arm) | Power, low / moderate / high heterogeneity | False claims, Hall bound (high) | False claims, plain t (high) |
|---|---|---|---|
| 8 (96) | 0.60 / 0.44 / 0.34 | 7.0% | 9.6% |
| 16 (192) | 0.87 / 0.68 / 0.50 | 5.7% | 8.0% |
| 24 (288) | 0.97 / 0.84 / 0.69 | 4.9% | 7.4% |
| **32 (384)** | 0.99 / 0.93 / **0.82** | 5.2% | 7.6% |
| 40 (480) | 1.00 / 0.97 / 0.90 | 5.3% | 7.3% |

The three heterogeneity scenarios use these logit-scale standard deviations:

| Scenario | Listener SD | Excerpt SD |
|---|---|---|
| Low | 0.5 | 0.5 |
| Moderate | 1.0 | 0.75 |
| High | 1.5 | 1.0 |

The smallest listener count that reaches 80% power while keeping false claims within the limit is 20, 24 and 32 respectively. The protocol plans for the worst case: **32 listeners**.

The plain t bound over-claims in every scenario and at every size, at 5.7–9.6%. The Hall-corrected bound stays at 4.8–5.7% from 20 listeners up and reaches 6.1% at 16, so it can still slightly exceed 5%. Below 16 listeners neither bound holds its error rate.

## Stimulus coverage

There are 12 recordings and 4 players. The guitars are each Guitar-TECHS player's own instrument plus three electric guitars in the Five guitar dataset. Every source is CC BY 4.0 on Zenodo, and its published MD5 and frozen SHA-256 were verified on download.

- **Guitar-TECHS** ([record 14963133](https://zenodo.org/records/14963133)) has three professional players. It publishes musical excerpts only for P3. P1 and P2 recorded techniques, scales, chords and single notes, so their 120 BPM scale recordings were used instead (`P1_scales.zip` and `P2_scales.zip`).
- **[Five guitar dataset](https://zenodo.org/records/4988354)** has one performer, six songs and three electric guitars. Its electric "DI" was taken from an amplifier's DI output, so it may carry that preamp's sound.
- **Considered and excluded:**
  - IDMT-SMT-Guitar is CC BY-NC-ND. The no-derivatives term forbids handing processed clips to listeners.
  - EGDB on Zenodo is only rendered through amplifier plugins, and it is 1–135 GB.
  - The GOAT record on Zenodo holds no audio.
  - EGSet12 is a microphone on an amplifier, not DI.
  - EGFxSet is single notes only.

Coverage limits:

- Two of the four players play scales, not songs.
- Guitar-TECHS P2 is quiet (−20 dBFS peak), so 18 dB of drive distorts it less than the others.
- `fg-where-telecaster` reaches 0 dBFS in its source.

## Render at `9d487a0` (positive control only)

The CLI is the clean build of 4ad0b99. The native source is unchanged since then: this change touches only Python, HTML, docs and data. Rendering is deterministic: all 48 audition and raw WAVs were byte-identical across three independent renders.

The common playback level is **−15.96 LUFS**, with mono files counted as playing on both speakers. Before matching, the starting tones spanned 12.7 LU.

The positive control is the fixed cutoff change from 9 kHz to 4.5 kHz. Columns in the table below:

- **Playback gain:** the gain that brings the excerpt to the common playback level.
- **LUFS match:** the gain applied to the edit to match its starting tone.
- **RMS gap:** the RMS difference left after LUFS matching.
- **2–5 kHz:** change in sampled 2–5 kHz power.
- **Attack:** change in median energy over the first 15 ms of each note.

| Excerpt | Player | Guitar | Format | Playback gain (dB) | LUFS match (dB) | RMS gap (dB) | 2–5 kHz (dB) | Attack (dB) |
|---|---|---|---|---|---|---|---|---|
| `gt-p3-music-11` | P3 | Guitar-TECHS P3 | 48 kHz stereo | −0.23 | +0.07 | +0.024 | −0.68 | +0.015 |
| `gt-p3-music-08` | P3 | Guitar-TECHS P3 | 48 kHz stereo | −9.16 | +0.04 | +0.011 | −0.89 | −0.004 |
| `gt-p1-scales-a` | P1 | Guitar-TECHS P1 | 48 kHz mono | −4.71 | +0.24 | +0.074 | −0.50 | +0.025 |
| `gt-p1-scales-ab` | P1 | Guitar-TECHS P1 | 48 kHz mono | −4.68 | +0.25 | +0.074 | −0.54 | +0.022 |
| `gt-p2-scales-eb` | P2 | Guitar-TECHS P2 | 48 kHz stereo | +4.65 | +0.05 | +0.004 | −0.64 | +0.003 |
| `gt-p2-scales-a` | P2 | Guitar-TECHS P2 | 48 kHz stereo | +0.27 | +0.04 | +0.003 | −0.71 | −0.007 |
| `fg-century-epiphone` | Five guitar | Epiphone Emperor-II | 44.1 kHz mono | −10.01 | +0.02 | +0.004 | −0.80 | −0.021 |
| `fg-hole-ibanez` | Five guitar | Ibanez ART 120 | 44.1 kHz mono | −11.86 | +0.04 | +0.005 | −0.85 | +0.009 |
| `fg-lily-telecaster` | Five guitar | Telecaster | 44.1 kHz mono | −9.70 | +0.06 | +0.019 | −0.71 | +0.013 |
| `fg-mountain-epiphone` | Five guitar | Epiphone Emperor-II | 44.1 kHz mono | −10.07 | +0.14 | +0.037 | −0.88 | +0.029 |
| `fg-train-ibanez` | Five guitar | Ibanez ART 120 | 44.1 kHz mono | −12.69 | +0.05 | +0.007 | −0.84 | +0.016 |
| `fg-where-telecaster` | Five guitar | Telecaster | 44.1 kHz mono | −13.77 | +0.05 | +0.015 | −0.81 | −0.047 |

The packaged audition files were re-measured independently:

- largest edit-to-start loudness gap: 2.6 × 10⁻⁶ LU (limit 0.05);
- playback spread across excerpts: under 0.1 LU;
- sample peak at or below 0.95 full scale.

**What this means:**

- **LUFS vs RMS.** For this edit the two matching methods differ by at most 0.074 dB, because the cut changes loudness by only 0.02–0.25 dB. LUFS stays the rule because musician edits can move far more energy.
- **The positive control is weak.** It removes only 0.5–0.9 dB of sampled 2–5 kHz power and leaves attack energy within ±0.05 dB. If the formative pilot shows listeners do not reliably hear it, replace it with a stronger fixed cut before the confirmatory run. A control nobody can detect cannot show that the study is sensitive.

## Product arm and other checks

- **Product arm.** The offline assistant cannot produce a harshness edit: `parseLevelIntent` returns null for "Make this less harsh but keep the pick attack", "Make it less harsh" and "Reduce the harshness", so the service abstains. The musician arm is therefore pending until musicians save sessions under the task protocol. A plumbing run with fixture sessions passed admission and the browser probe. Those fixture sessions were not made by a musician and are not study data.
- **Browser probe** (headless Edge, muted). For one 12-trial participant page:
  - 24 playback-ended events;
  - 192 participant WAV copies hash-verified;
  - the downloaded test ballot matched and was discarded;
  - 0 JavaScript errors and 0 network requests.

  The 24-trial page with both arms also passed.
- **Original showcase.** Rebuilt with status `pass`. All 14 WAVs (12 audition and raw files plus 2 originals) and all 5 display assets are byte-identical to the base showcase.
