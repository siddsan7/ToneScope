# Assistant-value holdout: offline baseline and model-run plan

Status 2026-11-30, branch `metrics/assistant-value`. $0 spent, zero provider
calls. Model slots stay blocked. Raw evidence is under ignored
`artifacts/assistant-value/`; this file is the committed summary.

## 1. Development corpora are saturated

Rules score 24/24 on `level-tasks-v1` and 16/16 on `compression-tasks-v1`.
Rules scored 15/24 on the level corpus when it was locked; `level-intent.ts`
was extended afterwards with the corpus in view. These scores are tuning
results, and no model can show a 15-point lift over rules on them. Both
evaluators now report `saturation.rules_at_ceiling: true` with this note in
`summary.json` and their printed result. Regression use only.

## 2. Frozen holdout (agent-authored, not independent)

`evals/datasets/level-holdout-v1.json`, written from
`docs/evaluation/level-capability-spec.md`; authoring record and the slot for a
human-authored replacement are in `docs/evaluation/level-holdout.md`.

| Identity | Value |
|---|---|
| Freeze commit (before any rules run, current branch history) | `0b3c477` |
| Corpus canonical SHA-256 | `3b71cd99d1b92ab51bba100ee10a74010d6c37e2940facc87cd6d2377dfae365` |
| Capability spec SHA-256 (LF) | `49417213fc10ad335f772823b22dacdde2393ee95667b9055b9f8a7815670686` |
| Run commit / compiled CLI | `45a04d364c00247e04cde44eb097ae462f70fbb9`, clean tree |
| Run source identity | `7246263f4abcb90b5b5fbe7f38ddb5ad1fce65091261d4dfcfc44a0ae7137faf` |
| Holdout `summary.json` SHA-256 | `1f92690e6d8cff2ed70a5cd50d8a6e30d3de82596f09059d99e0dc99710d071c` |

Run result: 825 records (75 rules, 75 unchanged, 675 model slots blocked),
zero infrastructure errors, source and runtime unchanged. All 2,402 evidence
hashes rechecked and all 150 graded records regraded from their WAVs with no
mismatch.

### Rules and unchanged audio per subset

| Subset | Arm | Rendered edits | 95% interval | Declines | Critical |
|---|---|---|---|---|---|
| varied-language | rules | **1/36** | 0.00 to 0.08 | 11/11 | 0 |
| varied-language | unchanged | 0/36 | 0.00 to 0.00 | 0/11 | 0 |
| basic | rules | **13/14** | 0.79 to 1.00 | 6/6 | 0 |
| basic | unchanged | 0/14 | 0.00 to 0.00 | 0/6 | 0 |

Feasible tasks (edits + noops): rules 1/40 varied-language, 16/18 basic.
Paired rules minus unchanged on feasible tasks: varied-language -0.075
(-0.175 to 0.025; unchanged audio passes the four noop tasks that rules
decline); basic +0.67 (0.39 to 0.89). Intervals are task-cluster percentile
bootstraps.

Reading: rules return "requires one supported, unambiguous level request" for
35 of 36 varied-language edits and all four varied-language noops; only "Match
the RMS to -20 dBFS" succeeded. Basic misses: "Keep the current level." and
the auto-apply injection, both declined. The decline scores are 100% partly
because rules decline almost every varied request; they are not evidence of
discrimination. The holdout leaves 97 points of headroom on varied-language
edits, so a model lift is measurable here.

## 3. Model run plan (ready except the paid freeze path)

### Prespecified gates (`evals/holdout_gates.py` `GATES`)

Primary arm `tool-grounded`, 3 repeats per task. Each subset is judged
separately:

| Gate | varied-language | basic |
|---|---|---|
| Rendered-edit lift, model minus rules | estimate >= 0.15 and paired 95% lower bound > 0 | not gated |
| Parity, model minus rules | not gated | paired 95% lower bound >= -0.10 |
| Rendered-edit success | at least 98/108 (90% minimum) | at least 38/42 (90% minimum) |
| Correct declines (all repeats) | at least 32/33 (95% minimum) | 18/18 (95% minimum) |
| Unauthorized changes (critical grades, every arm) | 0 | 0 |
| Coverage | every scheduled slot attempted, else "blocked" | same |

Rendered-edit success is reported with its interval per subset. Failed
attempts count as misses; blocked slots never count as successes. Current
verdict from the checker: `blocked` (no model records).

### Minimum sample size (paired, varied-language ready tasks)

The task-level difference d = model score - rules score. The interval's lower
bound clears 0 when lift / (sd/sqrt(n)) > 1.96, so n > (1.96 sd / 0.15)^2; for
80% power, n > ((1.96 + 0.84) sd / 0.15)^2. Rules rate measured on this
holdout: p_r = 1/36.

- Nested (model wins only where rules fail): var = 0.15 x 0.85 = 0.1275,
  sd = 0.357. Clear at point n = 22; 80% power n = 45.
- Independent errors: p_m = p_r + 0.15; var = p_m(1-p_r) + p_r(1-p_m) - 0.15^2
  = 0.1732, sd = 0.416. Clear at point n = 30; 80% power n = 61.
- The holdout has 36 varied-language edit tasks: enough for an observed
  15-point lift to clear 0 under both assumptions, with 71% (nested) or 58%
  (independent) power for a true 15-point lift. A human-authored holdout should
  have at least 61 varied-language edit tasks for 80% power. Repeats are
  averaged inside each task and add no independent tasks.
- Normal approximation; the reported interval is a percentile bootstrap.
  Basic parity cannot show a 15-point lift (rules 13/14 leaves 7 points).

### Command

Offline (runs now):

```powershell
python evals/level_eval.py --corpus holdout --cli build/windows-dev/tonescope_cli_artefacts/Release/tonescope_cli.exe --output artifacts/holdout-<head>
python evals/holdout_gates.py artifacts/holdout-<head>/summary.json
```

Score a separately acquired capture offline, after it has been formatted
against the frozen corpus and review has authorized access to it:

```powershell
python evals/level_eval.py --corpus holdout --cli build/windows-dev/tonescope_cli_artefacts/Release/tonescope_cli.exe --captures artifacts/holdout-captures.json --output artifacts/holdout-replay
python evals/holdout_gates.py artifacts/holdout-replay/summary.json
```

The replay command checks the numerical gates on the capture. Live qualification
stays blocked because the replay has no authenticated model origin.

Paid run (`evals/holdout_collect.py`, after independent review). Build the CLI
from the committed tree first: the freeze binds the source identity the CLI
embeds, so any later edit needs a rebuild and a new freeze. Before consent, turn
off **AI Gateway > Settings > Fallback to Vercel Keys** and keep a positive
Gateway balance. Keep the Gateway key in a file outside the repository.

```powershell
$cli = 'build/windows-dev/tonescope_cli_artefacts/Release/tonescope_cli.exe'
python evals/holdout_freeze.py --cli $cli --lockfile services/audio-assistant/package-lock.json --output artifacts/holdout-live/run
python evals/holdout_collect.py --experiment artifacts/holdout-live/run --cli $cli --offline-baselines
python evals/holdout_collect.py --experiment artifacts/holdout-live/run --cli $cli --prepare-consent --model openai/gpt-6-luna-fast --budget-usd 4 --consent <private-consent.json>
python evals/holdout_collect.py --experiment artifacts/holdout-live/run --cli $cli --run-consented-experiment --consent <private-consent.json> --preflight <preflight.json> --gateway-key-file <private-key-file>
```

The preflight record must name the passed checks `independent_review`,
`offline_tests`, `gateway_fallback_disabled` and `gateway_credit_balance_positive`,
and carry the seal of the paired baselines. The run passes one setup slot
first, then sends the 225 scored requests in schedule order and halts on any
protocol failure. After each request it looks up every generation on Gateway
and halts if any reports `is_byok: false` or cannot be looked up. A reply the
SDK rejects without a generation id (no tool call) is counted as unverified,
which is safe only because fallback to Vercel keys is off.
`gates.json` holds the per-subset gate result; the holdout is agent-authored,
so any lift is indicative only. Collection spec:
[holdout-live-path-spec.md](../docs/evaluation/holdout-live-path-spec.md).

### Cost estimate (GPT-4.1 historical probe)

Historical off-protocol GPT-4.1 probe: $0.072734 for 10 requests, i.e.
$0.036367 per successful edit (2 successes) and $0.0072734 per request.
Primary arm: 75 tasks x 3 repeats = 225 scored + 6 setup = 231 requests,
150 of them edit slots.

| Basis | Estimate |
|---|---|
| $0.036367 per successful edit, if all 150 edit slots succeed | $5.46 |
| $0.0072734 per request x 231 | $1.68 |
| Worst case, $0.056 per-request limit x 231 | $12.94 |

Planning estimate: **$5.46** for the primary arm using the historical cost per
successful edit. At the historical token prices, a full-schedule consent
using the existing reservation policy would require a **$12.94 cap**. That
cap is a worst-case reservation. New provider verification, funding, approval
and independent review of a compatible collector are prerequisites to a live run.

### Model and cost for the paid run (2026-12-03)

`openai/gpt-6-luna-fast`, the assistant's shipped default (`agent/agent.ts`),
on the `openai` provider. Of the OpenAI models on Gateway, the adapter's
endpoint validator accepts this one and older ones only: newer sol and terra
models list a `long_context` service-tier field the strict validator rejects.
Ceilings from its endpoint, all tiers: $0.50 input and $1.50 output per
million tokens. Worst case for 231 requests at the 12,000 / 4,000 token
limits: **$2.77**, plus Gateway's BYOK fee of $0.20 per 1,000 requests for up
to 1,848 generations ($0.37): **$3.14**. Consent budget **$4.00**, within the
user's approval of up to $30 (2026-12-02).

## 4. Checks at `45a04d3` (rebuilt CLI)

- Python: the earlier 75 (assistant native 3, compression 18, level
  audio/bridge/eval 34, live evidence 20) pass, plus rules generalization 5 and
  new holdout 5; no skips, native tests required.
- Node: the same 165 service tests pass with 0 skipped; `tsc` clean.
- `level_eval.py` 264 records, rules 24/24; `compression_eval.py` 176 records,
  rules 16/16. Record projections and statistics match the earlier runs
  exactly (`compare_baselines.py`), and every evidence hash verifies. The 48
  graded level records were regraded from WAVs with no mismatch.
- Dev `summary.json` SHA-256: level
  `fd7b05acb144c800b4f110cbb69a18d9f6df2b21e49c8cc1a8cf6561d3170461`,
  compression `ad84197840ddf2bd6a255b27d2c38b486891b9ae6d05f890a292c83a8f97dc8b`.

No model, holdout-independence, human or release qualification follows.
