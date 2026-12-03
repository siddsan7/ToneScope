"""Seal the level holdout's paired inputs offline. This module cannot invoke a provider.

Renders every holdout task's baseline with the native CLI, fixes the 225 scored
and 6 setup admissions, and writes a manifest bound to the holdout protocol.
The reviewed v1 path (`live_freeze.py`) is reused, not changed.
"""
import argparse
from collections import Counter
import copy
import hashlib
import json
from pathlib import Path

from holdout_protocol import validate
from level_audio import measure_audio
from level_tasks import ROOT, canonical_hash, fixture_samples, load_corpus, load_holdout
from live_evidence import inside, read_json, write_json
from live_freeze import native, render, runtime_identity
from oracles import sha256, write_float_wav
from provenance import source_identity

CLASSIFICATION = "frozen-level-holdout-agent-authored"
SETUP_SLOTS = 6


def schedule(tasks, protocol):
    """Task-major order fixed before collection. Repeats are fresh sessions, never replacements."""
    plan = protocol["schedule"]
    if len(tasks) != plan["holdout_tasks"] or len({t["key"] for t in tasks}) != len(tasks):
        raise ValueError("requires every holdout task once")
    arms = [(arm, 1) for arm in plan["paired_arms"]] + [("model", plan["repetitions"])]
    rows = []
    for task in tasks:
        for arm, repeats in arms:
            for repeat in range(repeats):
                attempt = f"{task['key']}-{arm}-{repeat}"
                rows.append({"attempt_id": attempt, "request_id": "r_" + hashlib.sha256(attempt.encode()).hexdigest()[:24],
                             "task_key": task["key"], "subset": task["subset"], "arm": arm, "repeat": repeat,
                             "input_sha256": task["input_sha256"]})
    return rows


def reserved_requests(setup_task):
    return [{"request_slot": f"setup-{i}", "request_id": f"r_setup_{i}", "kind": "setup", "status": "blocked",
             "task_key": setup_task["key"], "prompt": setup_task["input"]["prompt"]} for i in range(SETUP_SLOTS)]


def admissions(tasks, rows, reserved):
    prompts = {t["key"]: t["input"]["prompt"] for t in tasks}
    entries = [{"request_id": r["request_id"], "prompt_sha256": hashlib.sha256(prompts[r["task_key"]].encode()).hexdigest(),
                "role": "scored"} for r in rows if r["arm"] == "model"]
    entries += [{"request_id": r["request_id"], "prompt_sha256": hashlib.sha256(r["prompt"].encode()).hexdigest(),
                 "role": r["kind"]} for r in reserved]
    return sorted(entries, key=lambda a: a["request_id"])


def check_admissions(entries, protocol):
    plan = protocol["schedule"]
    if (len(entries) != plan["maximum_requests"] or len({a["request_id"] for a in entries}) != len(entries)
            or Counter(a["role"] for a in entries) != {"scored": plan["scored_requests"], "setup": plan["setup_requests"]}):
        raise ValueError("admission role counts")


def verify_manifest(root, manifest):
    protocol = read_json(ROOT / "evals/holdout_protocol.json")
    checked = validate()
    if canonical_hash({k: v for k, v in manifest.items() if k != "manifest_sha256"}) != manifest["manifest_sha256"]:
        raise ValueError("manifest digest mismatch")
    if (manifest.get("classification") != CLASSIFICATION or manifest.get("retries") != 0
            or manifest["identities"]["protocol_sha256"] != checked["protocol_sha256"]
            or manifest.get("provider_route") != checked["provider_route"]
            or manifest.get("gates_sha256") != protocol["gates_sha256"]):
        raise ValueError("experiment classification, protocol or dispatch policy changed")
    if manifest["schedule"] != schedule(manifest["tasks"], protocol):
        raise ValueError("schedule drift")
    if manifest["reserved_requests"] != reserved_requests(manifest["setup_task"]):
        raise ValueError("reserved_admission_binding")
    entries = admissions([*manifest["tasks"], manifest["setup_task"]], manifest["schedule"], manifest["reserved_requests"])
    check_admissions(entries, protocol)
    if manifest["admissions"] != entries or canonical_hash(entries) != manifest["admissions_sha256"]:
        raise ValueError("admission_prompt_schedule_binding")
    for artifact in manifest["artifacts"]:
        if sha256(inside(root, artifact["path"])) != artifact["sha256"]:
            raise ValueError("frozen artifact tamper")
    return manifest


def freeze(args):
    checked = validate()
    protocol = read_json(ROOT / "evals/holdout_protocol.json")
    out, cli = args.output.resolve(), args.cli.resolve()
    if out.exists():
        raise ValueError("fresh_output_required")
    holdout, development = load_holdout(), load_corpus()
    out.mkdir(parents=True)
    (out / "sources").mkdir()
    (out / "tasks").mkdir()
    runtime = args.lockfile.resolve().parent
    current_source, current_adapter = source_identity(ROOT), runtime_identity(runtime)
    identities = {"binary_sha256": sha256(cli), "compiled": native(cli, ["build-info"]),
                  "source_snapshot_sha256": current_source, "adapter_prompt_sha256": current_adapter,
                  "lockfile_sha256": sha256(args.lockfile), "protocol_sha256": checked["protocol_sha256"]}
    if any(not isinstance(identities[k], str) or len(identities[k]) != 64 for k in ("source_snapshot_sha256", "adapter_prompt_sha256")):
        raise ValueError("explicit_full_source_and_adapter_identity_required")
    properties = read_json(ROOT / "libs/contracts/session.schema.json")["properties"]["parameters"]["properties"]
    defaults = {k: copy.deepcopy(v["default"]) for k, v in properties.items() if "default" in v}
    defaults["order"] = [0, 1, 2]

    def sources(prefix, corpus):
        paths = {}
        for name, spec in corpus["fixtures"].items():
            path = out / "sources" / f"{prefix}-{name}.wav"
            write_float_wav(path, fixture_samples(spec, corpus["frames"]), corpus["sample_rate"])
            if sha256(path) != spec["sha256"]:
                raise ValueError("locked_source_drift")
            paths[name] = path
        return paths

    def add(key, task, source, dataset):
        parameters = {**defaults, "outputDb": task["authorized_output_db"]["value"]}
        folder = out / "tasks" / key
        folder.mkdir()
        baseline, manifest = render(cli, source, parameters, folder, "baseline")
        measurements = measure_audio(baseline)
        binding = {"source_sha256": sha256(source), "graph_sha256": manifest["graph_sha256"],
                   "selection_samples": [0, measurements["frames"]], "sample_rate": measurements["sample_rate"],
                   "channels": measurements["channels"], "frames": measurements["frames"],
                   "latency_samples": manifest["latency_samples"], "binary_sha256": identities["binary_sha256"]}
        data = {"prompt": task["prompt"], "untrusted_label": task["untrusted_label"],
                "source": source.relative_to(out).as_posix(), "source_group": task["source_group"],
                "parameters": parameters,
                "controls": [{"stage_id": "output", "parameter_id": "outputDb", "unit": "dB", **task["authorized_output_db"]}],
                "binding": binding, "baseline": baseline.relative_to(out).as_posix(), "baseline_sha256": sha256(baseline),
                "passages": None, "processing": {k: parameters.get(k, False) for k in ("compressor", "multiband", "equalizer", "drive")}}
        return {"key": key, "set": dataset, "family": "level", "subset": task.get("subset"), "category": task["category"],
                "source_group": task["source_group"], "reference": task, "input": data, "input_sha256": canonical_hash(data)}

    holdout_sources = sources("holdout", holdout)
    tasks = [add("holdout-" + t["task_id"], t, holdout_sources[t["fixture_id"]], "holdout") for t in holdout["tasks"]]
    # Setup slots exercise the pipeline on a public development no-op task, never a holdout prompt.
    public = next(t for t in development["tasks"] if t["expected_status"] == "noop")
    setup_task = add("setup-" + public["task_id"], public, sources("development", development)[public["fixture_id"]], "setup")
    rows = schedule(tasks, protocol)
    reserved = reserved_requests(setup_task)
    entries = admissions([*tasks, setup_task], rows, reserved)
    check_admissions(entries, protocol)
    if sha256(cli) != identities["binary_sha256"] or source_identity(ROOT) != current_source or runtime_identity(runtime) != current_adapter:
        raise ValueError("identity_changed_during_freeze")
    # Native sidecars hold trusted host paths; the allowlist binds all audio and configuration.
    artifacts = [{"path": p.relative_to(out).as_posix(), "sha256": sha256(p)} for p in sorted(out.rglob("*"))
                 if p.is_file() and not p.name.endswith(".wav.json")]
    plan = protocol["schedule"]
    manifest = {"schema_version": 1, "classification": CLASSIFICATION, "identities": identities,
                "holdout": protocol["holdout"], "gates_sha256": protocol["gates_sha256"],
                "provider_route": checked["provider_route"], "tasks": tasks, "setup_task": setup_task, "schedule": rows,
                "reserved_requests": reserved, "admissions": entries, "admissions_sha256": canonical_hash(entries),
                "retries": 0, "setup_slots": plan["setup_requests"], "lifecycle_slots": plan["lifecycle_requests"],
                "maximum_requests": plan["maximum_requests"], "maximum_generations": plan["maximum_generations"],
                "artifacts": artifacts}
    manifest["manifest_sha256"] = canonical_hash(manifest)
    verify_manifest(out, manifest)
    write_json(out / "manifest.json", manifest)
    seal = {"manifest_sha256": manifest["manifest_sha256"], "protocol_sha256": checked["protocol_sha256"],
            "corpus_sha256": protocol["holdout"]["corpus_sha256"], "tasks": len(tasks),
            "subsets": dict(Counter(f"{t['subset']}/{t['reference']['expected_status']}" for t in tasks)),
            "scheduled_rows": len(rows), "admissions": dict(Counter(a["role"] for a in entries)),
            "provider_route": checked["provider_route"], "actual_model_calls": 0}
    write_json(out / "seal.json", seal)
    return seal


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("cli", "output", "lockfile"):
        parser.add_argument("--" + flag, type=Path, required=True)
    print(json.dumps(freeze(parser.parse_args())))
