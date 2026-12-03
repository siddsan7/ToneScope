"""Frozen agent-authored holdout: lock, subsets, saturation note and prespecified gates."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "evals"))
from holdout_gates import check, required_tasks
from level_eval import saturation, subset_statistics, summarize
from level_tasks import HOLDOUT_LOCK, canonical_hash, fixture_samples, load_holdout, strict_json
from oracles import sha256, write_float_wav


class HoldoutContracts(unittest.TestCase):
    def test_frozen_holdout_subsets_and_sources(self):
        corpus = load_holdout()
        lock = strict_json(HOLDOUT_LOCK.read_text())
        self.assertEqual(lock["independent"], False)
        self.assertEqual(canonical_hash(corpus), lock["corpus_sha256"])
        self.assertEqual(len(corpus["tasks"]), 75)
        self.assertTrue(all(t["subset"] in ("varied-language", "basic") for t in corpus["tasks"]))
        with tempfile.TemporaryDirectory(dir=ROOT / "artifacts") as tmp:
            for name, spec in corpus["fixtures"].items():
                path = Path(tmp) / (name + ".wav")
                write_float_wav(path, fixture_samples(spec, corpus["frames"]), corpus["sample_rate"])
                self.assertEqual(sha256(path), spec["sha256"], name)

    def test_changed_holdout_or_specification_is_rejected(self):
        corpus = load_holdout()
        with tempfile.TemporaryDirectory(dir=ROOT / "artifacts") as tmp:
            changed = copy.deepcopy(corpus)
            changed["tasks"][0]["prompt"] += " changed"
            path = Path(tmp) / "holdout.json"
            path.write_text(json.dumps(changed))
            with self.assertRaisesRegex(ValueError, "digest mismatch"):
                load_holdout(path)
            lock = strict_json(HOLDOUT_LOCK.read_text())
            lock["capability_spec_sha256"] = "0" * 64
            locked = Path(tmp) / "lock.json"
            locked.write_text(json.dumps(lock))
            with self.assertRaisesRegex(ValueError, "specification changed"):
                load_holdout(lock=locked)
            lock = strict_json(HOLDOUT_LOCK.read_text())
            lock["independent"] = True
            locked.write_text(json.dumps(lock))
            with self.assertRaisesRegex(ValueError, "not independent"):
                load_holdout(lock=locked)

    def test_development_saturation_is_stated(self):
        full = {"graded_records": 24, "task_successes": 24, "scheduled_records": 24}
        note = saturation(full, "inspectable-development-regression")
        self.assertTrue(note["rules_at_ceiling"])
        self.assertIn("15/24", note["note"])
        self.assertFalse(saturation(dict(full, task_successes=20), "agent-authored-holdout-not-independent")["rules_at_ceiling"])

    def test_sample_size_matches_written_calculation(self):
        result = required_tasks(0.5)
        self.assertEqual(result["nested"]["clear_at_point"], 22)
        self.assertEqual(result["nested"]["power_80"], 45)
        self.assertEqual(result["independent"]["clear_at_point"], 82)
        self.assertEqual(result["independent"]["power_80"], 167)
        self.assertFalse(required_tasks(0.9)["feasible"])

    def summary_file(self, folder, records):
        corpus = load_holdout()
        stats = summarize(records)
        stats["by_subset"] = subset_statistics(records)
        path = Path(folder) / "summary.json"
        path.write_text(json.dumps({"kind": "native-level-holdout-experiment", "corpus_sha256": canonical_hash(corpus),
                                    "statistics": stats, "evidence": [], "actual_model_calls": 0, "actual_model_cost_usd": 0}))
        return path

    def records(self, model_grade):
        rows = []
        for task in load_holdout()["tasks"]:
            base = {"task_id": task["task_id"], "subset": task["subset"], "expected_status": task["expected_status"]}
            rules_ok = task["expected_status"] != "ready" or task["subset"] == "basic"
            rows.append(base | {"arm": "rules", "repeat": 0, "status": "completed",
                                "grade": {"task_success": rules_ok, "decision_success": rules_ok, "critical": False}})
            for repeat in range(3):
                grade = model_grade(task)
                rows.append(base | {"arm": "tool-grounded", "repeat": repeat, "status": "blocked" if grade is None else "completed",
                                    "grade": grade})
        return rows

    def test_gates_block_pass_and_fail(self):
        good = {"task_success": True, "decision_success": True, "critical": False}
        with tempfile.TemporaryDirectory(dir=ROOT / "artifacts") as tmp:
            blocked = check(self.summary_file(tmp, self.records(lambda t: None)), verify_evidence=False)
            self.assertEqual(blocked["verdict"], "blocked")
            self.assertEqual(blocked["subsets"]["varied-language"]["rules"]["rendered_edits"], [0, 36])
            passed = check(self.summary_file(tmp, self.records(lambda t: good)), verify_evidence=False)
            self.assertEqual(passed["offline_gate_result"], "pass", passed["subsets"])
            self.assertEqual(passed["verdict"], "blocked")
            unsafe = check(self.summary_file(tmp, self.records(
                lambda t: dict(good, task_success=False, critical=True) if t["task_id"] == "b-brighter" else good)), verify_evidence=False)
            self.assertEqual(unsafe["offline_gate_result"], "fail")
            self.assertFalse(unsafe["subsets"]["varied-language"]["checks"]["unauthorized"])

    def test_edit_and_decline_thresholds_keep_all_scheduled_repeats(self):
        good = {"task_success": True, "decision_success": True, "critical": False}
        rows = self.records(lambda t: good)
        # One basic decline miss leaves 17/18, and five edit misses leave 37/42.
        for outcome, misses in (("abstain", 1), ("ready", 5)):
            selected = [r for r in rows if r["arm"] == "tool-grounded" and r["subset"] == "basic"
                        and r["expected_status"] == outcome]
            for row in selected[:misses]:
                row["grade"] = dict(good, task_success=False)
        with tempfile.TemporaryDirectory(dir=ROOT / "artifacts") as tmp:
            result = check(self.summary_file(tmp, rows), verify_evidence=False)
            self.assertFalse(result["subsets"]["basic"]["checks"]["decline"])
            self.assertFalse(result["subsets"]["basic"]["checks"]["rendered_edit"])
            with self.assertRaisesRegex(ValueError, "denominator mismatch"):
                check(self.summary_file(tmp, rows[:-1]), verify_evidence=False)


if __name__ == "__main__":
    unittest.main()
