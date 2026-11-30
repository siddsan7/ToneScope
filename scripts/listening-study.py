#!/usr/bin/env python3
"""Acquire, extract and render the frozen harshness listening stimuli.

`acquire` downloads only the allowlisted Zenodo files named in
`evals/datasets/listening-stimuli.json` and verifies their published MD5 and
frozen SHA-256. `extract` writes each frozen source recording, byte for byte,
into one folder. `start-sessions` writes the ToneScope session each musician
opens before editing. `render` renders the starting tone and every edit arm
through the ToneScope CLI and writes loudness-matched PCM16 audition copies.
"""

import argparse
import datetime
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import subprocess
import sys
import time
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evals"))
from listening_conditions import (EDIT_SETTINGS, MUSICIAN_ARM, POSITIVE_CONTROL_ARM, START_SETTINGS,
                                  STUDY_CONDITION, diagnostics)
from loudness import integrated_loudness
from oracles import flatten, read_wav, rms, sha256
from public_corpus import safe_listing, write_json

STIMULI = ROOT / "evals/datasets/listening-stimuli.json"
MAX_DOWNLOAD_BYTES = 600_000_000
MAX_LUFS_GAP = 0.05
PEAK_CEILING = 0.95
_spec = importlib.util.spec_from_file_location("showcase", ROOT / "scripts/build-showcase.py")
_showcase = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_showcase)
pcm16 = _showcase.pcm16


def load_stimuli():
    return json.loads(STIMULI.read_text(encoding="utf-8"))


def file_digests(path):
    md5, sha = hashlib.md5(), hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1 << 20):
            md5.update(chunk)
            sha.update(chunk)
    return md5.hexdigest(), sha.hexdigest()


def verify_download(path, expected):
    if path.stat().st_size != expected["bytes"]:
        raise ValueError(f"{path.name}: size differs from the frozen inventory")
    if file_digests(path) != (expected["md5"], expected["sha256"]):
        raise ValueError(f"{path.name}: published MD5 or frozen SHA-256 mismatch")


def downloads(stimuli):
    for corpus in stimuli["corpora"].values():
        for name, item in corpus["downloads"].items():
            yield name, item


def acquire(corpus_dir, deadline_seconds=3600):
    corpus_dir.mkdir(parents=True, exist_ok=True)
    status = {}
    for name, item in downloads(load_stimuli()):
        if not item["url"].startswith("https://zenodo.org/api/records/") or not 0 < item["bytes"] <= MAX_DOWNLOAD_BYTES:
            raise ValueError(f"{name}: download is outside the allowlist or size cap")
        target = corpus_dir / name
        if target.exists():
            verify_download(target, item)
            status[name] = "verified_cache"
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_name(target.name + ".partial")
        deadline = time.monotonic() + deadline_seconds
        request = urllib.request.Request(item["url"], headers={"Accept-Encoding": "identity",
                                                               "User-Agent": "ToneScope-listening-stimuli/1"})
        with partial.open("xb") as stream, urllib.request.urlopen(request, timeout=30) as response:
            if int(response.headers.get("Content-Length", "-1")) != item["bytes"]:
                raise ValueError(f"{name}: unexpected response length")
            size = 0
            while data := response.read1(1 << 16):
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"{name}: acquisition deadline")
                size += len(data)
                if size > item["bytes"]:
                    raise ValueError(f"{name}: response exceeds the frozen size")
                stream.write(data)
        verify_download(partial, item)
        partial.rename(target)
        status[name] = "downloaded_verified"
    return status


def extract(corpus_dir, output):
    stimuli = load_stimuli()
    output.mkdir(parents=True, exist_ok=False)
    archives = {}
    for name, item in downloads(stimuli):
        verify_download(corpus_dir / name, item)
    for excerpt in stimuli["excerpts"]:
        container = corpus_dir / excerpt["download"]
        if excerpt.get("member"):
            if container not in archives:
                archives[container] = zipfile.ZipFile(container)
                safe_listing(archives[container], stimuli["maximum_uncompressed_bytes"])
            data = archives[container].read(excerpt["member"])
        else:
            data = container.read_bytes()
        if hashlib.sha256(data).hexdigest() != excerpt["sha256"]:
            raise ValueError(f'{excerpt["id"]}: frozen source hash mismatch')
        (output / f'{excerpt["id"]}.wav').write_bytes(data)
    for archive in archives.values():
        archive.close()
    return {"status": "extracted", "sources": len(stimuli["excerpts"])}


def source_span(excerpt):
    rate = excerpt["sample_rate_hz"]
    first = excerpt["start_seconds"] * rate
    return first, first + load_stimuli()["excerpt_seconds"] * rate


def checked_source(sources, excerpt):
    path = (sources / f'{excerpt["id"]}.wav').resolve()
    if sha256(path) != excerpt["sha256"]:
        raise ValueError(f'{excerpt["id"]}: source hash mismatch')
    rate, channels = read_wav(path)
    if (rate, len(channels), len(channels[0])) != (excerpt["sample_rate_hz"], excerpt["channels"], excerpt["frames"]):
        raise ValueError(f'{excerpt["id"]}: source dimensions mismatch')
    return path, channels


def start_sessions(sources, output):
    output.mkdir(parents=True, exist_ok=False)
    for excerpt in load_stimuli()["excerpts"]:
        path, _ = checked_source(sources, excerpt)
        first, last = source_span(excerpt)
        write_json(output / f'{excerpt["id"]}.json', {
            "schema_version": 1, "parameters": START_SETTINGS, "source": str(path),
            "source_sha256": excerpt["sha256"],
            "ui": {"selection_start": first / excerpt["frames"], "selection_end": last / excerpt["frames"]}})
    return {"status": "written", "sessions": len(load_stimuli()["excerpts"])}


def musician_parameters(folder, excerpt):
    path = folder / f'{excerpt["id"]}.json'
    document = json.loads(path.read_text(encoding="utf-8"))
    if (document.get("schema_version") != 1 or document.get("source_sha256") != excerpt["sha256"]
            or not isinstance(document.get("parameters"), dict)):
        raise ValueError(f"{path.name}: expected a schema 1 ToneScope session for this recording")
    if document["parameters"] == START_SETTINGS:
        raise ValueError(f"{path.name}: musician session leaves the starting tone unchanged")
    return document["parameters"], sha256(path)


def render(args):
    stimuli = load_stimuli()
    out, cli, sources = args.output.resolve(), args.cli.resolve(), args.sources.resolve()
    out.mkdir(parents=True, exist_ok=False)
    cli_hash = sha256(cli)
    log = []

    def command(*arguments):
        argv = [str(cli), *map(str, arguments)]
        result = subprocess.run(argv, capture_output=True, text=True, timeout=300)
        log.append({"argv": argv, "exit_code": result.returncode, "stdout": result.stdout, "stderr": result.stderr})
        write_json(out / "commands.json", log)
        if result.returncode:
            raise RuntimeError("native command failed; see commands.json")
        return json.loads(result.stdout)

    arms = [POSITIVE_CONTROL_ARM] + ([MUSICIAN_ARM] if args.musician_sessions else [])
    report = {"schema_version": 1, "status": "building", "condition": STUDY_CONDITION,
              "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
              "build_info": command("build-info"), "cli_sha256": cli_hash,
              "script_sha256": sha256(__file__), "stimulus_manifest_sha256": sha256(STIMULI),
              "condition_source_sha256": sha256(ROOT / "evals/listening_conditions.py"),
              "loudness_source_sha256": sha256(ROOT / "evals/loudness.py"),
              "arms": arms, "level_matching": "ITU-R BS.1770-4 gated integrated loudness",
              "examples": []}
    # Pass 1: render every arm and measure it. Each edit is matched to its
    # starting tone; all excerpts then share one playback loudness, the
    # loudest that every excerpt reaches within the peak ceiling.
    plans = []
    for excerpt in stimuli["excerpts"]:
        name, rate = excerpt["id"], excerpt["sample_rate_hz"]
        source, channels = checked_source(sources, excerpt)
        first, last = source_span(excerpt)
        settings = {"start": START_SETTINGS, POSITIVE_CONTROL_ARM: EDIT_SETTINGS}
        session_hashes = {}
        if args.musician_sessions:
            settings[MUSICIAN_ARM], session_hashes[MUSICIAN_ARM] = musician_parameters(args.musician_sessions, excerpt)
        manifests, loudness, peaks = {}, {}, {}
        for arm, parameters in settings.items():
            config, raw = out / f"{name}-{arm}.json", out / f"{name}-{arm}-raw.wav"
            write_json(config, {"schema_version": 1, "parameters": parameters, "source_sha256": excerpt["sha256"]})
            manifest = command("render", "--source", source, "--out", raw, "--session", config,
                               "--start", first, "--end", last)
            raw_rate, selection = read_wav(raw)
            if (raw_rate != rate or len(selection) != len(channels)
                    or any(len(c) != last - first for c in selection)
                    or manifest["source_sha256"] != excerpt["sha256"]
                    or manifest["artifact_sha256"] != sha256(raw)
                    or manifest["selection_samples"] != [first, last]
                    or manifest["alignment_samples"] != manifest["latency_samples"]):
                raise ValueError(f"{name}-{arm}: render provenance or alignment mismatch")
            manifests[arm], loudness[arm] = manifest, integrated_loudness(selection, rate)
            peaks[arm] = max(map(abs, flatten(selection)))
            if loudness[arm] is None or not peaks[arm]:
                raise ValueError(f"{name}-{arm}: render is below the loudness gate")
        if any(manifests[arm]["graph_sha256"] == manifests["start"]["graph_sha256"] for arm in manifests if arm != "start"):
            raise ValueError(f"{name}: an edit arm renders the same processing graph as the starting tone")
        match = {arm: 10 ** ((loudness["start"] - value) / 20) for arm, value in loudness.items()}
        ceiling = PEAK_CEILING / max(peaks[arm] * match[arm] for arm in settings)
        # Browsers play mono on both speakers, which BS.1770 rates 3.01 dB louder than one channel.
        playback = loudness["start"] + (10 * math.log10(2) if excerpt["channels"] == 1 else 0)
        plans.append({"excerpt": excerpt, "settings": settings, "manifests": manifests, "match": match,
                      "session_hashes": session_hashes, "playback": playback,
                      "loudest": playback + 20 * math.log10(ceiling)})
    target = min(plan["loudest"] for plan in plans)
    report["playback_lufs"] = target
    report["mono_playback_offset_lu"] = 10 * math.log10(2)

    # Pass 2: write PCM16 audition copies and verify them from the encoded files.
    for plan in plans:
        excerpt, settings = plan["excerpt"], plan["settings"]
        name, rate = excerpt["id"], excerpt["sample_rate_hz"]
        level = 10 ** ((target - plan["playback"]) / 20)
        measured = {}
        for arm in settings:
            path = out / f"{name}-{arm}.wav"
            selection = read_wav(out / f"{name}-{arm}-raw.wav")[1]
            pcm16(path, [[x * plan["match"][arm] * level for x in c] for c in selection], rate)
            measured[arm] = read_wav(path)[1]
        start_lufs = integrated_loudness(measured["start"], rate)
        start_rms = rms(flatten(measured["start"]))
        example = {"name": name, "player": excerpt["player"], "recording": excerpt["recording"],
                   "instrument": excerpt["instrument"], "source_seconds": [excerpt["start_seconds"],
                   excerpt["start_seconds"] + stimuli["excerpt_seconds"]], "sample_rate_hz": rate,
                   "channels": excerpt["channels"], "start_parameters": START_SETTINGS,
                   "start_render_manifest": plan["manifests"]["start"], "playback_gain_db": 20 * math.log10(level),
                   "start_lufs": start_lufs, "arms": {}}
        _, channels = checked_source(sources, excerpt)
        first, last = source_span(excerpt)
        source_selection = [c[first:last] for c in channels]
        for arm in arms:
            lufs_gap = integrated_loudness(measured[arm], rate) - start_lufs
            if abs(lufs_gap) > MAX_LUFS_GAP:
                raise ValueError(f"{name}-{arm}: loudness gap {lufs_gap:.4f} LU exceeds {MAX_LUFS_GAP}")
            example["arms"][arm] = {
                "parameters": settings[arm], "render_manifest": plan["manifests"][arm],
                "session_sha256": plan["session_hashes"].get(arm),
                "loudness_match_db": 20 * math.log10(plan["match"][arm]),
                "edit_minus_start_lufs": lufs_gap,
                "edit_minus_start_rms_db": 20 * math.log10(rms(flatten(measured[arm])) / start_rms),
                "diagnostics": diagnostics(source_selection, measured["start"], measured[arm], rate)}
        report["examples"].append(example)
    if sha256(cli) != cli_hash:
        raise RuntimeError("CLI changed during rendering")
    credits = [f'{corpus["attribution"]}\nSource: {corpus["source_url"]}\nLicense: {corpus["license_url"]}'
               for corpus in stimuli["corpora"].values()]
    (out / "NOTICE.txt").write_text(
        "\n\n".join(credits) + "\n\nChanges: eight-second excerpts; ToneScope drive and tone processing; "
        "loudness-matched PCM16 audition copies at one playback loudness. No endorsement by the recording authors.\n",
        encoding="utf-8")
    report["status"] = "pass"
    report["evidence"] = [{"path": str(p.relative_to(out)), "sha256": sha256(p)}
                          for p in sorted(out.rglob("*")) if p.is_file() and p.name != "report.json"]
    write_json(out / "report.json", report)
    return {"status": "pass", "output": str(out), "examples": len(report["examples"]), "arms": arms}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    get = sub.add_parser("acquire", help="download and verify the frozen public sources")
    get.add_argument("--corpus", type=Path, required=True)
    unpack = sub.add_parser("extract", help="write the frozen source recordings into a new folder")
    unpack.add_argument("--corpus", type=Path, required=True)
    unpack.add_argument("--output", type=Path, required=True)
    sessions = sub.add_parser("start-sessions", help="write the starting ToneScope session for each recording")
    sessions.add_argument("--sources", type=Path, required=True)
    sessions.add_argument("--output", type=Path, required=True)
    build = sub.add_parser("render", help="render all arms and loudness-matched audition copies")
    build.add_argument("--sources", type=Path, required=True)
    build.add_argument("--cli", type=Path, required=True)
    build.add_argument("--output", type=Path, required=True)
    build.add_argument("--musician-sessions", type=Path,
                       help="folder of <recording id>.json sessions saved in ToneScope under the task protocol")
    args = parser.parse_args()
    try:
        if args.command == "acquire":
            result = acquire(args.corpus)
        elif args.command == "extract":
            result = extract(args.corpus, args.output)
        elif args.command == "start-sessions":
            result = start_sessions(args.sources, args.output)
        else:
            result = render(args)
    except (OSError, ValueError, KeyError, RuntimeError, zipfile.BadZipFile) as error:
        print(json.dumps({"status": "blocked", "reason": str(error)}))
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
