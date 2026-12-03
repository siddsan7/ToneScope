#!/usr/bin/env python3
"""Package a rendered study for blind listening, or grade genuine ballots."""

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
from listening_conditions import (EDIT_SETTINGS, MUSICIAN_ARM, POSITIVE_CONTROL_ARM, PRODUCT_ARMS,
                                  START_SETTINGS, STUDY_CONDITION)
from listening_power import HALL_CONFIDENCE, PLANNED_LISTENERS, TARGET, hoeffding_lower_bound, lower_bound
from loudness import integrated_loudness
from oracles import sha256
from public_corpus import MANIFEST

STIMULI = ROOT / "evals/datasets/listening-stimuli.json"
SHOWCASE_CONDITION = "original-showcase"
MAX_RMS_GAP_DB = 0.05
MAX_LUFS_GAP = 0.05
MAX_PLAYBACK_SPREAD = 0.1
MAX_PCM_PEAK = round(0.95 * 32767)
CHOICES = {"A", "B", "tie"}


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def audio_stats(path):
    """Return ((channels, rate, frames), RMS, sample peak, deinterleaved floats) of a PCM16 file."""
    with wave.open(str(path), "rb") as stream:
        channels, width, rate, frames, encoding, _ = stream.getparams()
        if width != 2 or encoding != "NONE":
            raise ValueError(f"{path.name}: expected PCM16")
        payload = stream.readframes(frames)
    if len(payload) != frames * channels * width or not payload:
        raise ValueError(f"{path.name}: invalid PCM payload size")
    samples = [value for (value,) in struct.iter_unpack("<h", payload)]
    peak = max(map(abs, samples))
    energy = math.fsum(x * x for x in samples)
    if not energy or peak > MAX_PCM_PEAK:
        raise ValueError(f"{path.name}: silent or exceeds audition headroom")
    decoded = [[x / 32767 for x in samples[c::channels]] for c in range(channels)]
    return (channels, rate, frames), math.sqrt(energy / (frames * channels)), peak, decoded


def compare(folder, evidence, baseline, candidate, shape):
    stats = []
    for name in (baseline, candidate):
        if evidence.get(name) != sha256(folder / name):
            raise ValueError(f"{name}: showcase hash mismatch")
        stats.append(audio_stats(folder / name))
    (base_shape, base_rms, base_peak, base), (cand_shape, cand_rms, cand_peak, cand) = stats
    if base_shape != shape or cand_shape != shape:
        raise ValueError(f"{candidate}: unexpected PCM shape")
    rate = shape[1]
    start_lufs = integrated_loudness(base, rate)
    return {"start_lufs": start_lufs, "edit_minus_start_rms_db": 20 * math.log10(cand_rms / base_rms),
            "edit_minus_start_lufs": integrated_loudness(cand, rate) - start_lufs,
            "peak_pcm16": max(base_peak, cand_peak)}


def verify_original_showcase(folder, report, evidence):
    """The dry/processed demonstration: four P3 excerpts, RMS-matched (frozen bytes)."""
    if report["corpus_manifest_sha256"] != sha256(MANIFEST):
        raise ValueError("expected a passing showcase for the pinned corpus")
    records = {item["member"]: item for item in load(MANIFEST)["records"]}
    expected = {f"di-{index}-{variant}": (member, [start, start + 8])
                for index, member in enumerate(records, 1)
                for variant, start in (("compressor", 0), ("drive", 8))}
    examples = report["examples"]
    if len(examples) != len(expected) or {e["name"] for e in examples} != expected.keys():
        raise ValueError("expected all four frozen showcase examples")
    audit, files = {}, {}
    for example in examples:
        name = example["name"]
        member, span = expected[name]
        record = records[member]
        if example["member"] != member or example["source_seconds"] != span:
            raise ValueError(f"{name}: unexpected recording or span")
        rate = record["sample_rate_hz"]
        files[name] = {"start": f"{name}-dry.wav", "processed": f"{name}-wet.wav"}
        levels = compare(folder, evidence, files[name]["start"], files[name]["processed"],
                         (record["channels"], rate, 8 * rate))
        if abs(levels["edit_minus_start_rms_db"]) > MAX_RMS_GAP_DB:
            raise ValueError(f'{name}: RMS gap {levels["edit_minus_start_rms_db"]:.4f} dB exceeds {MAX_RMS_GAP_DB} dB')
        audit[name] = {"player": record["player_group"], "recording": record["performance_group"],
                       "arms": {"processed": levels}}
    return audit, files


def verify_study(folder, report, evidence):
    """The harshness study: frozen multi-player stimuli, loudness-matched arms."""
    if (report.get("stimulus_manifest_sha256") != sha256(STIMULI)
            or report.get("condition_source_sha256") != sha256(ROOT / "evals/listening_conditions.py")):
        raise ValueError("expected the frozen stimulus manifest and condition source")
    stimuli = load(STIMULI)
    expected = {e["id"]: e for e in stimuli["excerpts"]}
    arms = report.get("arms")
    if not arms or arms[0] != POSITIVE_CONTROL_ARM or not set(arms) <= {POSITIVE_CONTROL_ARM, MUSICIAN_ARM}:
        raise ValueError("expected the positive control and optional musician arm")
    examples = report["examples"]
    if len(examples) != len(expected) or {e["name"] for e in examples} != expected.keys():
        raise ValueError("expected every frozen stimulus excerpt")
    audit, files = {}, {}
    for example in examples:
        name = example["name"]
        excerpt = expected[name]
        rate, seconds = excerpt["sample_rate_hz"], stimuli["excerpt_seconds"]
        if (example["source_seconds"] != [excerpt["start_seconds"], excerpt["start_seconds"] + seconds]
                or example["start_parameters"] != START_SETTINGS or set(example["arms"]) != set(arms)):
            raise ValueError(f"{name}: unexpected span, starting tone or arms")
        if example["arms"][POSITIVE_CONTROL_ARM]["parameters"] != EDIT_SETTINGS:
            raise ValueError(f"{name}: frozen tone settings mismatch")
        if MUSICIAN_ARM in arms:
            musician = example["arms"][MUSICIAN_ARM]
            if not musician.get("session_sha256") or musician["parameters"] == START_SETTINGS:
                raise ValueError(f"{name}: musician arm lacks a changed, hashed ToneScope session")
        files[name] = {"start": f"{name}-start.wav", **{arm: f"{name}-{arm}.wav" for arm in arms}}
        audit[name] = {"player": excerpt["player"], "recording": excerpt["recording"],
                       "instrument": excerpt["instrument"], "arms": {}}
        for arm in arms:
            levels = compare(folder, evidence, files[name]["start"], files[name][arm],
                             (excerpt["channels"], rate, seconds * rate))
            if abs(levels["edit_minus_start_lufs"]) > MAX_LUFS_GAP:
                raise ValueError(f'{name}-{arm}: loudness gap {levels["edit_minus_start_lufs"]:.4f} LU exceeds {MAX_LUFS_GAP} LU')
            audit[name]["arms"][arm] = levels
        # Browsers play mono on both speakers, which BS.1770 rates 3.01 dB louder.
        audit[name]["playback_lufs"] = levels["start_lufs"] + (10 * math.log10(2) if excerpt["channels"] == 1 else 0)
    playback = [details["playback_lufs"] for details in audit.values()]
    if max(playback) - min(playback) > MAX_PLAYBACK_SPREAD:
        raise ValueError(f"excerpt playback loudness spans {max(playback) - min(playback):.3f} LU")
    return audit, files


def verify_showcase(folder):
    report = load(folder / "report.json")
    if report["status"] != "pass":
        raise ValueError("expected a passing render")
    evidence = {item["path"]: item["sha256"] for item in report["evidence"]}
    condition = report.get("condition", SHOWCASE_CONDITION)
    if condition == STUDY_CONDITION:
        audit, files = verify_study(folder, report, evidence)
    elif condition == SHOWCASE_CONDITION:
        audit, files = verify_original_showcase(folder, report, evidence)
    else:
        raise ValueError("unknown listening condition")
    if evidence.get("NOTICE.txt") != sha256(folder / "NOTICE.txt"):
        raise ValueError("showcase notice hash mismatch")
    return condition, audit, files, evidence


def trial_specs(audit):
    return [{"example": name, "arm": arm} for name, details in audit.items() for arm in details["arms"]]


def assign(specs, rng):
    """Shuffle all trials and put the edit on side A for half of them (odd: random extra)."""
    order = rng.sample(list(specs), len(specs))
    count = len(order) // 2 + (len(order) % 2 and rng.random() < 0.5)
    edit_a = set(rng.sample(range(len(order)), count))
    return [{**spec, "edit_side": "A" if index in edit_a else "B"} for index, spec in enumerate(order)]


def prepare(showcase, output, listeners):
    condition, audit, files, evidence = verify_showcase(showcase)
    specs = trial_specs(audit)
    output.mkdir(parents=True, exist_ok=False)
    key = {"schema": 2, "condition": condition, "showcase_sha256": sha256(showcase / "report.json"),
           "examples": audit, "trials": specs, "assignments": {}}
    rng = random.SystemRandom()
    template = Path(__file__).with_name("blind-listening.html").read_text(encoding="utf-8")
    notice = (showcase / "NOTICE.txt").read_text(encoding="utf-8")
    # Keep attribution, source and license lines; the render's change notes
    # name the exact effects, so participants get a generic change note.
    credit = "\n".join(line for line in notice.splitlines() if not line.startswith("Changes:")).strip()
    credit += "\nChanges: excerpts and audio processing with level matching.\n"
    for _ in range(listeners):
        listener = secrets.token_hex(12)
        folder = output / "participants" / listener
        folder.mkdir(parents=True)
        trials = assign(specs, rng)
        key["assignments"][listener] = trials
        for index, trial in enumerate(trials, 1):
            for side in ("A", "B"):
                src = files[trial["example"]][trial["arm"] if side == trial["edit_side"] else "start"]
                dst = folder / f"{index}-{side}.wav"
                shutil.copyfile(showcase / src, dst)
                if sha256(dst) != evidence[src]:
                    raise ValueError(f"{src}: copied audio hash mismatch")
        page = template.replace("__BALLOT_ID__", listener).replace("__TRIAL_COUNT__", str(len(trials)))
        (folder / "index.html").write_text(page, encoding="utf-8")
        (folder / "NOTICE.txt").write_text(credit, encoding="utf-8")
    (output / "private-key.json").write_text(json.dumps(key, indent=2) + "\n", encoding="utf-8")
    return grade(key, [])


def check_key(key):
    assignments, examples, specs = key.get("assignments"), key.get("examples"), key.get("trials")
    if (key.get("schema") != 2 or not assignments or not examples or not specs
            or key.get("condition") not in {SHOWCASE_CONDITION, STUDY_CONDITION}):
        raise ValueError("invalid study key")
    expected = Counter((s["example"], s["arm"]) for s in specs)
    if expected != Counter((name, arm) for name, details in examples.items() for arm in details["arms"]):
        raise ValueError("invalid study key")
    balance = {(s["example"], s["arm"]): Counter() for s in specs}
    for trials in assignments.values():
        sides = Counter(t["edit_side"] for t in trials)
        if (Counter((t["example"], t["arm"]) for t in trials) != expected
                or set(sides) - {"A", "B"} or abs(sides["A"] - sides["B"]) > 1):
            raise ValueError("invalid trial assignment")
        for position, trial in enumerate(trials, 1):
            balance[(trial["example"], trial["arm"])].update([f'edit_{trial["edit_side"]}', f"position_{position}"])
    return {f"{name}/{arm}": dict(counts) for (name, arm), counts in balance.items()}


def summarize(fractions, product):
    """Per-arm listener-cluster analysis; only a product arm at full size can qualify."""
    n = len(fractions)
    if not n:
        return {"listeners": 0, "mean_listener_win_fraction": None, "hall_lower_bound": None,
                "hoeffding_lower_95_bound": None, "stage": "pending_human_votes", "target_met": None}
    bound = lower_bound(fractions)
    stage = "formative_pilot" if n < PLANNED_LISTENERS else "confirmatory"
    return {"listeners": n, "mean_listener_win_fraction": sum(fractions) / n,
            "hall_lower_bound": bound, "hoeffding_lower_95_bound": hoeffding_lower_bound(fractions),
            "stage": stage,
            # A pilot below the planned size cannot qualify the target either way.
            "target_met": bound > TARGET if product and stage == "confirmatory" else None}


def grade(key, ballots):
    balance = check_key(key)
    assignments, examples = key["assignments"], key["examples"]
    seen = set()
    votes = Counter()
    wins_by_listener = {}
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
        tally = wins_by_listener[listener] = Counter()
        for trial, answer in zip(trials, answers):
            if (not isinstance(answer, dict) or set(answer) != {"harshness", "attack"}
                    or any(not isinstance(v, str) or v not in CHOICES for v in answer.values())):
                raise ValueError("invalid vote")
            side = trial["edit_side"]
            win = answer["harshness"] == side and answer["attack"] in {side, "tie"}
            cell = (trial["example"], trial["arm"])
            votes.update({cell + ("judgments",): 1, cell + ("wins",): int(win),
                          cell + ("harshness_ties",): int(answer["harshness"] == "tie"),
                          cell + ("attack_ties",): int(answer["attack"] == "tie")})
            tally.update({(trial["arm"], "judgments"): 1, (trial["arm"], "wins"): int(win)})

    arms = sorted({arm for details in examples.values() for arm in details["arms"]})
    by_arm = {}
    for arm in arms:
        fractions = [t[(arm, "wins")] / t[(arm, "judgments")] for t in wins_by_listener.values()]
        judgments = sum(t[(arm, "judgments")] for t in wins_by_listener.values())
        wins = sum(t[(arm, "wins")] for t in wins_by_listener.values())
        role = ("product" if arm in PRODUCT_ARMS else
                "positive control (sensitivity check; cannot qualify ToneScope)"
                if arm == POSITIVE_CONTROL_ARM else "demonstration")
        by_arm[arm] = {"role": role, "judgments": judgments, "wins": wins,
                       "rate": wins / judgments if judgments else None,
                       **summarize(fractions, arm in PRODUCT_ARMS)}

    def cells(name, arm):
        return {field: votes[(name, arm, field)] for field in ("judgments", "wins", "harshness_ties", "attack_ties")}

    coverage = {}
    for group in ("player", "recording"):
        grouped = {}
        for name, details in examples.items():
            for arm in details["arms"]:
                tally = grouped.setdefault(details[group], {}).setdefault(arm, Counter())
                tally["excerpts"] += 1
                tally.update(cells(name, arm))
        coverage[group] = {label: {arm: dict(t) for arm, t in per_arm.items()} for label, per_arm in grouped.items()}
    product = [by_arm[a] for a in arms if a in PRODUCT_ARMS]
    return {"status": "scored" if seen else "pending_human_votes",
            "condition": key["condition"], "showcase_sha256": key["showcase_sha256"],
            "prepared_listeners": len(assignments), "listeners": len(seen),
            "planned_listeners": PLANNED_LISTENERS, "target": TARGET,
            "target_met": product[0]["target_met"] if product else None,
            "analysis": "one-sided Hall skewness-corrected t bound on mean per-listener win fraction, per arm",
            "hall_nominal_confidence": HALL_CONFIDENCE,
            "arms": by_arm, "coverage": coverage, "assignment_audit": balance, "audio_audit": examples,
            "by_excerpt": {f"{name}/{arm}": cells(name, arm)
                           for name, details in examples.items() for arm in details["arms"]}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    pack = sub.add_parser("prepare", help="verify a render and create separate participant folders")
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
