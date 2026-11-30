"""Desktop streamed-selection meter accuracy with an interval-sensitive fixture.

  python evals/streamed_meters.py fixture <source.wav>
  python evals/streamed_meters.py check <probe.json> <source.wav> [--output metrics.json]

The fixture is 121 s of 48 kHz stereo PCM16. Before the late selection used by
tests/ui/long-file-native.mjs (from 0.995 of the file) it is a 0.25/0.125
amplitude tone ending on a full-height frame; inside the selection it is about
-60 dBFS, and the final frame is 0.125. A selection that starts one sample early or ends one sample short
changes RMS and peak by far more than the 0.1 dB gate, and `check` proves this
on the actual interval before comparing meters. References are read from the
file's own samples; the wet reference is dry times the output gain because the
probe runs with every stage off and 0 dB input trim.
"""
import argparse
import json
import math
import struct
import sys
import wave
from pathlib import Path

RATE, FRAMES = 48000, 121 * 48000
BOUNDARY = math.floor(.995 * FRAMES)
GATE_DB = .1


def frame(n):
    if n == BOUNDARY - 1:
        return 8192, 4096
    if n < BOUNDARY:
        return round(8192 * math.sin(2 * math.pi * n / 160)), round(4096 * math.sin(2 * math.pi * n / 160 + .3))
    if n == FRAMES - 1:
        return 4096, -2048
    return round(33 * math.sin(2 * math.pi * n / 96)), round(-17 * math.sin(2 * math.pi * n / 96))


def write_fixture(path):
    period = b"".join(struct.pack("<hh", *frame(n)) for n in range(160))
    quiet = b"".join(struct.pack("<hh", *frame(BOUNDARY + n)) for n in range(96))
    with wave.open(str(path), "wb") as out:
        out.setparams((2, 2, RATE, 0, "NONE", ""))
        tone = BOUNDARY - 1
        out.writeframes(period * (tone // 160) + period[:4 * (tone % 160)])
        out.writeframes(struct.pack("<hh", *frame(tone)))
        tail = FRAMES - 1 - BOUNDARY
        out.writeframes(quiet * (tail // 96) + quiet[:4 * (tail % 96)])
        out.writeframes(struct.pack("<hh", *frame(FRAMES - 1)))


def levels(source, start, end):
    with wave.open(str(source), "rb") as reader:
        if (reader.getnchannels(), reader.getsampwidth(), reader.getframerate(), reader.getnframes()) != (2, 2, RATE, FRAMES):
            raise AssertionError("unexpected fixture format")
        reader.setpos(start)
        values = [x / 32768 for (x,) in struct.iter_unpack("<h", reader.readframes(end - start))]
    return math.sqrt(math.fsum(x * x for x in values) / len(values)), max(map(abs, values))


def db(a, b):
    return 20 * math.log10(a / b)


def check(probe_path, source, output=None):
    probe = json.loads(Path(probe_path).read_text(encoding="utf-8"))
    rows, sensitivity = [], []
    for phase in ("initial", "late", "rerendered"):
        snap = probe[phase]
        meters = snap["selectionSummary"]
        if not (snap["ready"] and snap["revision"] == snap["renderedRevision"] == meters["revision"] and meters["available"]):
            raise AssertionError(f"{phase}: summary is not the current rendered revision")
        knobs = {c["key"]: c["value"] for c in snap["controls"]}
        if snap["latency"] != 0 or knobs["inputDb"] != 0 or any(snap["stages"]):
            raise AssertionError(f"{phase}: probe must run with all stages off, 0 dB input and no latency")
        gain = 10 ** (knobs["outputDb"] / 20)
        start, end = meters["selectionSamples"]
        dry_rms, dry_peak = levels(source, start, end)
        for name, actual, reference in (("dryRms", meters["dryRms"], dry_rms), ("wetRms", meters["wetRms"], dry_rms * gain),
                                        ("wetPeak", meters["wetPeak"], dry_peak * gain)):
            rows.append({"phase": phase, "field": name, "interval": [start, end], "output_db": knobs["outputDb"],
                         "actual": actual, "reference": reference, "reference_dbfs": 20 * math.log10(reference),
                         "error_db": db(actual, reference)})
        if phase != "initial":
            if start != BOUNDARY or end != FRAMES:
                raise AssertionError(f"{phase}: selection [{start}, {end}) does not cover the quiet fixture region")
            for label, s, e in (("start one sample early", start - 1, end), ("end one sample short", start, end - 1)):
                rms, peak = levels(source, s, e)
                shift = {"phase": phase, "shift": label, "rms_change_db": db(rms, dry_rms), "peak_change_db": db(peak, dry_peak)}
                sensitivity.append(shift)
                if abs(shift["rms_change_db"]) <= GATE_DB or abs(shift["peak_change_db"]) <= GATE_DB:
                    raise AssertionError(f"fixture cannot detect '{label}' within the {GATE_DB} dB gate")
    result = {"gate_db": GATE_DB, "readings": rows, "interval_sensitivity": sensitivity,
              "worst_abs_error_db": max(abs(r["error_db"]) for r in rows)}
    if output:
        Path(output).write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    failed = [r for r in rows if not abs(r["error_db"]) <= GATE_DB]
    for r in rows:
        print(f'{r["phase"]:>10} {r["field"]:<7} [{r["interval"][0]}, {r["interval"][1]}) '
              f'{r["reference_dbfs"]:8.3f} dBFS error {r["error_db"]:+.3e} dB')
    for s in sensitivity:
        print(f'{s["phase"]:>10} {s["shift"]}: RMS {s["rms_change_db"]:+.2f} dB, peak {s["peak_change_db"]:+.2f} dB')
    if failed:
        raise AssertionError(f"{len(failed)} streamed meter readings exceed {GATE_DB} dB")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("fixture").add_argument("source", type=Path)
    checker = sub.add_parser("check")
    checker.add_argument("probe", type=Path)
    checker.add_argument("source", type=Path)
    checker.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.command == "fixture":
        write_fixture(args.source)
    else:
        check(args.probe, args.source, args.output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
