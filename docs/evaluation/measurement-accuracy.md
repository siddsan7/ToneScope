# Measurement accuracy evidence

Results from commit `97fc321`, rerun unchanged at `63cabf2` with session migration (clean tree, Windows, MSVC Release, pinned CMake and Faust 2.88.0). Raw WAVs, logs and JSON stay in ignored `artifacts/`; this page keeps the per-check values, tolerances and commands to reproduce them. These are software checks only. They say nothing about audio hardware, perceived loudness or true peak.

## Reproduce

```powershell
$cli = 'build/windows-dev/tonescope_cli_artefacts/Release/tonescope_cli.exe'
python evals/run.py --suite contracts   --cli $cli --output artifacts/eval/contracts
python evals/run.py --suite dsp         --cli $cli --output artifacts/eval/dsp
python evals/run.py --suite integration --cli $cli --output artifacts/eval/integration
./scripts/test-streamed-meters.ps1 -BuildRoot build/windows-dev        # desktop, hardware-free
python scripts/test-delay-mutation.py --build-dir build/windows-dev    # rebuilds the CLI three times
python scripts/calibrate-compressor-timing.py --check                  # timing map matches its calibration
./scripts/test-session-migration.ps1 -BuildRoot build/windows-dev     # legacy sessions through the desktop UI
```

Values below are in each case's `metrics.json` (`evals/run.py`), `artifacts/streamed-meters/metrics.json` and `artifacts/delay-mutation/evidence.json`.

## Compressor: design choice and trade-off

The compressor keeps its fixed 10 ms RMS detector ahead of the knee. That detector adds lag: on a 1 kHz tone burst with the old controls, a 10 ms attack setting actually crossed 63.2% at 18.1 ms, and the 0.1 ms minimum crossed at 6.4 ms.

`attackMs` and `releaseMs` now mean the **overall** 63.2% gain step response, including the detector. `compressor-timing.dsp` maps each setting to the internal smoothing time constant. `scripts/calibrate-compressor-timing.py` generates that map by measuring the recurrence on one reference step: a level step equal in mean square to a 0.02 → 0.5 amplitude sine (−37 → −9 dBFS RMS), at threshold −18 dBFS, ratio 4 and knee 6 dB.

Settings below what the detector allows can't be honoured, so the ranges are now:
- attack 7.5–100 ms (was 0.1–100)
- release 25–2000 ms (was 10–2000)

The detector alone accounts for 6–7 ms of attack. 7.5 ms is the shortest attack at which a 100 Hz tone still lands within 10%: at the shortest settings it runs 0.4–0.7 ms behind 1 kHz because of detector ripple. The 25 ms release floor keeps the release smoothing time at or above the old fastest 10 ms, so the fastest setting cannot ripple more than it did before.

The defaults moved from 10/150 to 18/160 ms. That is the old default's real response, so the default sound and its distortion are unchanged. At these minimums the smoothing time constants (1.1 ms and 12.5 ms) are at least as long as the old fastest setting's (0.1 ms and 10 ms). The fastest setting therefore distorts less than before.

Rejected alternative: commit `53370af` removed the detector, which made DC-step timing exact for any step. On a sine, though, the gain then follows the waveform twice per cycle. THD+N rose 10–150× (+20 to +44 dB) across the default and fastest settings (table below), and steady reduction on a sine moved from 6.7 dB to 8.1 dB.

Limit of this design: the calibration is exact only for the reference step. A detector lag cannot be compensated causally for every step: in the dB domain it depends on how far the level step lands above the threshold. Measured on the product (1 kHz bursts):

| Step, threshold, ratio, knee | 7.5/25 ms: attack, release | 18/160 ms | 50/500 ms |
|---|---|---|---|
| 0.02 → 0.5, −18 dBFS, 4:1, 6 dB (calibration) | +0%, +0% | +0%, +0% | +0%, +0% |
| 0.2 → 0.4, −18 dBFS, 4:1, 6 dB | +5%, +10% | +2%, +2% | +0%, +1% |
| 0.1 → 0.9, −12 dBFS, 2:1, 6 dB | +8%, −4% | +3%, −0% | +1%, +0% |
| 0.1 → 0.25, −20 dBFS, 4:1, hard | +35%, −16% | +14%, −2% | +5%, −0% |
| 0.05 → 0.3, −30 dBFS, 8:1, hard | −44%, +55% | −18%, +8% | −6%, +2% |
| 0.02 → 1.0, −30 dBFS, 20:1, hard | −64%, +108% | −28%, +14% | −10%, +4% |

Deep, hard-knee steps far above the threshold respond faster on attack and slower on release than declared. The error shrinks as the settings get longer.

Deep, hard-knee material is where this matters most: on the 20:1 hard-knee step above, the fastest setting (7.5/25 ms) responds 64% faster on attack and 108% slower on release than declared.

Saved sessions migrate instead of failing (session schema 2; see [native-state.md](../transport/native-state.md)):
- Sessions written before this change are schema 1. On load, a finite `attackMs` below 7.5 ms or `releaseMs` below 25 ms is raised to the minimum. The desktop shows a dismissible notice naming each parameter with its old and new value, and the CLI reports the same text on stderr.
- In-range schema-1 values are kept but now mean the overall response. A saved 10/150 session therefore responds in 10/150 ms on the reference step instead of its old 18/164 ms, and the desktop notice says so.
- The next save writes schema 2. Schema-2 files, live UI edits and assistant patches are not clamped: out-of-range values are still rejected, as are malformed, NaN and infinite values in either version.

## Compressor timing against the declared controls (`DSP-COMP-TIMING-001`)

The stimulus is a mono sine (100 Hz and 1 kHz) stepping 0.02 → 0.5 → 0.02 amplitude, at threshold −18 dBFS, ratio 4, knee 6 dB. The gain envelope is output/input per sample, skipping samples within 1e−3 of zero. Gate: the envelope must cross 63.2% of the change between the two static-curve gains (at the sine's RMS level) within **10% or 2 samples** of the declared time. Each plateau must end within 0.25 dB of the static curve. Time counts samples after the first sample at the new amplitude.

| Case | Tone | Declared attack / release | Before (5e139a3) | After | Allowed |
|---|---|---|---|---|---|
| 44.1 kHz | 100 Hz | 10 / 150 ms | 18.118 ✗ / 164.444 ms | 9.660 / 153.968 ms | 1.0 / 15 ms |
| 44.1 kHz | 1 kHz | 10 / 150 ms | 18.073 ✗ / 161.270 ms | 10.023 / 150.431 ms | 1.0 / 15 ms |
| 48 kHz | 100 Hz | 10 / 150 ms | 18.125 ✗ / 164.438 ms | 9.667 / 153.958 ms | 1.0 / 15 ms |
| 48 kHz | 1 kHz | 10 / 150 ms | 18.062 ✗ / 161.271 ms | 10.021 / 150.417 ms | 1.0 / 15 ms |
| 96 kHz | 100 Hz | 10 / 150 ms | 18.125 ✗ / 164.448 ms | 9.677 / 153.969 ms | 1.0 / 15 ms |
| 96 kHz | 1 kHz | 10 / 150 ms | 18.073 ✗ / 161.271 ms | 10.010 / 150.427 ms | 1.0 / 15 ms |
| 48 kHz default | 100 Hz | 18 / 160 ms | 26.333 ✗ / 174.146 ms | 18.062 / 163.542 ms | 1.8 / 16 ms |
| 48 kHz default | 1 kHz | 18 / 160 ms | 26.312 ✗ / 171.229 ms | 18.021 / 160.396 ms | 1.8 / 16 ms |
| 48 kHz fastest | 100 Hz | 7.5 / 25 ms | 15.188 ✗ / 36.812 ✗ ms | 7.854 / 25.083 ms | 0.75 / 2.5 ms |
| 48 kHz fastest | 1 kHz | 7.5 / 25 ms | 15.354 ✗ / 36.667 ✗ ms | 7.521 / 25.021 ms | 0.75 / 2.5 ms |
| 8 kHz slow | 100 Hz | 100 / 2000 ms | 107.750 / 2045.250 ms | 100.125 / 2038.375 ms | 10 / 200 ms |
| 8 kHz slow | 1 kHz | 100 / 2000 ms | 107.625 / 2012.375 ms | 100.125 / 2002.750 ms | 10 / 200 ms |

Before: 12 of 24 transitions failed. After: 24 of 24 pass. The worst case is the 100 Hz attack at 7.5 ms, at +4.7%. The 100 Hz plateaus end 0.13–0.21 dB below the static curve because of the detector's 200 Hz ripple. The "before" column runs the same settings on the old build, where 7.5/25 ms was a valid but uncompensated setting.

## Compressor distortion (`DSP-COMP-THD-001`)

The signal is a steady 0.5-amplitude sine at 48 kHz, threshold −18 dBFS, ratio 4, knee 6 dB. THD+N is the residual after a least-squares fit of DC plus the fundamental, measured over the last second of 2.5 s. The baseline is the same measurement on the 5e139a3 binary.

Limit: **at most +0.5 dB** above the baseline for the same role (default, fastest). The design is meant to keep distortion unchanged at the default and lower it at the fastest setting, so any measurable rise means the map or the defaults drifted. 0.5 dB leaves room only for the small difference between the 18/160 default and the old 10/150 smoothing times. It is far below the rise from keeping 10/150 as overall-response defaults (+2.2 dB at 82–100 Hz in a scalar model; not run on the product) and the +20 to +44 dB of the rejected design.

| Role | Tone | 5e139a3 (10/150; 0.1/10) | 53370af, rejected (10/150; 0.1/10) | This design (18/160; 7.5/25) | Change vs 5e139a3 |
|---|---|---|---|---|---|
| default | 82 Hz | 0.02948% | 0.38347% | 0.02966% | +0.05 dB |
| default | 100 Hz | 0.01982% | 0.31448% | 0.01994% | +0.05 dB |
| default | 1 kHz | 0.00021% | 0.03161% | 0.00021% | +0.08 dB |
| fastest | 82 Hz | 0.55149% | 5.76573% | 0.34505% | −4.07 dB |
| fastest | 100 Hz | 0.38291% | 5.01791% | 0.23217% | −4.35 dB |
| fastest | 1 kHz | 0.00417% | 0.62311% | 0.00238% | −4.88 dB |

Steady gain on the 1 kHz sine is −6.745 dB at default, the same as 5e139a3. The rejected build gave −8.125 dB.

`DSP-COMP-AGREEMENT-001` is a separate check against `compressor_reference`, a Python re-implementation of the product recurrence that reads the same timing map. It shows only that the native build and the Python model agree: worst whole-curve error 5.24e−7 dB (gate 0.25 dB), identical crossings. `DSP-COMP-STATIC-001` (DC, hard knee, at 7.5/25 ms): −6 dBFS gives −9.0000 dB against −9.0000 dB expected (gate 0.25 dB).

## Meters (`IO-METER-ACCURACY-001`, `IO-DECODE-*`)

Gate: ±0.1 dB against references computed from the decoded samples.

| Case | Field | Rate, channels | Interval | Reference | Error |
|---|---|---|---|---|---|
| mono-floor | RMS, peak | 8 kHz, 1 | [0, 1025) | −79.990 dBFS | +2.7e−11 dB |
| stereo-asymmetric | RMS | 192 kHz, 2 | [0, 2051) | −8.367 dBFS | +3.9e−15 dB |
| stereo-asymmetric | peak | 192 kHz, 2 | [0, 2051) | −1.160 dBFS | 0 dB |
| selected-dry (CLI compare) | RMS | 48 kHz, 2 | [1019, 2052) | −79.947 dBFS | +8.1e−12 dB |
| selected-wet (32-sample delay) | RMS | 48 kHz, 2 | [1051, 2084) | −79.861 dBFS | −2.5e−11 dB |
| selected-wet (32-sample delay) | peak | 48 kHz, 2 | [1051, 2084) | −76.944 dBFS | −2.5e−11 dB |

The selected fixtures are 0.25–0.75 amplitude just outside both ends of the interval.

## Desktop streamed-selection meters (`scripts/test-streamed-meters.ps1`)

This uses the real app (`--web-ui-test`, all stages off) on a 121 s PCM16 fixture from `evals/streamed_meters.py`. The fixture plays a 0.25/0.125 tone until the late selection starts at sample 5778960, and the last frame before that point is full height. Inside the selection the level is about −60 dBFS, and the final frame is 0.125. If the selection started one sample early, RMS would read +4.84 dB and peak +6.02 dB. If it ended one sample short, RMS would read −3.12 dB and peak −41.88 dB. The script checks both shifts on every run. Gate: ±0.1 dB.

| Phase | Field | Interval | Reference | Error |
|---|---|---|---|---|
| initial (whole file) | dry RMS, wet RMS | [0, 5808000) | −17.114 dBFS | −1.5e−14 dB |
| initial (whole file) | wet peak | [0, 5808000) | −12.041 dBFS | 0 dB |
| late | dry RMS, wet RMS | [5778960, 5808000) | −61.828 dBFS | −2.7e−12 dB |
| late | wet peak | [5778960, 5808000) | −18.062 dBFS | 0 dB |
| after −3 dB output edit | dry RMS | [5778960, 5808000) | −61.828 dBFS | −2.7e−12 dB |
| after −3 dB output edit | wet RMS | [5778960, 5808000) | −64.828 dBFS | −1.8e−7 dB |
| after −3 dB output edit | wet peak | [5778960, 5808000) | −21.062 dBFS | −2.5e−7 dB |

## Declared delay (`CMP-DELAY-DECLARED-001`, `scripts/test-delay-mutation.py`)

Seeded stereo noise over [100, 8000). With the correct declared delay, the residual must be exactly zero.

| Delay | Residual RMS with correct delay | Residual RMS with delay − 1 |
|---|---|---|
| 0 | 0 | — |
| 1 | 0 | 0.371122 |
| 32 | 0 | 0.371122 |

Mutation: the script inserts `if(latency==32)++latency;` into `compareAligned` in `libs/analysis/src/Analysis.cpp` and rebuilds the CLI. The exact-null gate then fails with residual 0.371131. On the normal build and on the rebuilt restored source, the check passes. The script restores the source byte for byte and refuses to run if that file has local changes.
