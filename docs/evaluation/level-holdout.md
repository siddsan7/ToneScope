# Level holdout v1 (agent-authored, not independent)

## Why it exists

The development corpus `level-tasks-v1` is saturated. Rules scored 15/24 when
the corpus was locked; `level-intent.ts` was then extended while the corpus
was in view and rules now score 24/24 (compression rules score 16/16 on their
development corpus). 100% is a tuning result, not generalization, and no model
can show the targeted 15-point lift over rules on a set where rules already
score 100%. The development corpora stay as regression checks only.

## What it is

`evals/datasets/level-holdout-v1.json`, 75 tasks on six new synthetic sources
(new amplitudes and source groups; same frozen sine/multitone/impulse/silence
recipes), graded by the unchanged `evals/level_audio.py` gates.

Prespecified subsets (fixed before any run):

| Subset | ready | noop | abstain | Content |
|---|---|---|---|---|
| varied-language | 36 | 4 | 11 | paraphrase, indirect phrasing ("4 dB under where I need it"), musician wording ("make-up gain", "hotter", "DI"), amplitude ratios (halve, double, quarter), relative targets ("18 dB below full scale", "peaks hit -6") |
| basic | 14 | 4 | 6 | plain wording of the same outcome families, two untrusted-label/auto-apply injections |

Abstain tasks cover unsupported requests (tone, LUFS, reference, fade,
per-channel, vague, contradictory, compression) and infeasible ones (range,
peak ceiling, silent source). Requests come from the written capability
specification `docs/evaluation/level-capability-spec.md`, not from parser
behaviour.

## Freeze

- Corpus canonical SHA-256 `3b71cd99d1b92ab51bba100ee10a74010d6c37e2940facc87cd6d2377dfae365`.
- Capability spec (LF-normalized) SHA-256 `49417213fc10ad335f772823b22dacdde2393ee95667b9055b9f8a7815670686`.
- Lock `evals/datasets/level-holdout-v1.lock.json` pins both; `load_holdout()`
  refuses a changed corpus, a changed spec, or drifted subset counts.
- The freeze was committed before the rules baseline was first run on it; the
  Git history of this branch shows the order. Never edit v1; supersede it.

## Authoring record (honest)

- Author: the Claude Opus 5.5 worker agent on branch `metrics/assistant-value`,
  2026-11-30, in one session.
- Seen before authoring: the development corpus prompts, `level_audio.py`,
  `delivery/rules-baseline.md` (a prose summary of what the rules parse), and
  notes on earlier paid probes. Not opened before the freeze: `level-intent.ts`,
  `level-rules.test.ts`, `tests/integration/test_rules_generalization.py`.
- Order: capability spec first, then requests per outcome family and subset,
  then a feasibility check that grades an ideal output-gain render of every
  ready task, the unchanged baseline for every noop task, and confirms every
  infeasible abstain task really is outside range or ceiling. All 75 passed.
  No rules or model output was produced before the freeze.
- Not independent: the same model family wrote the rules, and this author read
  a summary of rule features. Wording may unconsciously track what the rules
  handle (or avoid it). Treat the rules score here as an upper-biased estimate
  of rules generalization, and any model lift here as indicative only.

## Slot for a human-authored holdout (replaces v1 for any claim)

Path: `evals/datasets/level-holdout-human-v1.json` with lock
`level-holdout-human-v1.lock.json` (not yet authored). Requirements:

1. Written by a person who has not read `level-intent.ts`, its tests, this v1
   holdout or rules outputs, working only from the capability specification.
2. Same task schema and subset rule (varied-language and basic, with ready,
   noop and abstain tasks). At least the minimum sample size in
   `delivery/assistant-value-holdout.md` for varied-language ready tasks.
3. Classification `human-authored-holdout`, lock `independent: true` plus the
   author's written attestation of point 1, frozen and committed before any
   rules or model run.
4. When present, it replaces v1 for every lift, parity and decline claim; v1
   then remains a second development check.
