"""Exercise assignment, grading, and real PCM admission without human votes."""

import importlib.util
import itertools
import json
import math
from pathlib import Path
import random
import struct
import tempfile
import unittest
import wave

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("listening", ROOT / "scripts/blind-listening.py")
listening = importlib.util.module_from_spec(spec)
spec.loader.exec_module(listening)
from listening_conditions import diagnostics


class ListeningTests(unittest.TestCase):
    def setUp(self):
        self.examples = {
            str(i): {"player": "P3", "recording": str(i // 2)} for i in range(4)
        }
        self.trials = listening.assign(self.examples, random.Random(7))
        self.key = {"schema": 1, "condition": listening.HARSHNESS_CONDITION,
                    "showcase_sha256": "fixture", "examples": self.examples,
                    "assignments": {"one": self.trials, "two": self.trials}}

    def test_assignment_reaches_all_orders_and_balanced_side_patterns(self):
        outcomes = {
            tuple((t["example"], t["wet"]) for t in listening.assign(self.examples, random.Random(seed)))
            for seed in range(2000)
        }
        balanced_patterns = {p for p in itertools.product("AB", repeat=4) if p.count("A") == 2}
        self.assertEqual(outcomes, {
            tuple(zip(order, sides))
            for order in itertools.permutations(self.examples)
            for sides in balanced_patterns
        })

    def test_pending_is_unscored_with_coverage(self):
        report = listening.grade(self.key, [])
        self.assertEqual(report["status"], "pending_human_votes")
        self.assertEqual(report["condition"], listening.HARSHNESS_CONDITION)
        self.assertIsNone(report["target_met"])
        self.assertIsNone(report["rate"])
        self.assertIsNone(report["listener_95_interval"])
        self.assertEqual(report["coverage"]["player"]["P3"], {"excerpts": 4, "judgments": 0, "wins": 0})
        self.assertEqual(len(report["coverage"]["recording"]), 2)

    def test_joint_gate_and_inclusive_target(self):
        ballot = {"schema": 1, "listener": "one", "votes": [
            {"harshness": t["wet"], "attack": "tie"} for t in self.trials
        ]}
        ballot["votes"][0]["harshness"] = "tie"
        report = listening.grade(self.key, [ballot])
        self.assertEqual((report["judgments"], report["wins"], report["rate"]), (4, 3, .75))
        self.assertTrue(report["target_met"])
        self.assertEqual(report["listener_95_interval"], [0, 1])
        self.assertEqual(report["coverage"]["player"]["P3"]["harshness_ties"], 1)
        ballot["votes"][1]["attack"] = "B" if self.trials[1]["wet"] == "A" else "A"
        self.assertFalse(listening.grade(self.key, [ballot])["target_met"])

    def test_interval_counts_listeners_even_with_identical_perfect_ballots(self):
        answers = [{"harshness": t["wet"], "attack": t["wet"]} for t in self.trials]
        report = listening.grade(self.key, [
            {"schema": 1, "listener": person, "votes": answers} for person in ("one", "two")
        ])
        self.assertEqual(report["wins"], 8)
        self.assertAlmostEqual(report["listener_95_interval"][0], 1 - math.sqrt(math.log(40) / 4))
        self.assertEqual(report["listener_95_interval"][1], 1)
        self.assertEqual(report["coverage"]["recording"]["0"]["wins"], 4)

    def test_rejects_unknown_duplicate_incomplete_and_invalid_ballots(self):
        valid = {"schema": 1, "listener": "one", "votes": [{"harshness": "A", "attack": "B"}] * 4}
        for ballots in ([valid, valid], [{**valid, "listener": "other"}],
                        [{**valid, "votes": valid["votes"][:3]}],
                        [{**valid, "votes": [["harshness", "attack"]] * 4}],
                        [{**valid, "votes": [{"harshness": "C", "attack": "tie"}] * 4}]):
            with self.subTest(ballots=ballots), self.assertRaises(ValueError):
                listening.grade(self.key, ballots)

    def test_pcm_and_hash_audit_fail_closed(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            report = {"status": "pass", "corpus_manifest_sha256": listening.sha256(listening.MANIFEST),
                      "examples": [], "evidence": []}
            for index, record in enumerate(listening.load(listening.MANIFEST)["records"], 1):
                for effect, start in (("compressor", 0), ("drive", 8)):
                    name = f"di-{index}-{effect}"
                    report["examples"].append({"name": name, "member": record["member"],
                                               "source_seconds": [start, start + 8]})
                    for arm in ("dry", "wet"):
                        path = folder / f"{name}-{arm}.wav"
                        self.write_pcm(path, 3000)
                        report["evidence"].append({"path": path.name, "sha256": listening.sha256(path)})
            (folder / "NOTICE.txt").write_text("Credit\nSource\nLicense\n")
            report["evidence"].append({"path": "NOTICE.txt", "sha256": listening.sha256(folder / "NOTICE.txt")})
            report_path = folder / "report.json"
            report_path.write_text(json.dumps(report))
            _, _, _, audit = listening.verify_showcase(folder)
            self.assertEqual([item["wet_minus_dry_rms_db"] for item in audit.values()], [0] * 4)
            path = folder / "di-1-compressor-dry.wav"
            self.write_pcm(path, 3100)
            with self.assertRaisesRegex(ValueError, "hash mismatch"):
                listening.verify_showcase(folder)
            report["evidence"][0]["sha256"] = listening.sha256(path)
            report_path.write_text(json.dumps(report))
            with self.assertRaisesRegex(ValueError, "RMS gap"):
                listening.verify_showcase(folder)
            self.write_pcm(path, 32767)
            with self.assertRaisesRegex(ValueError, "headroom"):
                listening.audio_stats(path)

    def test_corrected_study_requires_frozen_settings(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            report = {"status": "pass", "corpus_manifest_sha256": listening.sha256(listening.MANIFEST),
                      "condition": listening.HARSHNESS_CONDITION,
                      "condition_source_sha256": listening.sha256(ROOT / "evals/listening_conditions.py"),
                      "examples": [], "evidence": []}
            for index, record in enumerate(listening.load(listening.MANIFEST)["records"], 1):
                for variant, start in listening.HARSHNESS_WINDOWS:
                    name = f"di-{index}-{variant}"
                    report["examples"].append({"name": name, "member": record["member"],
                                               "source_seconds": [start, start + 8],
                                               "start_parameters": listening.START_SETTINGS,
                                               "edit_parameters": listening.EDIT_SETTINGS})
                    for arm in ("start", "edit"):
                        path = folder / f"{name}-{arm}.wav"
                        self.write_pcm(path, 3000)
                        report["evidence"].append({"path": path.name, "sha256": listening.sha256(path)})
            (folder / "NOTICE.txt").write_text("Credit\nSource\nLicense\n")
            report["evidence"].append({"path": "NOTICE.txt", "sha256": listening.sha256(folder / "NOTICE.txt")})
            report_path = folder / "report.json"
            report_path.write_text(json.dumps(report))
            condition, arms, _, audit = listening.verify_showcase(folder)
            self.assertEqual((condition, arms), (listening.HARSHNESS_CONDITION, ("start", "edit")))
            self.assertTrue(all(a["edit_minus_start_rms_db"] == 0 for a in audit.values()))
            report["examples"][0]["edit_parameters"] = {**listening.EDIT_SETTINGS, "toneHz": 5000}
            report_path.write_text(json.dumps(report))
            with self.assertRaisesRegex(ValueError, "frozen tone settings mismatch"):
                listening.verify_showcase(folder)

    def test_diagnostics_distinguish_band_attenuation_from_attack_contrast(self):
        rate = 48000
        start = [[(0.1 if i < 4800 else 1.0) * math.sin(2 * math.pi * 3000 * i / rate)
                  for i in range(rate // 4)]]
        edit = [[sample * 0.5 for sample in start[0]]]
        report = diagnostics(start, start, edit, rate)
        self.assertAlmostEqual(report["sampled_2_to_5khz_edit_minus_start_db"], -6.020599913, places=8)
        self.assertAlmostEqual(report["median_first_15ms_edit_minus_start_db"], -6.020599913, places=8)
        self.assertAlmostEqual(report["median_attack_to_sustain_edit_minus_start_db"], 0)

    @staticmethod
    def write_pcm(path, sample):
        with wave.open(str(path), "wb") as stream:
            stream.setparams((2, 2, 48000, 0, "NONE", "not compressed"))
            stream.writeframes(struct.pack("<h", sample) * 768000)


if __name__ == "__main__":
    unittest.main()
