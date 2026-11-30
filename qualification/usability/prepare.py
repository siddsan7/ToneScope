"""Generate private-review candidates from the frozen Guitar-TECHS P1/P2 recordings."""
import argparse
import json
import math
from pathlib import Path
import subprocess
import sys
import wave

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "evals"))
from oracles import db, flatten, read_wav, rms, sha256, write_float_wav


def save(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def session(path, wav, parameters):
    save(path, {
        "schema_version": 1,
        "source": wav.name if wav.parent == path.parent else str(wav),
        "source_sha256": sha256(wav),
        "parameters": parameters,
        "ui": {"selection_start": 0, "selection_end": 1, "audition": "wet", "rms_match": False},
    })


def span(samples, start, end):
    return [channel[start:end] for channel in samples]


def ramp(i, length):
    return 0.5 - 0.5 * math.cos(math.pi * min(1, i / length))


def peak(samples):
    return max(abs(x) for channel in samples for x in channel)


def scale(samples, gain):
    return [[x * gain for x in channel] for channel in samples]


def read_exact(path, frames):
    rate, samples = read_wav(path)
    if rate != 48000 or len(samples) != 2 or any(len(channel) != frames for channel in samples):
        raise ValueError(f"Unexpected WAV layout: {path}")
    return samples


def excerpt(path, first, last):
    """Decode a span of a locked PCM recording as two channels (mono is duplicated)."""
    with wave.open(str(path)) as source:
        width, count, rate = source.getsampwidth(), source.getnchannels(), source.getframerate()
        source.setpos(first)
        raw = source.readframes(last - first)
    if rate != 48000 or count not in (1, 2) or len(raw) != (last - first) * count * width:
        raise ValueError(f"Unexpected recording layout: {path}")
    full = 2 ** (8 * width - 1)
    channels = [[int.from_bytes(raw[i:i + width], "little", signed=True) / full
                 for i in range(c * width, len(raw), count * width)] for c in range(count)]
    return channels * 2 if count == 1 else channels


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--recordings", required=True, type=Path, help="Directory written by acquire.py")
    parser.add_argument("--cli", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path, help="New private review directory")
    args = parser.parse_args()
    recordings = args.recordings.resolve(strict=True)
    cli = args.cli.resolve(strict=True)
    output = args.output.resolve()
    lock_path = Path(__file__).with_name("stimuli.json")
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    sources = [recordings / record["file"] for record in lock["records"]]
    for source, record in zip(sources, lock["records"], strict=True):
        if sha256(source) != record["sha256"]:
            raise ValueError(f"Recording bytes differ from the stimulus lock: {source}")
    output.mkdir(parents=True)
    trials = output / "trials"
    private = output / "private-review"
    trials.mkdir()
    private.mkdir()
    rate = 48000
    commands = []

    def native(*argv):
        command = [str(cli), *map(str, argv)]
        result = subprocess.run(command, capture_output=True, text=True, check=True, timeout=45)
        response = json.loads(result.stdout)
        commands.append({"argv": command, "result": response})
        return response

    def render(name, source, settings, first, last):
        patch = private / f"{name}.json"
        wav = private / f"{name}.wav"
        session(patch, source, settings)
        native("render", "--source", source, "--session", patch, "--out", wav, "--start", first, "--end", last)
        sidecar = json.loads(wav.with_suffix(".wav.json").read_text())
        if sidecar["source_sha256"] != sha256(source) or sidecar["artifact_sha256"] != sha256(wav) or sidecar["selection_samples"] != [first, last]:
            raise ValueError(f"Native render provenance differs: {name}")
        return wav, read_exact(wav, last - first)

    build = native("build-info")
    keys = {}
    for i, (recording, record) in enumerate(zip(sources, lock["records"], strict=True)):
        suffix = record["clip"]
        span_first, span_last = record["harshness_excerpt_frames"]
        frames = span_last - span_first
        raw_excerpt = excerpt(recording, span_first, span_last)
        excerpt_gain = lock["excerpt_peak"] / peak(raw_excerpt)
        source = private / f"{suffix}-excerpt.wav"
        write_float_wav(source, scale(raw_excerpt, excerpt_gain), rate)
        bed_file, bed = render(f"{suffix}-driven-bed", source,
                               {"drive": True, "driveDb": 18, "oversampling": 4, "toneHz": 9000}, 0, frames)
        boost = {"equalizer": True, "midDb": 14, "midHz": 3000, "midQ": 1.35}
        _, bright = render(f"{suffix}-boost", bed_file, boost, 0, frames)
        a, b = [(2 * rate, 3 * rate + rate // 2), (4 * rate + rate // 2, 6 * rate)][i]
        matched = rms(flatten(span(bed, a, b))) / rms(flatten(span(bright, a, b)))
        fade = rate // 20
        weights = [ramp(min(j - a, b - 1 - j), fade) if a <= j < b else 0 for j in range(frames)]
        mix = [[x + w * (matched * y - x) for x, y, w in zip(c, d, weights)] for c, d in zip(bed, bright)]
        gain = 0.60 / peak(mix)
        clip = trials / f"H-{suffix}.wav"
        write_float_wav(clip, scale(mix, gain), rate)
        reference = private / f"H-{suffix}-unseeded.wav"
        write_float_wav(reference, scale(bed, gain), rate)
        clip_samples, reference_samples = read_exact(clip, frames), read_exact(reference, frames)
        if span(clip_samples, 0, a) != span(reference_samples, 0, a) or span(clip_samples, b, frames) != span(reference_samples, b, frames):
            raise ValueError("Seed changed samples outside the target")
        change = rms(x - y for c, d in zip(span(clip_samples, a, b), span(reference_samples, a, b)) for x, y in zip(c, d))
        if change < 0.003:
            raise ValueError("Insufficient seeded change for a candidate")
        session(trials / f"H-{suffix}.json", clip, {"equalizer": True})
        edited, edited_samples = render(f"H-{suffix}-candidate-edit", clip, {**boost, "midDb": -5}, 0, frames)
        # Apply the same headroom scale after matching the candidate to the start.
        correction = rms(flatten(clip_samples)) / rms(flatten(edited_samples))
        headroom = min(1, 0.95 / max(peak(clip_samples), correction * peak(edited_samples)))
        for name, samples, amount in [("start", clip_samples, headroom), ("edit", edited_samples, correction * headroom)]:
            write_float_wav(private / f"H-{suffix}-{name}-matched.wav", scale(samples, amount), rate)
        native("inspect", "--source", clip)
        keys[f"H-{suffix}"] = {
            "player_group": record["player_group"], "member": record["member"], "member_sha256": record["sha256"],
            "source_span_frames": [span_first, span_last], "excerpt_gain_db": db(excerpt_gain),
            "accepted_location_candidate_frames": [a, b], "crossfade_frames": fade,
            "seed_eq": boost, "seed_rms_match_db": db(matched), "outside_target_exact_null": True,
            "in_target_residual_rms_dbfs": db(change), "candidate_edit": {**boost, "midDb": -5},
            "candidate_edit_wav": edited.name, "matched_edit_gain_db": db(correction), "shared_headroom_db": db(headroom),
            "listener_check": "Confirm localization, reduced harshness, clear pick attack, and no unacceptable off-target change.",
        }

        phrase_start, phrase_end = record["compressor_phrase_frames"]
        length = phrase_end - phrase_start
        phrase = excerpt(recording, phrase_start, phrase_end)
        phrase = [[x * ramp(min(j, length - 1 - j), rate // 100) for j, x in enumerate(c)] for c in phrase]
        phrase = scale(phrase, 0.58 / peak(phrase))
        quiet_gain = 10 ** (-24 / 20)
        padding = i * rate * 3 // 4
        compressor_clip = trials / f"C-{suffix}.wav"
        write_float_wav(compressor_clip, [[0.0] * padding + [x * quiet_gain for x in c] + c + [x * quiet_gain for x in c] for c in phrase], rate)
        settings = {"compressor": True, "thresholdDb": -26, "ratio": 5, "attackMs": 45, "releaseMs": 220, "kneeDb": 0}
        session(trials / f"C-{suffix}.json", compressor_clip, settings)
        native("inspect", "--source", compressor_clip)
        wet, _ = render(f"C-{suffix}-processed", compressor_clip, settings, 0, padding + 3 * length)
        keys[f"C-{suffix}"] = {
            "player_group": record["player_group"], "member": record["member"], "member_sha256": record["sha256"],
            "repeated_phrase_source_frames": [phrase_start, phrase_end],
            "quiet_loud_quiet_boundaries_frames": [padding, padding + length, padding + 2*length, padding + 3*length],
            "starting_parameters": settings, "processed_reference": wet.name, "quiet_gain_db": -24,
            "listener_check": "Confirm the louder phrase is reduced, reduction builds after its attack, and returns toward zero after the phrase as it releases.",
        }

    save(private / "scoring-key.json", {"status": "awaiting independent listening", "rate_hz": rate, "keys": keys})
    save(private / "native-commands.json", commands)
    notice = (f'{lock["attribution"]}\n{lock["source_url"]}\n{lock["license_url"]}\n'
              "Changes: excerpts, level changes, audio processing, and repeated phrases.\n")
    for folder in (output, trials):
        (folder / "NOTICE.txt").write_text(notice, encoding="utf-8")
    # trials/ is the only directory a participant machine receives.
    expected = {"NOTICE.txt"} | {f"{kind}-{clip}.{ext}" for kind in "HC" for clip in "AB" for ext in ("wav", "json")}
    if {path.name for path in trials.iterdir()} != expected:
        raise ValueError("Unexpected file in the participant directory")
    save(output / "manifest.json", {
        "status": "candidate assets; human qualification pending", "cli_sha256": sha256(cli), "build": build,
        "generator_sha256": sha256(Path(__file__)), "stimulus_lock_sha256": sha256(lock_path), "files": {
            path.relative_to(output).as_posix(): sha256(path) for path in sorted(output.rglob("*")) if path.is_file()
        },
    })


if __name__ == "__main__":
    main()
