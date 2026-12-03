"""Holdout protocol, provider route and offline freeze schedule. No provider is loaded or called."""
from collections import Counter
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "evals"))
import holdout_freeze
from holdout_protocol import LOCK, PROTOCOL, route_errors, validate
from level_tasks import canonical_hash, load_holdout, strict_json


def relocked(folder, change):
    """Protocol copy with `change` applied and a lock that matches it, so only the content checks can fail."""
    value = strict_json(PROTOCOL.read_text(encoding="utf-8"))
    change(value)
    lock = strict_json(LOCK.read_text(encoding="utf-8"))
    lock["protocol_sha256"] = canonical_hash(value)
    protocol, locked = Path(folder) / "protocol.json", Path(folder) / "lock.json"
    protocol.write_text(json.dumps(value), encoding="utf-8")
    locked.write_text(json.dumps(lock), encoding="utf-8")
    return protocol, locked


def synthetic_tasks():
    return [{"key": "holdout-" + t["task_id"], "subset": t["subset"], "input": {"prompt": t["prompt"]},
             "input_sha256": canonical_hash(t)} for t in load_holdout()["tasks"]]


class HoldoutProtocol(unittest.TestCase):
    def test_frozen_protocol_counts_and_route(self):
        result = validate()
        self.assertEqual((result["scored_requests"], result["maximum_requests"], result["maximum_generations"]), (225, 231, 1848))
        self.assertFalse(result["live_authorized"])
        self.assertEqual(result["provider_route"]["provider_slug"], "openai")
        self.assertEqual(result["provider_route"]["fallback_to_vercel_keys"], "disabled")

    def test_changed_protocol_holdout_gates_or_route_is_rejected(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "artifacts") as tmp:
            changed = Path(tmp) / "changed.json"
            value = strict_json(PROTOCOL.read_text(encoding="utf-8"))
            value["schedule"]["setup_requests"] = 7
            changed.write_text(json.dumps(value), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "protocol digest mismatch"):
                validate(changed)
            cases = (
                (lambda v: v["provider_route"].update(provider_slug="azure"), "provider route drift"),
                (lambda v: v["provider_route"].update(fallback_to_vercel_keys="enabled"), "provider route drift"),
                (lambda v: v.update(gates_sha256="0" * 64), "holdout gates drift"),
                (lambda v: v["holdout"].update(corpus_sha256="0" * 64), "holdout identity mismatch"),
                (lambda v: v["schedule"].update(scored_requests=168), "denominator mismatch"),
                (lambda v: v["limits"].update(tool_calls=9), "production limits drift"),
                (lambda v: v.update(live_authorized=True), "cannot authorize"),
                (lambda v: v.update(note="unvalidated field"), "service does not accept"),
            )
            for change, message in cases:
                with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                    validate(*relocked(tmp, change))
            corpus = load_holdout()
            corpus["tasks"][0]["prompt"] += " changed"
            holdout = Path(tmp) / "holdout.json"
            holdout.write_text(json.dumps(corpus), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "corpus digest mismatch"):
                validate(holdout=holdout)

    def test_route_admits_only_openai_models_on_the_openai_provider(self):
        self.assertEqual(route_errors("openai/gpt-6-luna-fast", "openai"), [])
        self.assertEqual(route_errors("openai/gpt-4.1-mini", "azure"), ["provider_not_openai"])
        self.assertEqual(route_errors("anthropic/claude-sonnet-5-5", "openai"), ["model_creator_not_openai"])
        self.assertEqual(route_errors("anthropic/claude-sonnet-5-5", "anthropic"), ["model_creator_not_openai", "provider_not_openai"])
        self.assertEqual(route_errors("openai", "openai"), ["model_creator_not_openai"])

    def test_schedule_fixes_exactly_231_admissions(self):
        protocol = strict_json(PROTOCOL.read_text(encoding="utf-8"))
        tasks = synthetic_tasks()
        rows = holdout_freeze.schedule(tasks, protocol)
        self.assertEqual(len(rows), 75 * 5)
        self.assertEqual(Counter(r["arm"] for r in rows), {"unchanged": 75, "rules": 75, "model": 225})
        self.assertEqual(Counter(r["subset"] for r in rows if r["arm"] == "model"), {"varied-language": 153, "basic": 72})
        setup = {"key": "setup-noop", "input": {"prompt": "Leave it as it is."}}
        reserved = holdout_freeze.reserved_requests(setup)
        entries = holdout_freeze.admissions([*tasks, setup], rows, reserved)
        holdout_freeze.check_admissions(entries, protocol)
        self.assertEqual(Counter(a["role"] for a in entries), {"scored": 225, "setup": 6})
        self.assertEqual(entries, sorted(entries, key=lambda a: a["request_id"]))
        with self.assertRaisesRegex(ValueError, "every holdout task once"):
            holdout_freeze.schedule(tasks[:-1] + tasks[:1], protocol)
        with self.assertRaisesRegex(ValueError, "admission role counts"):
            holdout_freeze.check_admissions(entries[:-1], protocol)

    def test_native_freeze_seals_and_detects_tamper(self):
        cli = os.environ.get("TONESCOPE_TEST_CLI")
        if not cli:
            self.skipTest("set TONESCOPE_TEST_CLI to the native tonescope_cli")
        with tempfile.TemporaryDirectory(dir=ROOT / "artifacts") as tmp:
            out = Path(tmp) / "freeze"
            args = type("Args", (), {"cli": Path(cli), "output": out,
                                     "lockfile": ROOT / "services/audio-assistant/package-lock.json"})
            seal = holdout_freeze.freeze(args)
            self.assertEqual((seal["tasks"], seal["scheduled_rows"], seal["actual_model_calls"]), (75, 375, 0))
            manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
            holdout_freeze.verify_manifest(out, manifest)
            baseline = out / manifest["tasks"][0]["input"]["baseline"]
            with open(baseline, "ab") as handle:
                handle.write(b"\0")
            with self.assertRaisesRegex(ValueError, "frozen artifact tamper"):
                holdout_freeze.verify_manifest(out, manifest)
            with self.assertRaisesRegex(ValueError, "fresh_output_required"):
                holdout_freeze.freeze(args)


if __name__ == "__main__":
    unittest.main()
