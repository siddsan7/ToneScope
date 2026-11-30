"""Interleaved, CPU-pinned A/B of two CallbackProbe.h revisions (Windows, MSVC).

Run from an x64 Native Tools prompt:
    python tools/probe-bench/ab.py --out artifacts/probe-bench --cpu 0

Each round runs baseline, a second copy of baseline (A/A control) and the
candidate once, in random order. Reported differences are paired within a round.
"""
import argparse
import json
import random
import shutil
import statistics
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HEADER = "apps/desktop/CallbackProbe.h"
METRICS = ("enabled_scope_ns", "record_only_ns")
PERIOD_NS = 512 * 1e9 / 48000


def build(out, name, revision):
    folder = out / name
    folder.mkdir(parents=True, exist_ok=True)
    if revision == "worktree":
        text = (ROOT / HEADER).read_bytes()
    else:
        text = subprocess.check_output(["git", "-C", str(ROOT), "show", f"{revision}:{HEADER}"])
    (folder / "CallbackProbe.h").write_bytes(text)
    subprocess.run(["cl", "/nologo", "/std:c++20", "/EHsc", "/MD", "/O2", "/Ob2", f"/I{folder}",
                    str(Path(__file__).with_name("bench.cpp")), f"/Fo{folder / 'bench.obj'}",
                    f"/Fe{folder / 'bench.exe'}"], check=True)
    return folder / "bench.exe"


def median_interval(values, rng, resamples=10000):
    """Percentile bootstrap 95% interval for the median."""
    medians = sorted(statistics.median(rng.choices(values, k=len(values))) for _ in range(resamples))
    return [medians[int(resamples * 0.025)], medians[int(resamples * 0.975) - 1]]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline", default="9816264")
    parser.add_argument("--candidate", default="worktree", help="git revision, or 'worktree'")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cpu", type=int, default=0)
    parser.add_argument("--rounds", type=int, default=200)
    parser.add_argument("--iterations", type=int, default=500000)
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()
    out = args.out.resolve()
    rng = random.Random(args.seed)

    executables = {"baseline": build(out, "baseline", args.baseline),
                   "candidate": build(out, "candidate", args.candidate)}
    executables["baseline_copy"] = out / "baseline" / "bench-copy.exe"
    shutil.copyfile(executables["baseline"], executables["baseline_copy"])

    samples = {name: {metric: [] for metric in METRICS} for name in executables}
    classes = set()
    for _ in range(args.rounds):
        order = list(executables)
        rng.shuffle(order)
        for name in order:
            fields = subprocess.check_output([str(executables[name]), str(args.cpu), str(args.iterations)],
                                             text=True, timeout=60).split()
            classes.add(int(fields[0]))
            for metric, value in zip(METRICS, fields[1:]):
                samples[name][metric].append(float(value))

    report = {"baseline": args.baseline, "candidate": args.candidate, "rounds": args.rounds,
              "iterations_per_sample": args.iterations, "logical_cpu": args.cpu,
              "efficiency_class": sorted(classes), "seed": args.seed, "results": {}}
    for metric in METRICS:
        entry = {f"{name}_median_ns": statistics.median(values[metric]) for name, values in samples.items()}
        for label, name in (("candidate_minus_baseline", "candidate"), ("aa_control", "baseline_copy")):
            paired = [a - b for a, b in zip(samples[name][metric], samples["baseline"][metric])]
            entry[label] = {"median_paired_difference_ns": statistics.median(paired),
                            "bootstrap_95_ns": median_interval(paired, rng),
                            "percent_of_512_at_48k_period": 100 * statistics.median(paired) / PERIOD_NS}
        report["results"][metric] = entry
    (out / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    (out / "samples.json").write_text(json.dumps(samples) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
