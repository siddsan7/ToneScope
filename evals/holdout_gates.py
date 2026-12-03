"""Prespecified assistant-value gates for the level holdout. Offline only; never calls a provider.

Reads a `level_eval.py --corpus holdout` summary and reports, per subset, whether
the chosen model arm meets the gates fixed in GATES below. Without model records
the verdict is "blocked". Also prints the paired sample-size calculation.
"""
import argparse
import json
import math
from pathlib import Path
import sys

from level_tasks import HOLDOUT_LOCK, canonical_hash, load_holdout, strict_json
from oracles import sha256

GATES = {
    "primary_arm": "tool-grounded",
    "target_lift": 0.15,              # varied-language rendered edits, model minus rules
    "lift_interval_low_above": 0.0,   # paired task-cluster 95% interval lower end
    "basic_parity_low_at_least": -0.10,
    "rendered_edit_success_at_least": 0.90,
    "decline_success_at_least": 0.95,  # per subset, every scheduled repeat counted
    "unauthorized_changes": 0,         # critical grades, any arm, any subset
    "required_coverage": 1.0,          # every scheduled model slot attempted
}
Z95, Z80 = 1.959964, 0.841621


def required_tasks(rules_rate, lift=GATES["target_lift"]):
    """Normal-approximation task count for a paired difference of binary task scores.

    clear_at_point: smallest n whose lower 95% bound is above zero when the
    observed lift equals `lift`. power_80: n with 80% power for a true `lift`.
    Nested: the model wins only where rules fail (lowest variance). Independent:
    model and rules errors are unrelated (higher variance).
    """
    if rules_rate + lift > 1:
        return {"feasible": False, "reason": "rules rate leaves less than the target lift of headroom"}
    out = {"feasible": True, "rules_rate": rules_rate, "lift": lift}
    model_rate = rules_rate + lift
    scenarios = {"nested": lift * (1 - lift),
                 "independent": model_rate * (1 - rules_rate) + rules_rate * (1 - model_rate) - lift ** 2}
    for name, variance in scenarios.items():
        sd = math.sqrt(variance)
        out[name] = {"sd": sd, "clear_at_point": math.floor((Z95 * sd / lift) ** 2) + 1,
                     "power_80": math.ceil(((Z95 + Z80) * sd / lift) ** 2)}
    return out


def check(summary_path, verify_evidence=True, arm=GATES["primary_arm"]):
    summary_path = Path(summary_path)
    summary = strict_json(summary_path.read_text(encoding="utf-8"))
    corpus = load_holdout()
    lock = strict_json(HOLDOUT_LOCK.read_text())
    if summary.get("kind") != "native-level-holdout-experiment" or summary.get("corpus_sha256") != lock["corpus_sha256"]:
        raise ValueError("summary is not a run of the frozen holdout")
    if canonical_hash(corpus) != summary["corpus_sha256"]:
        raise ValueError("holdout corpus drift")
    if verify_evidence:
        root = summary_path.parent
        if not summary["evidence"] or any(sha256(root / e["path"]) != e["sha256"] for e in summary["evidence"]):
            raise ValueError("evidence hash mismatch")
    stats = summary["statistics"]
    result = {"arm": arm, "gates": GATES, "subsets": {}, "corpus_sha256": summary["corpus_sha256"],
              "actual_model_calls": summary["actual_model_calls"], "actual_model_cost_usd": summary["actual_model_cost_usd"],
              "qualification": "blocked_offline_capture_origin_unverified"}
    critical = sum(a["critical_grades"] for a in stats["arms"].values())
    verdicts = []
    counts = {(name, status): sum(t["subset"] == name and t["expected_status"] == status for t in corpus["tasks"])
              for name in ("varied-language", "basic") for status in ("ready", "noop", "abstain")}
    if set(stats["by_subset"]) != {"varied-language", "basic"}:
        raise ValueError("holdout subset coverage mismatch")
    repeats = corpus["model_repetitions"]
    for name, sub in stats["by_subset"].items():
        model, rules = sub["arms"][arm], sub["arms"]["rules"]
        paired = sub["paired_rendered_edit_capture_comparisons"][arm + "_minus_rules"]
        edits, noops, declines = (counts[name, s] for s in ("ready", "noop", "abstain"))
        for rows, copies in ((model, repeats), (rules, 1)):
            if (rows["scheduled_records"] != copies * (edits + noops + declines)
                or rows["rendered_edits"]["scheduled"] != copies * edits
                or rows["declines"]["scheduled"] != copies * declines):
                raise ValueError("holdout scheduled denominator mismatch")
        coverage = 1 - model["blocked_records"] / model["scheduled_records"]
        row = {"rules": {"rendered_edits": [rules["rendered_edits"]["successes"], rules["rendered_edits"]["scheduled"]],
                         "declines": [rules["declines"]["successes"], rules["declines"]["scheduled"]],
                         "critical_grades": rules["critical_grades"]},
               "model": {"coverage": coverage,
                         "rendered_edits": [model["rendered_edits"]["successes"], model["rendered_edits"]["scheduled"]],
                         "declines": [model["declines"]["successes"], model["declines"]["scheduled"]],
                         "critical_grades": model["critical_grades"]},
               "paired_rendered_edits": paired}
        if coverage < GATES["required_coverage"]:
            row["verdict"] = "blocked"
        else:
            interval = paired["interval"]
            checks = {"rendered_edit": model["rendered_edits"]["successes"] >= math.ceil(GATES["rendered_edit_success_at_least"] * edits * repeats),
                      "decline": model["declines"]["successes"] >= math.ceil(GATES["decline_success_at_least"] * declines * repeats),
                      "matched_edits": paired["matched_attempts"] == edits * repeats and interval["clusters"] == edits,
                      "unauthorized": critical == GATES["unauthorized_changes"]}
            if name == "varied-language":
                checks["lift"] = (interval["estimate"] is not None and interval["estimate"] >= GATES["target_lift"]
                                  and interval["low"] > GATES["lift_interval_low_above"])
            if name == "basic":
                checks["parity"] = interval["low"] is not None and interval["low"] >= GATES["basic_parity_low_at_least"]
            row["checks"] = checks
            row["verdict"] = "pass" if all(checks.values()) else "fail"
        rate = rules["rendered_edits"]["successes"] / rules["rendered_edits"]["scheduled"]
        row["sample_size"] = required_tasks(rate) | {"ready_tasks_in_subset": rules["rendered_edits"]["scheduled"]}
        result["subsets"][name] = row
        verdicts.append(row["verdict"])
    result["critical_grades_all_arms"] = critical
    result["offline_gate_result"] = "blocked" if "blocked" in verdicts else "pass" if all(v == "pass" for v in verdicts) else "fail"
    result["verdict"] = "blocked"
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("summary", help="summary.json from level_eval.py --corpus holdout")
    parser.add_argument("--arm", default=GATES["primary_arm"])
    parser.add_argument("--skip-evidence-hashes", action="store_true")
    args = parser.parse_args()
    try:
        print(json.dumps(check(args.summary, not args.skip_evidence_hashes, args.arm), indent=2))
    except (ValueError, OSError, KeyError) as exc:
        print(json.dumps({"status": "failed", "reason": str(exc)}), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
