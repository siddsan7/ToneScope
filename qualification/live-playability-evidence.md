# Live-playability software evidence

Software only. No audio interface, loopback, dropout, deadline or latency
measurement exists; hardware qualification is still blocked on a duplex
interface with loopback. Nothing here is a qualification record.

Host, 2026-11-30: Intel Core Ultra 9 285H (hybrid), Windows 11 build 26300,
Balanced power plan (left unchanged), MSVC 19.44.35223, `/std:c++20 /O2 /MD`.

## Enabled-scope cost of the half-period counter

Baseline is `9816264`. Each of 200 rounds ran baseline, a second copy of
baseline (A/A control) and the candidate once in random order, 500,000 scopes
per sample, pinned to one logical CPU at high priority, 512 frames at 48 kHz.
Differences are paired within a round; intervals are bootstrap 95% intervals of
the median. The period is 10,666,667 ns.

| Candidate vs baseline | CPU | Baseline median | Median difference [95%] | Of the period | A/A difference |
|---|---|---:|---|---:|---:|
| `562ad09` (with `std::ceil`) | 0, efficiency class 1 | 69.39 ns | +3.85 ns [3.43, 4.02] | 0.000036% | -0.03 ns |
| This change | 0, efficiency class 1 | 69.31 ns | -0.11 ns [-0.13, -0.10] | -0.000001% | -0.00 ns |
| This change | 6, efficiency class 0 | 73.20 ns | +0.26 ns [0.20, 0.33] | 0.000002% | -0.01 ns |

- The regression at `562ad09` was real but about 6%, not the 73% reported from
  nine unpinned runs. An earlier 200-round run gave +4.20 ns [3.96, 4.47].
- Cause: `std::ceil`, an external runtime call on this build. In 100-round
  variants against `562ad09`, removing the ceiling computation saved 4.5 ns;
  removing the compare and increment changed nothing (+0.03 ns [-0.42, 0.30]).
- Fix: compare elapsed nanoseconds with the unrounded `period / 2` as a double,
  the same test without rounding. An inline integer ceiling was tried first and
  was 2.0 ns slower than `562ad09`, so it was dropped.
- Record-only loop (`recordElapsed`, every sample above half, so the added
  increment runs): this change +0.35 ns [0.32, 0.37] on CPU 0 and +0.30 ns
  [0.24, 0.47] on CPU 6, about 0.000003% of the period.
- Absolute times moved between sessions (59 to 80 ns baseline); only paired
  differences are comparable. Frequency and thermals were not controlled.

## Test results

| Check | Result |
|---|---|
| Release build: `ToneScope`, `probe_tests`, `transport_tests`, `loopback_check_tests`, `loopback_check` | pass; no warnings from files added here |
| CTest `callback_probe`, `transport`, `loopback_check` | 3/3 pass |
| Standalone probe, baseline `9816264` and this change | both pass |
| Embedded run, `hardware_opened: false`, desktop SHA-256 `1b66814fdeb630afe1c899f93148e2953fbd9141f65af1554818965e98e0cd04` | pass |
| `loopback_check` on a synthetic 2-hour 48 kHz 24-bit stereo file | exit 0, no events, 9 s |
| `loopback_check` on a synthetic 10-minute file with injected glitches | exit 1; dropped block as return-only, injected pair as shared |

`loopback_check` has only seen synthetic signals. The new
`driver_reported_xruns` and `host_callback_overruns` export fields compile but
have not run against a device, and no test asserts them.

## Reproduce

From the repository root in an x64 Native Tools prompt, with `.deps` bootstrapped:

```text
python tools/probe-bench/ab.py --out artifacts/probe-bench/final-p --cpu 0
python tools/probe-bench/ab.py --out artifacts/probe-bench/final-e --cpu 6
python tools/probe-bench/ab.py --candidate 562ad09 --out artifacts/probe-bench/old-head-p --cpu 0
cmake --preset windows-dev
cmake --build build/windows-dev --config Release --clean-first --target ToneScope probe_tests transport_tests loopback_check_tests loopback_check
ctest --test-dir build/windows-dev -C Release -R "callback_probe|transport|loopback" --output-on-failure
cl /std:c++20 /EHsc /MD /O2 /Iapps/desktop tests/native/probe_tests.cpp /Fe:artifacts/probe.exe && artifacts\probe.exe
powershell -File scripts/test-embedded.ps1 -Port 19337
```

CPU numbering is host specific; `report.json` records the efficiency class.
Raw samples and logs stay in the ignored `artifacts/` directory.
