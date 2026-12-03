"""Exercise assignment, grading, loudness and real PCM admission without human votes."""

from collections import Counter
import importlib.util
import itertools
import json
import math
from pathlib import Path
import random
import struct
import tempfile
import unittest
from unittest import mock
import wave

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("listening", ROOT / "scripts/blind-listening.py")
listening = importlib.util.module_from_spec(spec)
spec.loader.exec_module(listening)
from listening_conditions import diagnostics
import listening_power
import loudness

PRODUCT = listening.MUSICIAN_ARM
CONTROL = listening.POSITIVE_CONTROL_ARM


def sine(amplitude, seconds, rate, hz=1000):
    return [amplitude * math.sin(2 * math.pi * hz * i / rate) for i in range(round(seconds * rate))]


class ListeningTests(unittest.TestCase):
    def setUp(self):
        self.examples = {str(i): {"player": f"P{i % 2}", "recording": str(i),
                                  "arms": {CONTROL: {}, PRODUCT: {}}} for i in range(4)}
        self.specs = listening.trial_specs(self.examples)
        self.trials = listening.assign(self.specs, random.Random(7))
        self.key = {"schema": 2, "condition": listening.STUDY_CONDITION, "showcase_sha256": "fixture",
                    "examples": self.examples, "trials": self.specs,
                    "assignments": {f"l{i}": self.trials for i in range(40)}}

    def ballot(self, listener, product_wins=True, control_wins=True):
        votes = []
        for trial in self.trials:
            wins = product_wins if trial["arm"] == PRODUCT else control_wins
            other = "B" if trial["edit_side"] == "A" else "A"
            votes.append({"harshness": trial["edit_side"] if wins else other, "attack": "tie"})
        return {"schema": 1, "listener": listener, "votes": votes}

    def test_assignment_reaches_all_orders_and_balanced_side_patterns(self):
        specs = [{"example": str(i), "arm": CONTROL} for i in range(4)]
        outcomes = {tuple((t["example"], t["edit_side"]) for t in listening.assign(specs, random.Random(seed)))
                    for seed in range(2000)}
        balanced = {p for p in itertools.product("AB", repeat=4) if p.count("A") == 2}
        self.assertEqual(outcomes, {tuple(zip(order, sides))
                                    for order in itertools.permutations("0123") for sides in balanced})
        odd = Counter(Counter(t["edit_side"] for t in listening.assign(specs[:3], random.Random(s)))["A"]
                      for s in range(200))
        self.assertEqual(set(odd), {1, 2})

    def test_pending_is_unscored_with_per_arm_coverage(self):
        report = listening.grade(self.key, [])
        self.assertEqual(report["status"], "pending_human_votes")
        self.assertIsNone(report["target_met"])
        self.assertEqual(report["planned_listeners"], listening_power.PLANNED_LISTENERS)
        self.assertEqual(report["arms"][PRODUCT]["stage"], "pending_human_votes")
        self.assertEqual(report["coverage"]["player"]["P0"][CONTROL],
                         {"excerpts": 2, "judgments": 0, "wins": 0, "harshness_ties": 0, "attack_ties": 0})
        self.assertEqual(len(report["coverage"]["recording"]), 4)

    def test_joint_gate_counts_ties_and_attack_preference(self):
        ballot = self.ballot("l0")
        product_trials = [i for i, t in enumerate(self.trials) if t["arm"] == PRODUCT]
        ballot["votes"][product_trials[0]]["harshness"] = "tie"
        side = self.trials[product_trials[1]]["edit_side"]
        ballot["votes"][product_trials[1]]["attack"] = "B" if side == "A" else "A"
        report = listening.grade(self.key, [ballot])
        self.assertEqual((report["arms"][PRODUCT]["judgments"], report["arms"][PRODUCT]["wins"]), (4, 2))
        self.assertEqual(report["arms"][CONTROL]["wins"], 4)

    def test_pilot_cannot_qualify_even_when_perfect(self):
        report = listening.grade(self.key, [self.ballot(f"l{i}") for i in range(8)])
        product = report["arms"][PRODUCT]
        self.assertEqual((product["stage"], product["rate"]), ("formative_pilot", 1.0))
        self.assertIsNone(report["target_met"])
        self.assertAlmostEqual(product["hall_lower_bound"], 1 - math.sqrt(math.log(25) / 16))
        self.assertIsNone(report["arms"][CONTROL]["target_met"])

    def test_planned_size_qualifies_only_the_product_arm(self):
        count = listening_power.PLANNED_LISTENERS
        ballots = [self.ballot(f"l{i}", product_wins=i % 4 != 0) for i in range(count)]
        report = listening.grade(self.key, ballots)
        self.assertEqual(report["arms"][PRODUCT]["stage"], "confirmatory")
        self.assertAlmostEqual(report["arms"][PRODUCT]["rate"], 0.75)
        self.assertFalse(report["target_met"])
        self.assertIsNone(listening.grade(self.key, [self.ballot(f"l{i}") for i in range(count - 1)])["target_met"])
        report = listening.grade(self.key, [self.ballot(f"l{i}") for i in range(count)])
        self.assertTrue(report["target_met"])
        self.assertIn("cannot qualify", report["arms"][CONTROL]["role"])

    def test_rejects_unknown_duplicate_incomplete_and_invalid_ballots(self):
        valid = self.ballot("l0")
        for ballots in ([valid, valid], [{**valid, "listener": "other"}],
                        [{**valid, "votes": valid["votes"][:3]}],
                        [{**valid, "votes": [["harshness", "attack"]] * 8}],
                        [{**valid, "votes": [{"harshness": "C", "attack": "tie"}] * 8}]):
            with self.subTest(ballots=ballots), self.assertRaises(ValueError):
                listening.grade(self.key, ballots)
        broken = {**self.key, "assignments": {"l0": self.trials[1:]}}
        with self.assertRaisesRegex(ValueError, "assignment"):
            listening.grade(broken, [])

    def test_hall_bound_matches_t_without_skew_and_falls_back_without_spread(self):
        symmetric = [0.6, 0.8, 1.0] * 4  # zero skewness: Hall reduces to t with the n-divisor spread
        spread = math.sqrt(sum((f - 0.8) ** 2 for f in symmetric) / 12)
        self.assertAlmostEqual(listening_power.lower_bound(symmetric),
                               0.8 - listening_power.t_quantile(0.96, 11) * spread / math.sqrt(12))
        skewed = [1.0] * 10 + [0.5, 0.25]
        self.assertLess(listening_power.lower_bound(skewed), listening_power.t_lower_bound(skewed))
        self.assertEqual(listening_power.lower_bound([1.0] * 9), listening_power.hoeffding_lower_bound([1.0] * 9, 0.96))
        self.assertIsNone(listening_power.lower_bound([1.0]))
        self.assertAlmostEqual(listening_power.t_quantile(0.95, 9), 1.8331129, places=6)

    def test_planning_requires_one_size_to_pass_every_scenario(self):
        def scenario(*false_claim_rates):
            return {"grid": [{"listeners": n, "power_at_true_rate": 0.90,
                              "false_claim_rate_at_target": p}
                             for n, p in zip((28, 32, 36), false_claim_rates)]}

        results = [scenario(.04, .06, .04), scenario(.06, .04, .04)]
        self.assertEqual(listening_power.common_size(results, .05), 36)

    def test_k_weighting_and_ebu_tech_3341_levels(self):
        (shelf_b, shelf_a), (_, high_a) = loudness.k_weighting(48000)
        published = [1.53512485958697, -2.69169618940638, 1.19839281085285,
                     -1.69065929318241, 0.73248077421585, -1.99004745483398, 0.99007225036621]
        for value, expected in zip(shelf_b + shelf_a[1:] + high_a[1:], published):
            self.assertAlmostEqual(value, expected, places=12)
        tone = sine(10 ** (-23 / 20), 2, 48000)
        self.assertAlmostEqual(loudness.integrated_loudness([tone, tone], 48000), -23, delta=0.1)
        rate = 16000  # EBU Tech 3341 case 3 timing (10/60/10 s); mono reads 3 dB below stereo.
        quiet, loud = sine(10 ** (-33 / 20), 10, rate), sine(10 ** (-20 / 20), 60, rate)
        self.assertAlmostEqual(loudness.integrated_loudness([quiet + loud + quiet], rate), -23, delta=0.1)

    def test_original_showcase_audit_fails_closed(self):
        # Loudness is informational for this frozen RMS-matched demonstration; skip the slow filter here.
        with tempfile.TemporaryDirectory() as temp, mock.patch.object(listening, "integrated_loudness", return_value=0):
            folder = Path(temp)
            report = {"status": "pass", "corpus_manifest_sha256": listening.sha256(listening.MANIFEST),
                      "examples": [], "evidence": []}
            for index, record in enumerate(listening.load(listening.MANIFEST)["records"], 1):
                for effect, start in (("compressor", 0), ("drive", 8)):
                    name = f"di-{index}-{effect}"
                    report["examples"].append({"name": name, "member": record["member"],
                                               "source_seconds": [start, start + 8]})
                    for arm in ("dry", "wet"):
                        self.write_pcm(folder / f"{name}-{arm}.wav", 3000, report)
            self.finish(folder, report)
            condition, audit, _, _ = listening.verify_showcase(folder)
            self.assertEqual(condition, listening.SHOWCASE_CONDITION)
            self.assertEqual([a["arms"]["processed"]["edit_minus_start_rms_db"] for a in audit.values()], [0] * 4)
            path = folder / "di-1-compressor-dry.wav"
            self.write_pcm(path, 3100)
            with self.assertRaisesRegex(ValueError, "hash mismatch"):
                listening.verify_showcase(folder)
            report["evidence"][0]["sha256"] = listening.sha256(path)
            (folder / "report.json").write_text(json.dumps(report))
            with self.assertRaisesRegex(ValueError, "RMS gap"):
                listening.verify_showcase(folder)
            self.write_pcm(path, 32767)
            with self.assertRaisesRegex(ValueError, "headroom"):
                listening.audio_stats(path)

    def test_study_requires_frozen_control_and_loudness_match(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            stimuli = {"excerpt_seconds": 1, "excerpts": [
                {"id": "a", "player": "P1", "recording": "P1/a", "instrument": "x",
                 "sample_rate_hz": 48000, "channels": 1, "start_seconds": 4},
                {"id": "b", "player": "P2", "recording": "P2/b", "instrument": "y",
                 "sample_rate_hz": 44100, "channels": 1, "start_seconds": 4}]}
            manifest = folder / "stimuli.json"
            manifest.write_text(json.dumps(stimuli))
            with mock.patch.object(listening, "STIMULI", manifest):
                report = {"status": "pass", "condition": listening.STUDY_CONDITION, "arms": [CONTROL],
                          "stimulus_manifest_sha256": listening.sha256(manifest),
                          "condition_source_sha256": listening.sha256(ROOT / "evals/listening_conditions.py"),
                          "examples": [], "evidence": []}
                for excerpt in stimuli["excerpts"]:
                    name, rate = excerpt["id"], excerpt["sample_rate_hz"]
                    report["examples"].append({"name": name, "source_seconds": [4, 5],
                                               "start_parameters": listening.START_SETTINGS,
                                               "arms": {CONTROL: {"parameters": listening.EDIT_SETTINGS}}})
                    for arm in ("start", CONTROL):
                        self.write_pcm(folder / f"{name}-{arm}.wav", 3000, report, rate=rate, channels=1, seconds=1)
                self.finish(folder, report)
                condition, audit, files, _ = listening.verify_showcase(folder)
                self.assertEqual(condition, listening.STUDY_CONDITION)
                self.assertAlmostEqual(audit["b"]["arms"][CONTROL]["edit_minus_start_lufs"], 0)
                self.assertEqual(files["a"], {"start": "a-start.wav", CONTROL: f"a-{CONTROL}.wav"})
                louder = folder / f"a-{CONTROL}.wav"
                self.write_pcm(louder, 3100, rate=48000, channels=1, seconds=1)
                report["evidence"] = [e for e in report["evidence"] if e["path"] != louder.name]
                report["evidence"].append({"path": louder.name, "sha256": listening.sha256(louder)})
                (folder / "report.json").write_text(json.dumps(report))
                with self.assertRaisesRegex(ValueError, "loudness gap"):
                    listening.verify_showcase(folder)
                report["examples"][0]["arms"][CONTROL]["parameters"] = {**listening.EDIT_SETTINGS, "toneHz": 5000}
                (folder / "report.json").write_text(json.dumps(report))
                with self.assertRaisesRegex(ValueError, "frozen tone settings mismatch"):
                    listening.verify_showcase(folder)

    def test_frozen_stimuli_span_players_and_permissive_licenses(self):
        stimuli = listening.load(listening.STIMULI)
        excerpts = stimuli["excerpts"]
        self.assertEqual(len({e["id"] for e in excerpts}), len(excerpts))
        self.assertEqual(len({e["recording"] for e in excerpts}), len(excerpts))
        self.assertGreaterEqual(len({e["player"] for e in excerpts}), 4)
        for corpus in stimuli["corpora"].values():
            self.assertEqual(corpus["license"], "CC-BY-4.0")
            for item in corpus["downloads"].values():
                self.assertTrue(item["url"].startswith("https://zenodo.org/api/records/"))
        downloads = {name for corpus in stimuli["corpora"].values() for name in corpus["downloads"]}
        self.assertTrue(all(e["download"] in downloads for e in excerpts))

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
    def write_pcm(path, amplitude, report=None, rate=48000, channels=2, seconds=8):
        frames = rate * seconds
        samples = [round(amplitude * math.sin(2 * math.pi * 997 * i / rate)) for i in range(rate)]
        block = b"".join(struct.pack("<h", s) * channels for s in samples)
        with wave.open(str(path), "wb") as stream:
            stream.setparams((channels, 2, rate, 0, "NONE", "not compressed"))
            stream.writeframes(block * (frames // rate))
        if report is not None:
            report["evidence"].append({"path": path.name, "sha256": listening.sha256(path)})

    @staticmethod
    def finish(folder, report):
        (folder / "NOTICE.txt").write_text("Credit\nSource\nLicense\nChanges: x\n")
        report["evidence"].append({"path": "NOTICE.txt", "sha256": listening.sha256(folder / "NOTICE.txt")})
        (folder / "report.json").write_text(json.dumps(report))


if __name__ == "__main__":
    unittest.main()
