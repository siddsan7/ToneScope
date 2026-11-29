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


class ListeningTests(unittest.TestCase):
    def setUp(self):
        self.examples = {
            str(i): {"player": "P3", "recording": str(i // 2)} for i in range(4)
        }
        self.trials = listening.assign(self.examples, random.Random(7))
        self.key = {"schema": 1, "showcase_sha256": "fixture", "examples": self.examples,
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
            _, audit = listening.verify_showcase(folder)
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

    @staticmethod
    def write_pcm(path, sample):
        with wave.open(str(path), "wb") as stream:
            stream.setparams((2, 2, 48000, 0, "NONE", "not compressed"))
            stream.writeframes(struct.pack("<h", sample) * 768000)


if __name__ == "__main__":
    unittest.main()
