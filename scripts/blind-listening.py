#!/usr/bin/env python3
"""Package a rendered showcase for blind listening, or grade genuine ballots."""

import argparse
from collections import Counter
import json
import math
from pathlib import Path
import random
import secrets
import shutil
import struct
import sys
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evals"))
from listening_conditions import EDIT_SETTINGS, HARSHNESS_CONDITION, HARSHNESS_WINDOWS, START_SETTINGS
from oracles import sha256
from public_corpus import MANIFEST

MAX_RMS_GAP_DB = 0.05
MAX_PCM_PEAK = round(0.95 * 32767)
TARGET = 0.75
CHOICES = {"A", "B", "tie"}


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def audio_stats(path):
    with wave.open(str(path), "rb") as stream:
        channels, width, rate, frames, encoding, _ = stream.getparams()
        if width != 2 or encoding != "NONE":
            raise ValueError(f"{path.name}: expected PCM16")
        payload = stream.readframes(frames)
    if len(payload) != frames * channels * width or not payload:
        raise ValueError(f"{path.name}: invalid PCM payload size")
    samples = struct.iter_unpack("<h", payload)
    peak, energy = 0, 0
    for (sample,) in samples:
        peak = max(peak, abs(sample))
        energy += sample * sample
    if not energy or peak > MAX_PCM_PEAK:
        raise ValueError(f"{path.name}: silent or exceeds audition headroom")
    return (channels, rate, frames), math.sqrt(energy / (frames * channels)), peak


def verify_showcase(folder):
    report = load(folder / "report.json")
    if report["status"] != "pass" or report["corpus_manifest_sha256"] != sha256(MANIFEST):
        raise ValueError("expected a passing showcase for the pinned corpus")
    evidence = {item["path"]: item["sha256"] for item in report["evidence"]}
    records = {item["member"]: item for item in load(MANIFEST)["records"]}
    condition = report.get("condition", "original-showcase")
    if condition == HARSHNESS_CONDITION:
        arms = ("start", "edit")
        windows = HARSHNESS_WINDOWS
        if report.get("condition_source_sha256") != sha256(ROOT / "evals/listening_conditions.py"):
            raise ValueError("expected the frozen harshness condition source")
    elif condition == "original-showcase":
        arms = ("dry", "wet")
        windows = (("compressor", 0), ("drive", 8))
    else:
        raise ValueError("unknown listening condition")
    expected = {
        f"di-{index}-{variant}": (member, [start, start + 8])
        for index, member in enumerate(records, 1)
        for variant, start in windows
    }
    examples = report["examples"]
    if len(examples) != len(expected) or {e["name"] for e in examples} != expected.keys():
        raise ValueError("expected all four frozen showcase examples")
    audit = {}
    for example in examples:
        name = example["name"]
        member, span = expected[name]
        record = records[member]
        if example["member"] != member or example["source_seconds"] != span:
            raise ValueError(f"{name}: unexpected recording or span")
        if condition == HARSHNESS_CONDITION and (example.get("start_parameters") != START_SETTINGS
                                                 or example.get("edit_parameters") != EDIT_SETTINGS):
            raise ValueError(f"{name}: frozen tone settings mismatch")
        stats = []
        for arm in arms:
            path = folder / f"{name}-{arm}.wav"
            if evidence.get(path.name) != sha256(path):
                raise ValueError(f"{path.name}: showcase hash mismatch")
            stats.append(audio_stats(path))
        (start_shape, start_rms, start_peak), (edit_shape, edit_rms, edit_peak) = stats
        rate = record["sample_rate_hz"]
        gap = 20 * math.log10(edit_rms / start_rms)
        if start_shape != (record["channels"], rate, 8 * rate) or edit_shape != start_shape:
            raise ValueError(f"{name}: unexpected PCM shape")
        if abs(gap) > MAX_RMS_GAP_DB:
            raise ValueError(f"{name}: RMS gap {gap:.4f} dB exceeds {MAX_RMS_GAP_DB} dB")
        gap_field = "edit_minus_start_rms_db" if condition == HARSHNESS_CONDITION else "wet_minus_dry_rms_db"
        audit[name] = {"player": record["player_group"], "recording": record["performance_group"],
                       gap_field: gap, "peak_pcm16": max(start_peak, edit_peak)}
    if evidence.get("NOTICE.txt") != sha256(folder / "NOTICE.txt"):
        raise ValueError("showcase notice hash mismatch")
    return condition, arms, evidence, audit


def assign(names, rng):
    order = rng.sample(list(names), len(names))
    wet_a = set(rng.sample(order, len(order) // 2))
    return [{"example": name, "wet": "A" if name in wet_a else "B"} for name in order]


def prepare(showcase, output, listeners):
    condition, arms, evidence, audit = verify_showcase(showcase)
    baseline_arm, candidate_arm = arms
    output.mkdir(parents=True, exist_ok=False)
    key = {"schema": 1, "condition": condition, "showcase_sha256": sha256(showcase / "report.json"),
           "examples": audit, "assignments": {}}
    rng = random.SystemRandom()
    template = Path(__file__).with_name("blind-listening.html").read_text(encoding="utf-8")
    notice = (showcase / "NOTICE.txt").read_text(encoding="utf-8").splitlines()
    # The first three lines are attribution, source and license. The showcase
    # describes exact effects in its change notes, so use generic notes here.
    credit = "\n".join(notice[:3]) + "\nChanges: excerpts and audio processing with RMS level matching.\n"
    for _ in range(listeners):
        listener = secrets.token_hex(12)
        folder = output / "participants" / listener
        folder.mkdir(parents=True)
        trials = assign(audit, rng)
        key["assignments"][listener] = trials
        for index, trial in enumerate(trials, 1):
            for side in ("A", "B"):
                arm = candidate_arm if side == trial["wet"] else baseline_arm
                src = f'{trial["example"]}-{arm}.wav'
                dst = folder / f"{index}-{side}.wav"
                shutil.copyfile(showcase / src, dst)
                if sha256(dst) != evidence[src]:
                    raise ValueError(f"{src}: copied audio hash mismatch")
        (folder / "index.html").write_text(template.replace("__BALLOT_ID__", listener), encoding="utf-8")
        (folder / "NOTICE.txt").write_text(credit, encoding="utf-8")
    (output / "private-key.json").write_text(json.dumps(key, indent=2) + "\n", encoding="utf-8")
    return grade(key, [])


def grade(key, ballots):
    assignments, examples = key["assignments"], key["examples"]
    condition = key.get("condition", "original-showcase")
    if (key["schema"] != 1 or len(examples) != 4 or not assignments
            or condition not in {"original-showcase", HARSHNESS_CONDITION}):
        raise ValueError("invalid study key")
    balance = {name: Counter() for name in examples}
    for trials in assignments.values():
        if (len(trials) != len(examples) or {t["example"] for t in trials} != examples.keys()
                or Counter(t["wet"] for t in trials) != {"A": len(examples) // 2, "B": len(examples) // 2}):
            raise ValueError("invalid trial assignment")
        for position, trial in enumerate(trials, 1):
            balance[trial["example"]].update([f'wet_{trial["wet"]}', f'position_{position}'])
    wins, count = 0, 0
    seen = set()
    votes = {name: Counter() for name in examples}
    for ballot in ballots:
        if (not isinstance(ballot, dict) or set(ballot) != {"schema", "listener", "votes"}
                or type(ballot["schema"]) is not int or ballot["schema"] != 1):
            raise ValueError("invalid ballot schema")
        listener = ballot["listener"]
        if not isinstance(listener, str) or listener in seen or listener not in assignments:
            raise ValueError("duplicate or unknown listener ballot")
        trials, answers = assignments[listener], ballot["votes"]
        if not isinstance(answers, list) or len(answers) != len(trials):
            raise ValueError("incomplete ballot")
        seen.add(listener)
        for trial, answer in zip(trials, answers):
            if (not isinstance(answer, dict) or set(answer) != {"harshness", "attack"}
                    or any(not isinstance(v, str) or v not in CHOICES for v in answer.values())):
                raise ValueError("invalid vote")
            wet = trial["wet"]
            win = answer["harshness"] == wet and answer["attack"] in {wet, "tie"}
            tally = votes[trial["example"]]
            tally.update({"judgments": 1, "wins": int(win),
                          "harshness_ties": int(answer["harshness"] == "tie"),
                          "attack_ties": int(answer["attack"] == "tie")})
            wins += win
            count += 1

    rate = wins / count if count else None
    # Each complete listener contributes the same number of trials. Bound
    # the mean of independent listener fractions, allowing dependence within.
    radius = math.sqrt(math.log(40) / (2 * len(seen))) if seen else None
    interval = [max(0, rate - radius), min(1, rate + radius)] if seen else None
    coverage = {}
    for group in ("player", "recording"):
        grouped = {}
        for name, details in examples.items():
            tally = grouped.setdefault(details[group], Counter())
            tally["excerpts"] += 1
            tally.update(votes[name])
        coverage[group] = {label: {"judgments": 0, "wins": 0, **tally}
                           for label, tally in grouped.items()}
    return {"status": "scored" if seen else "pending_human_votes",
            "condition": condition,
            "showcase_sha256": key["showcase_sha256"],
            "prepared_listeners": len(assignments), "listeners": len(seen),
            "judgments": count, "wins": wins, "rate": rate, "target": TARGET,
            "target_met": rate >= TARGET if seen else None,
            "listener_95_interval": interval, "interval_method": "Hoeffding on listener fractions",
            "coverage": coverage, "assignment_audit": balance, "audio_audit": examples,
            "by_excerpt": {name: {"judgments": 0, "wins": 0, **tally} for name, tally in votes.items()}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    pack = sub.add_parser("prepare", help="verify showcase and create separate participant folders")
    pack.add_argument("--showcase", type=Path, required=True)
    pack.add_argument("--output", type=Path, required=True)
    pack.add_argument("--listeners", type=int, required=True)
    score = sub.add_parser("grade", help="score only genuine, curator-verified human ballots")
    score.add_argument("--key", type=Path, required=True)
    score.add_argument("human_ballots", type=Path, nargs="*")
    args = parser.parse_args()
    try:
        if args.command == "prepare":
            if args.listeners < 1:
                parser.error("--listeners must be positive")
            result = prepare(args.showcase, args.output, args.listeners)
        else:
            result = grade(load(args.key), [load(path) for path in args.human_ballots])
    except (OSError, wave.Error, ValueError, KeyError, TypeError) as error:
        print(f"Blind listening: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
