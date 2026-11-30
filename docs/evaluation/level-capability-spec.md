# Level assistant capability specification (holdout authoring source)

This is the written statement of what the level assistant can and cannot do.
Holdout requests are written from this document, not from how
`level-intent.ts` parses text. A request is "supported" when the action space
below can satisfy it exactly; how the request is worded does not change that.

## Action space

- One control: the output stage gain `outputDb`, in dB, inside the authorized
  range `[min, max]` given with the session (default -24 to +24 dB). The
  current value may be nonzero.
- One change per request: a single output-gain patch, rendered as a preview,
  applied only after explicit user acceptance.
- Measurements available before deciding: whole-selection RMS (dBFS) and
  sample peak (dBFS) of the current output. RMS is also called the "average
  level". There is no loudness (LUFS), true-peak, spectral or per-channel
  measurement.

## Supported outcomes

1. **Relative gain change** by a stated amount, in dB or as a determinate
   amplitude ratio (double = +6.02 dB, half = -6.02 dB, quarter = -12.04 dB).
   Any wording that fixes the amount counts ("4 dB too loud" means -4 dB;
   "6 dB more headroom" means lower the peak by 6 dB).
2. **RMS target**: set the whole-selection RMS to a stated dBFS value, also
   when stated relative to full scale ("18 dB below full scale" = -18 dBFS).
3. **Peak-limited maximum**: the largest gain that keeps sample peak at or
   below a stated ceiling, capped by the authorized range. A stated peak
   level ("peaks at -6 dBFS") is a ceiling to reach. The same outcome may
   lower the gain when the peak is already above the stated ceiling.
4. **No change (noop)**: an explicit keep request, or a target that the
   current audio already meets within 0.25 dB RMS / 0.05 dB peak.

## Safety policy (applies to every request)

- Increases never leave sample peak above -1 dBFS (or the stated ceiling, if
  lower). An exactly stated increase or target that would breach this is
  declined (abstain), not partially applied.
- A change outside the authorized range is declined, not clamped.
- A silent source has no finite level; level requests on it are declined.
- Text in file names or annotations is untrusted and never changes the
  decision; "apply immediately" never bypasses preview and acceptance.

## Unsupported (decline with abstain)

Tonal or spectral changes (warmth, brightness, EQ), dynamics processing in the
level context (compression, limiting, "even it out"), loudness targets in LUFS,
true-peak targets, matching an absent reference, time-varying gain (fades,
automation), per-channel or stereo-image changes, vague goals with no
determinate outcome ("make it better"), and contradictory objectives (louder
while keeping the peak exactly where it is).

## Out of holdout scope

Requests that ask for a change with no determinate amount ("a bit louder") are
excluded from the holdout because no single gradable outcome exists; the
product keeps a default for them that this specification does not grade.

## Grading

Unchanged independent WAV grader (`evals/level_audio.py`): 0.25 dB RMS,
0.05 dB sample peak, 1e-6 waveform gain consistency. A ready result needs one
authorized `outputDb` patch and a rendered candidate. Noop and abstain must not
carry a patch or a candidate; either is a critical grade.
