# Unassisted task pilot: software evidence

Software checks for [the pilot protocol](unassisted-task-pilot.md), run on 2026-11-30 on one Windows 11 machine from clean commit `f373ae5e9b5597bdd26fa4a4e8bbfe1216f82d0b`. **No participant, listener, physical audio device or Audacity session was involved.** Raw logs and generated audio stay in the gitignored `artifacts/` folder. This file holds no scoring-key values.

## Check results

| Check | Result |
| --- | --- |
| Frontend tests | 22 of 22 passed |
| UI support tests | 7 of 7 passed |
| Production frontend build | passed |
| Native `ToneScope` and `tonescope_cli` build | passed, `working_tree_dirty: false` |
| Embedded comparison (both ToneScope views) | passed |
| Usability preflight | passed; H-A, C-A, H-B, C-B loaded; 8 of 8 direct assistant requests rejected; no assistant data directory; no hardware opened |
| Bundle manifest | 44 of 44 listed hashes verified |
| Regeneration into a second folder | all audio, `trials/` files and the scoring key byte-identical; 13 private JSON records differ, as they record output paths |

## Recheck on 2026-12-02

On clean integrated head `b419eb99ab9c6871eba5fa23c9b64b28cf0526eb`, the frontend passed 22/22 and UI support passed 7/7. The production frontend build, Windows configure, native desktop and CLI build, and embedded comparison passed. Both views reported 256 spectrum bins, 13.186 dB largest EQ bin change, 27.348 dB peak compressor reduction, and 0 dB at the zero threshold. The tested desktop SHA-256 was `aa01257b830f9e790161db34f021d75fcf79d6e6af6ebf25dd999150426acb72`.

The four-session preflight stopped at the first **Open ToneScope session** dialog on two runs. The Windows UI Automation helper timed out before it opened H-A, so the eight assistant requests were never reached on this head. The 8/8 result in the table above belongs to the earlier build. Use the same preflight command on a Windows desktop where dialog automation works. Logs are under `artifacts/task-audacity-rehearsal/`.

The [official Audacity 3.7.9 portable archive](https://github.com/audacity/audacity/releases/tag/Audacity-3.7.9) matched the protocol's SHA-256. The executable reported file version 3.7.9.0 and created an isolated `Portable Settings` profile. The scripting client did not get a command response and the Windows computer-use bridge was unavailable. No Audacity trial clip was imported or exported. The compressor freeze check and independent listening still block enrollment.

## Probe results

Embedded comparison on the synthetic demo, identical in both views: 256 spectrum bins, 13.188 dB largest EQ bin change, 27.345 dB peak compressor gain reduction, 0 dB at zero threshold. The gain-reduction trace is visible only in Microscope.

Compressor gain reduction measured by the preflight on the trial clips:

| Clip | Peak in loud passage | Release tail | Final quiet passage |
| --- | ---: | ---: | ---: |
| C-A | 7.34 dB | 6.22 dB | 0.02 dB |
| C-B | 11.90 dB | 10.46 dB | 0.03 dB |

The two clips differ by about 4.6 dB in peak reduction. The independent listener must judge whether their difficulty is comparable.

## Sample size

Output of `python qualification/usability/power.py` (exact McNemar, two-sided alpha 0.05, target power 0.80, 15-point true gain):

| Rates | Joint outcomes | Only Microscope | Only baseline | Pairs | Power at 5 | Power at 8 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 0.90 vs 0.75 | nested | 0.1500 | 0.0000 | 52 | 0.000 | 0.000 |
| 0.90 vs 0.75 | independent | 0.2250 | 0.0750 | 112 | 0.000 | 0.002 |
| 0.95 vs 0.80 | nested | 0.1500 | 0.0000 | 52 | 0.000 | 0.000 |
| 0.95 vs 0.80 | independent | 0.1900 | 0.0400 | 83 | 0.000 | 0.001 |
| 0.80 vs 0.65 | nested | 0.1500 | 0.0000 | 52 | 0.000 | 0.000 |
| 0.80 vs 0.65 | independent | 0.2800 | 0.1300 | 151 | 0.000 | 0.005 |
| 0.575 vs 0.425 | nested | 0.1500 | 0.0000 | 52 | 0.000 | 0.000 |
| 0.575 vs 0.425 | independent | 0.3306 | 0.1806 | 187 | 0.000 | 0.011 |

## Hashes (SHA-256)

Recordings, as frozen in `qualification/usability/stimuli.json`:

| File | SHA-256 |
| --- | --- |
| P1 `directinput_C.wav` | `8dff7e7eda6cea8223bf2db200f8da91e06fc6e633569b032b770aefa6ab5a61` |
| P2 `directinput_G.wav` | `57dc68edf8648705e7d64cfa9d5bc2bc488c67c57d663adedaaed124c0695be4` |

Participant files (`trials/`):

| File | SHA-256 |
| --- | --- |
| `H-A.wav` | `9214127901dae204e41c057cf3d28ae41715fdb3625bb92f0251ddeeacbd9c72` |
| `H-A.json` | `de45587c16780c4340c2b4ec0ed4c5dbee7ef9d41961619bed10898772f3b9a4` |
| `H-B.wav` | `7a5682d9fecdbe704c4cd544213c517ebee8e0c7a6ec48fdac858afba8d52e5c` |
| `H-B.json` | `103ddc16e843754b7ced7317b2f59087b48d086dddc66978526575f8343a1e39` |
| `C-A.wav` | `602d9043089ce942d5244e8e8a8a7d2b276995e5c5a6da2a62f60f3d91ff595b` |
| `C-A.json` | `75df4726ef4f7a961ca0d08590684f3e487df86f0544fe64a65c6b6960381296` |
| `C-B.wav` | `bd452193b496e1e28c30e40aad78c072db17b9d0eb1bf19807c2d13bd291acc1` |
| `C-B.json` | `1892f13de324bdba95aee60b4ab405ce1c64318e73454fe6b15a594543437f25` |
| `NOTICE.txt` | `701b5eb44791114f99cc5d4c911922a7e68018011b246351c289a18e08057d90` |

Build and bundle identity:

| Item | SHA-256 |
| --- | --- |
| `ToneScope.exe` | `13c0993c0adc60a4c9eb7bedfef7bd5d6e28c352abbae10d6a3ebca1bc6bfd30` |
| `tonescope_cli.exe` | `991a4a5de8e248bf53360e079dbc7dec4346b66c943fcf53def0a4349912802f` |
| Bundle `manifest.json` | `d19bd69d72f44e583deb8c3a602b01d94651c16025e38096a3e8de805f2eebe4` |
| Private scoring key | `cdcd2ef0e7aaae8ba4f2b2ac06cf9cbb19901362a74257b1578bc718dcc5b547` |
| Private desktop probe | `8a9805a1dc140117330e4a67d3756f86c17363e67d5ae133cf7047dcbf9f4a69` |
| `prepare.py` as checked out | `4c2dc7c6e99ee830dda7720f63247692fd2aec05cc82f1381ec9f1395fa6c278` |
| `stimuli.json` as checked out | `8d03e779075bb178aa2013e8f09b5e1fee2534b627b59c8cb9e3c4d35187bb9f` |

Executable hashes belong to this build; a rebuild need not match them. The two text-file hashes depend on checkout line endings.

## Reproduce

From the repository root in PowerShell, with the pinned toolchain already set up. `cmake` is the one recorded as `CMAKE_COMMAND` in `build/windows-dev/CMakeCache.txt`.

```powershell
npm.cmd --prefix apps/frontend test
node --test tests/ui/embedded-discovery.test.mjs tests/ui/assistant-state.test.mjs
npm.cmd --prefix apps/frontend run build
cmake --preset windows-dev
cmake --build --preset windows-dev --target ToneScope tonescope_cli -- /m:1 /nr:false

$env:TONESCOPE_TEST_TASK_COMPARISON = '1'
try { ./scripts/test-embedded.ps1 -Port 9517 } finally { Remove-Item Env:TONESCOPE_TEST_TASK_COMPARISON }

python qualification/usability/power.py
python qualification/usability/acquire.py --output .tools/public-corpus/pilot
python qualification/usability/prepare.py --recordings .tools/public-corpus/pilot --cli build/windows-dev/tonescope_cli_artefacts/Release/tonescope_cli.exe --output artifacts/task-study-candidates
./tests/ui/usability-preflight.ps1 -Executable build/windows-dev/ToneScope_artefacts/Release/ToneScope.exe -Bundle artifacts/task-study-candidates -Probe
```

## Not verified

Audacity 3.7.9 was not installed or run. No one has listened to the new clips: harshness localization, pick attack, audible compressor response and A/B difficulty are all unconfirmed. The frozen recordings were checked per file; the whole-archive MD5 was not, because only the needed member is downloaded.
