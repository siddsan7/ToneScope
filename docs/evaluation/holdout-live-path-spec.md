# Holdout freeze and collector path

Status: implemented, pending independent review before any consent or paid
call. Protocol `evals/holdout_protocol.json` (checked by
`evals/holdout_protocol.py`), offline freeze `evals/holdout_freeze.py`, service
policy in `live-policy.ts` and `live-admission.ts`, collector
`evals/holdout_collect.py`. The reviewed `tonescope-live-v1` path
(`live_freeze.py`, `live_collect.py`, `live_protocol.json`) is unchanged.

## Why

The existing paid path is bound to protocol v1: 24 development level + 16
development compression + 16 private transfer tasks, 180 slots, v1 claim gates.
It cannot schedule the 75-task level holdout.
The service policy accepts only the current live protocol hash and at most
180 requests and 1,440 generations. Its admission guard allows at most
168 scored requests. The proposed packet requires 231 requests (225 scored
and six setup), with up to 1,848 generations under the same per-request cap.
The collector also enforces a fully funded worst-case reservation.

## What the new path must bind

1. **Protocol** `evals/holdout_protocol.json` (`protocol_id`
   `tonescope-holdout-v1`, `live_authorized: false`) with its own lock. Same
   per-request limits as v1 (8 tool calls, 3 candidates, 30 s render, 60 s
   wall, 12,000 input / 4,000 output tokens).
2. **Holdout identity**: the lock's `corpus_sha256`
   `3b71cd99d1b92ab51bba100ee10a74010d6c37e2940facc87cd6d2377dfae365` and
   `capability_spec_sha256`
   `49417213fc10ad335f772823b22dacdde2393ee95667b9055b9f8a7815670686`, read
   through `load_holdout()`. Refuse any other corpus.
3. **Subsets**: every slot carries its task's `subset`; reports keep
   varied-language and basic separate (as `level_eval.py --corpus holdout` does).
4. **Slots**: primary arm `tool-grounded`, 75 tasks x 3 repeats = 225 scored
   requests, plus 6 setup slots; no retries; one admission per slot. Optional
   secondary arms (`single-model-no-tools`, `grounding-disabled`) only as a
   separately consented second packet.
5. **Paired baselines**: rules and unchanged audio from the same binary and
   source identity, sealed in the freeze before consent.
6. **Gates**: exactly `evals/holdout_gates.py` `GATES` (lift >= 0.15 with
   paired 95% lower bound > 0 on varied-language rendered edits; basic parity
   lower bound >= -0.10; rendered-edit success >= 90% and declines >= 95%
   per subset; zero critical grades;
   full coverage). Gate values are hashed into the manifest.
7. **Consent digest**: canonical bytes binding the manifest hash, protocol
   hash, binary/source/adapter identities, model id, verified price per
   million tokens, ledger cap and per-request reservation. Same exact-bytes
   rule as v1 (no digest rebuilt from parsed doubles).
8. **Ledger**: a fresh experiment identity and its own cap; no transfer of
   funds from v1 ledgers.
9. **Output**: bind service provenance, ledger, and independent grades to every
   scheduled slot. Apply the same numerical gates after that verification.
   The offline capture checker reports a dry-run result and leaves the live
   qualification verdict blocked. Use the human-authored replacement for an
   independence claim.
10. **Provider route**: an `openai/...` model routed only to the `openai`
   provider through AI Gateway, billed to the team's stored OpenAI key (BYOK).
   Earlier v1 runs used the `azure` provider, which a stored OpenAI key does not
   cover. Gateway retries a failed BYOK request on Vercel's keys and bills
   Gateway credits unless the team turns off **Fallback to Vercel Keys**; a
   provider restriction does not stop that fallback. Before consent, that
   setting must be off. During collection, each generation's
   `GET https://ai-gateway.vercel.sh/v1/generation?id=...` must report
   `is_byok: true`, otherwise collection halts. A reply the SDK rejects without
   a generation id is counted as unverified, so the preflight must record
   fallback as disabled. Gateway still needs a positive
   credit balance for BYOK requests and charges $0.20 per 1,000 requests with
   fallback off. Source: Vercel AI Gateway BYOK and pricing documentation,
   read 2026-12-02.

## Required tests before review

Refuses a changed holdout or spec; schedules exactly 231 admissions; never
loads a provider without the live flag, consent and preflight; per-subset
report matches `holdout_gates.py` on synthetic records; v1 tests unchanged.
