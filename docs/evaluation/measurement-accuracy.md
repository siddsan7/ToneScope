# Measurement accuracy evidence

Results from commit `53370af` (clean tree, Windows, MSVC Release, pinned CMake and Faust 2.88.0). Raw WAVs, logs and JSON stay in ignored `artifacts/`; this page keeps the per-check values, tolerances and commands to reproduce them. These are software checks only. They say nothing about audio hardware, perceived loudness or true peak.

## Reproduce

```powershell
$cli = 'build/windows-dev/tonescope_cli_artefacts/Release/tonescope_cli.exe'
python evals/run.py --suite contracts   --cli $cli --output artifacts/eval/contracts
python evals/run.py --suite dsp         --cli $cli --output artifacts/eval/dsp
python evals/run.py --suite integration --cli $cli --output artifacts/eval/integration
./scripts/test-streamed-meters.ps1 -BuildRoot build/windows-dev        # desktop, hardware-free
python scripts/test-delay-mutation.py --build-dir build/windows-dev    # rebuilds the CLI three times
```

Values below are in each case's `metrics.json` (`evals/run.py`), `artifacts/streamed-meters/metrics.json` and `artifacts/delay-mutation/evidence.json`.

## Compressor timing against the declared controls (`DSP-COMP-TIMING-001`)

Mono DC steps 0.02 → 0.5 → 0.02 (−34 → −6 → −34 dBFS), threshold −18 dBFS, ratio 4, knee 6 dB. The oracle uses only the static curve (`evals/oracles.py`) and the definition of a time constant: the dB gain must reach 63.2% of the change between the two static-curve gains within **10% or 2 samples** of the declared time, and each plateau must end within 0.25 dB of the static curve. Time counts samples after the first sample at the new level.

| Case | Transition | Declared | Before (5e139a3) | After (53370af) | Error after | Allowed |
|---|---|---|---|---|---|---|
| 44.1 kHz | attack | 10 ms | 16.349 ms ✗ | 9.977 ms | −1 sample | 44.1 samples |
| 44.1 kHz | release | 150 ms | 164.376 ms | 149.977 ms | −1 sample | 661.5 samples |
| 48 kHz | attack | 10 ms | 16.333 ms ✗ | 9.979 ms | −1 sample | 48 samples |
| 48 kHz | release | 150 ms | 164.375 ms | 149.979 ms | −1 sample | 720 samples |
| 96 kHz | attack | 10 ms | 16.354 ms ✗ | 9.990 ms | −1 sample | 96 samples |
| 96 kHz | release | 150 ms | 164.385 ms | 149.990 ms | −1 sample | 1440 samples |
| 48 kHz fast | attack | 0.1 ms | 4.562 ms ✗ | 0.083 ms | −0.8 sample | 2 samples |
| 48 kHz fast | release | 10 ms | 27.104 ms ✗ | 9.979 ms | −1 sample | 48 samples |
| 8 kHz slow | attack | 100 ms | 105.875 ms | 99.875 ms | −1 sample | 80 samples |
| 8 kHz slow | release | 2000 ms | 2013.375 ms | 1999.250 ms | −6 samples | 1600 samples |

Before: 5 of 10 transitions failed. The cause was a fixed 10 ms energy integrator ahead of the knee. After: 10 of 10 pass. Plateau ends are within 0.003 dB of the static curve.

`DSP-COMP-AGREEMENT-001` is a separate check against `compressor_reference`, a Python re-implementation of the product recurrence. It shows only that the native build and the Python model agree: worst whole-curve error 5.15e−7 dB (gate 0.25 dB), crossings within 1 sample. `DSP-COMP-STATIC-001` (DC, hard knee): −6 dBFS gives −9.0000 dB against −9.0000 dB expected (gate 0.25 dB).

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
