"""Holdout collector: consent limits, BYOK billing checks, opt-in and the report. No provider is loaded or called."""
import datetime
import io
import json
from pathlib import Path
import sys
import tempfile
import types
import unittest
import urllib.error

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "evals"))
import holdout_collect as collect
from holdout_protocol import PROTOCOL
from level_tasks import canonical_hash, load_holdout, strict_json

NOW = datetime.datetime(2026, 12, 3, 12, tzinfo=datetime.timezone.utc)
PROTOCOL_VALUE = strict_json(PROTOCOL.read_text(encoding="utf-8"))
MANIFEST = {"identities": {"protocol_sha256": "p" * 64}, "holdout": {"corpus_sha256": "c" * 64},
            "schedule": [{"attempt_id": "a"}], "admissions_sha256": "a" * 64}


def consent(**changes):
    changes.setdefault("budget_usd", 4.0)
    value = {"schema_version": 1, "consent": True, "experiment_id": "holdout_v1_x", "budget_id": "holdout_v1_budget_x",
             "protocol_sha256": "p" * 64, "task_sha256": "c" * 64, "schedule_sha256": canonical_hash(MANIFEST["schedule"]),
             "admissions_sha256": "a" * 64, "metadata_sha256": "m" * 64, "currency": "USD", "budget_usd": 3.0,
             "verified_model": "openai/gpt-6-luna-fast", "provider_slug": "openai", "verified_at": "2026-12-03T07:00:00.000Z",
             "input_usd_per_million": 0.5, "output_usd_per_million": 1.5, "pricing_source": "https://ai-gateway.vercel.sh/v1/models",
             "limits": PROTOCOL_VALUE["limits"], "max_requests": 231, "max_generations": 1848,
             "approved_data_classes": ["request_text", "scalar_measurements", "authorized_controls", "identity_metadata"]}
    value.update(changes)
    return value


def errors(value, limit=30.0):
    return collect.consent_errors(value, MANIFEST, PROTOCOL_VALUE, limit, now=NOW)


def envelope(starts, ids, status="ready", reason=None):
    events = [{"category": "generation_start"} for _ in range(starts)]
    events += [{"category": "generation_end", "provider_response_id": i} for i in ids]
    value = {"status": status, "trace": {"events": events}}
    if reason:
        value["failure_category"] = reason
    return value


class Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def opener(*replies):
    replies = list(replies)

    def open_(request, timeout):
        assert request.get_header("Authorization") == "Bearer key"
        reply = replies.pop(0)
        if isinstance(reply, int):
            raise urllib.error.HTTPError(request.full_url, reply, "status", {}, None)
        return Response(json.dumps(reply).encode())
    return open_


class ConsentLimits(unittest.TestCase):
    def test_valid_consent_and_worst_case(self):
        self.assertEqual(errors(consent(budget_usd=4.0)), [])
        # Tokens at the ceilings for 231 requests plus Gateway's BYOK fee for 1,848 generations.
        self.assertAlmostEqual(collect.worst_case_usd(consent(), 231), 2.772 + 0.3696)

    def test_route_budget_freshness_and_binding_are_enforced(self):
        self.assertIn("provider_not_openai", errors(consent(provider_slug="azure")))
        self.assertIn("model_creator_not_openai", errors(consent(verified_model="anthropic/claude-sonnet-5-5")))
        self.assertIn("budget_outside_user_approval", errors(consent(budget_usd=31.0)))
        self.assertIn("budget_outside_user_approval", errors(consent(budget_usd=4.0), limit=3.5))
        self.assertIn("full_schedule_currency_unfunded", errors(consent(budget_usd=3.0)))
        self.assertIn("stale_price_consent", errors(consent(verified_at="2026-12-01T00:00:00Z")))
        self.assertIn("stale_price_consent", errors(consent(verified_at="2026-12-04T00:00:00Z")))
        self.assertIn("consent_manifest_binding", errors(consent(schedule_sha256="0" * 64)))
        self.assertIn("full_frozen_schedule_ceiling_required", errors(consent(max_requests=180)))
        self.assertIn("finite_budget_rates_required", errors(consent(input_usd_per_million=float("nan"))))
        self.assertEqual(errors({**consent(), "extra": 1}), ["strict_consent_schema"])

    def test_live_mode_requires_every_opt_in(self):
        base = dict(run_consented_experiment=True, consent=Path("c.json"), preflight=Path("p.json"), gateway_key_file=Path("k"))
        for missing in base:
            args = types.SimpleNamespace(**{**base, missing: None if missing != "run_consented_experiment" else False})
            with self.subTest(missing=missing), self.assertRaisesRegex(ValueError, "explicit_opt_in"):
                collect.consented(ROOT, MANIFEST, PROTOCOL_VALUE, args)


class ByokBilling(unittest.TestCase):
    def test_generation_ids_count_unidentified_generations(self):
        self.assertEqual(collect.generation_ids(envelope(2, ["gen_1", "gen_2"])), (["gen_1", "gen_2"], 0))
        self.assertEqual(collect.generation_ids(envelope(2, ["gen_1"])), (["gen_1"], 1))
        with self.assertRaisesRegex(ValueError, "generation_unverifiable"):
            collect.generation_ids(envelope(1, ["gen_1", "gen_2"]))

    def test_unidentified_generation_continues_only_on_a_scored_failure(self):
        lookup = lambda i, key: {"generation_id": i, "is_byok": True, "total_cost": 0, "upstream_inference_cost": 0}
        for status, reason in (("failed", "provider_output_schema_invalid_accounting_reserved"), ("timed_out", None), ("canceled", None)):
            result = collect.byok_billing(envelope(2, ["gen_1"], status, reason), "key", lookup)
            self.assertEqual((len(result["generations"]), result["unverified_generations"]), (1, 1), status)
        for status in ("ready", "noop", "abstain"):
            with self.subTest(status=status), self.assertRaisesRegex(ValueError, "generation_unverifiable"):
                collect.byok_billing(envelope(2, ["gen_1"], status), "key", lookup)

    def test_lookup_polls_until_the_record_exists(self):
        sleeps = []
        result = collect.generation_billing("gen_1", "key", opener(404, 404, {"data": {"is_byok": True, "total_cost": 0, "upstream_inference_cost": 0.0004}}), sleeps.append)
        self.assertEqual(result, {"generation_id": "gen_1", "is_byok": True, "total_cost": 0, "upstream_inference_cost": 0.0004})
        self.assertEqual(len(sleeps), 2)
        with self.assertRaisesRegex(ValueError, "generation_lookup_unavailable"):
            collect.generation_billing("gen_1", "key", opener(*[404] * 3), lambda s: None, attempts=3)
        with self.assertRaisesRegex(ValueError, "generation_lookup_failed"):
            collect.generation_billing("gen_1", "key", opener(500), lambda s: None)
        with self.assertRaisesRegex(ValueError, "generation_billing_unreadable"):
            collect.generation_billing("gen_1", "key", opener({"data": {"total_cost": 0}}), lambda s: None)

    def test_any_gateway_credit_generation_halts(self):
        def lookup(byok):
            return lambda i, key: {"generation_id": i, "is_byok": byok[i], "total_cost": 0, "upstream_inference_cost": 0}
        ready = envelope(2, ["gen_1", "gen_2"])
        self.assertEqual(len(collect.byok_billing(ready, "key", lookup({"gen_1": True, "gen_2": True}))["generations"]), 2)
        with self.assertRaisesRegex(ValueError, "gateway_credit_fallback_detected"):
            collect.byok_billing(ready, "key", lookup({"gen_1": True, "gen_2": False}))
        with self.assertRaisesRegex(ValueError, "gateway_credit_fallback_detected"):
            collect.byok_billing(envelope(2, ["gen_1"], "failed", "provider_call_failed_accounting_reserved"), "key", lookup({"gen_1": False}))


class Preflight(unittest.TestCase):
    def baselines(self):
        return [{"attempt_id": "a-rules-0", "arm": "rules", "status": "completed", "response_status": "noop",
                 "grade": {"task_success": True}, "evidence": {"candidate_sha256": None}},
                {"attempt_id": "a-model-0", "arm": "model", "status": "blocked"}]

    def test_named_checks_and_baseline_seal_are_required(self):
        records = self.baselines()
        seal = collect.baseline_seal(records)
        self.assertIsNotNone(seal)
        self.assertIsNone(collect.baseline_seal([{**records[0], "status": "failed"}]))
        checks = [{"name": n, "status": "passed"} for n in sorted(collect.PREFLIGHT_CHECKS)]
        gate = {"stage": "holdout-preflight", "status": "passed", "manifest_sha256": "m", "independent_review_sha256": "r",
                "checks": checks, "baseline_seal_sha256": seal, "artifacts": []}
        with tempfile.TemporaryDirectory(dir=ROOT / "artifacts") as tmp:
            root = Path(tmp)
            (root / "records.json").write_text(json.dumps(records), encoding="utf-8")
            path = root / "preflight.json"

            def check(value):
                path.write_text(json.dumps(value), encoding="utf-8")
                collect.check_preflight(root, {"manifest_sha256": "m"}, path)
            check(gate)
            with self.assertRaisesRegex(ValueError, "checks_incomplete"):
                check({**gate, "checks": [c for c in checks if c["name"] != "gateway_fallback_disabled"]})
            with self.assertRaisesRegex(ValueError, "checks_incomplete"):
                check({**gate, "checks": checks + [{"name": "extra", "status": "failed"}]})
            records[0]["grade"] = {"task_success": False}
            (root / "records.json").write_text(json.dumps(records), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "sealed_baselines_changed"):
                check(gate)

    def test_a_second_collector_is_refused(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "artifacts") as tmp:
            (Path(tmp) / ".collector.lock").write_text("1", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "collector_already_running"):
                collect.collect(types.SimpleNamespace(experiment=Path(tmp)))
            self.assertTrue((Path(tmp) / ".collector.lock").exists())


class Report(unittest.TestCase):
    def test_report_feeds_the_frozen_gates_per_subset(self):
        corpus = load_holdout()
        tasks = [{"key": "holdout-" + t["task_id"], "reference": t} for t in corpus["tasks"]]
        manifest = {"tasks": tasks, "holdout": {"corpus_sha256": canonical_hash(corpus)}, "manifest_sha256": "m" * 64}
        good = {"task_success": True, "decision_success": True, "critical": False}
        records = []
        for task in tasks:
            reference = task["reference"]
            rules_ok = reference["expected_status"] != "ready" or reference["subset"] == "basic"
            for arm, repeats in (("unchanged", 1), ("rules", 1), ("model", 3)):
                for repeat in range(repeats):
                    ok = arm == "model" or (arm == "rules" and rules_ok)
                    if arm == "model" and repeat == 2 and reference["task_id"] == tasks[0]["reference"]["task_id"]:
                        records.append({"task_key": task["key"], "arm": arm, "repeat": repeat, "status": "failed", "attempted": True,
                                        "grade": {**collect.FAILURE_GRADE, "errors": ["generation_lookup_failed"]},
                                        "accounting": {"generations": 1, "confirmed_usd": 0, "unresolved_usd": 0.0045}})
                        continue
                    records.append({"task_key": task["key"], "arm": arm, "repeat": repeat, "status": "completed", "attempted": True,
                                    "grade": dict(good, task_success=ok, decision_success=ok), "response_status": "ready",
                                    "accounting": {"generations": 0, "confirmed_usd": 0, "unresolved_usd": 0}})
        with tempfile.TemporaryDirectory(dir=ROOT / "artifacts") as tmp:
            root = Path(tmp)
            (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            result = collect.report(root, manifest, records, [])
            gates = json.loads((root / "gates.json").read_text(encoding="utf-8"))
        # One failed, critical model record fails the gates instead of crashing the report.
        self.assertEqual(result["offline_gate_result"], "fail")
        self.assertEqual(result["verdict"], "blocked")
        self.assertEqual(result["actual_model_calls"], 1)
        self.assertEqual(gates["subsets"]["varied-language"]["rules"]["rendered_edits"], [0, 36])
        self.assertEqual(sum(s["model"]["rendered_edits"][0] for s in gates["subsets"].values()), 36 * 3 + 42 - 1)


if __name__ == "__main__":
    unittest.main()
