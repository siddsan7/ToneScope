"""Show that the exact declared-delay null catches a one-sample product fault.

Usage: python scripts/test-delay-mutation.py --build-dir build/windows-dev [--output DIR]

Runs CMP-DELAY-DECLARED-001 three times against tonescope_cli: on the normal
build (must pass), with a one-sample latency fault injected into
libs/analysis/src/Analysis.cpp for 32-sample delays (must fail on the exact
null), and again after restoring and rebuilding (must pass). The source file is
restored byte for byte in a finally block and the script refuses to start if it
has uncommitted changes. Evidence is written to --output/evidence.json.
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "libs/analysis/src/Analysis.cpp"
NEEDLE = b" Comparison invalid;"
FAULT = b" if(latency==32)++latency;"
CASE = ("CMP-DELAY-DECLARED-001", ["CMP-DELAY"], ["TS-005"])


def default_cmake():
    for candidate in (".tools/cmake-pinned/cmake/data/bin/cmake.exe", ".tools/python/cmake/data/bin/cmake.exe"):
        if (ROOT / candidate).is_file():
            return str(ROOT / candidate)
    return shutil.which("cmake") or "cmake"


def build(cmake, build_dir, log):
    command = [cmake, "--build", str(build_dir), "--config", "Release", "--target", "tonescope_cli"]
    if os.name == "nt":
        command += ["--", "/m:2", "/nr:false"]
    with open(log, "w", encoding="utf-8") as stream:
        code = subprocess.run(command, cwd=ROOT, stdout=stream, stderr=subprocess.STDOUT).returncode
    if code:
        raise RuntimeError(f"CLI build failed ({code}); see {log}")


def run_case(cli, output):
    sys.path.insert(0, str(ROOT / "evals"))
    from run import Runner
    runner = Runner(SimpleNamespace(output=str(output), cli=str(cli), suite="integration"))
    runner.case(*CASE, runner.delay_alignment)
    result = runner.results[0]
    return {"status": result["status"], "reason": result["reason"], "output": str(output),
            "cli_sha256": hashlib.sha256(Path(cli).read_bytes()).hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--build-dir", type=Path, required=True)
    parser.add_argument("--cmake", default=default_cmake())
    parser.add_argument("--cli", type=Path, help="defaults to <build-dir>/tonescope_cli_artefacts/Release/tonescope_cli.exe")
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts/delay-mutation")
    args = parser.parse_args()
    build_dir = args.build_dir.resolve()
    cli = (args.cli or build_dir / "tonescope_cli_artefacts/Release" / ("tonescope_cli.exe" if os.name == "nt" else "tonescope_cli")).resolve()
    output = args.output.resolve()
    if output.exists():
        raise SystemExit(f"output already exists: {output}")
    output.mkdir(parents=True)
    dirty = subprocess.run(["git", "status", "--porcelain", "--", str(SOURCE)], cwd=ROOT, capture_output=True, text=True)
    if dirty.returncode or dirty.stdout.strip():
        raise SystemExit("Analysis.cpp has local changes or Git is unavailable; refusing to mutate it")
    original = SOURCE.read_bytes()
    if original.count(NEEDLE) != 1:
        raise SystemExit("expected exactly one mutation point in Analysis.cpp")
    newline = b"\r\n" if b"\r\n" in original else b"\n"
    evidence = {"schema_version": 1, "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
                "commit": subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip(),
                "mutation": {"file": "libs/analysis/src/Analysis.cpp", "after": NEEDLE.decode(), "inserted": FAULT.decode()},
                "source_sha256": hashlib.sha256(original).hexdigest(), "runs": {}}
    build(args.cmake, build_dir, output / "build-normal.log")
    evidence["runs"]["normal"] = run_case(cli, output / "normal")
    try:
        SOURCE.write_bytes(original.replace(NEEDLE, NEEDLE + newline + FAULT))
        build(args.cmake, build_dir, output / "build-mutant.log")
        evidence["runs"]["mutant"] = run_case(cli, output / "mutant")
    finally:
        SOURCE.write_bytes(original)
    if SOURCE.read_bytes() != original:
        raise RuntimeError("Analysis.cpp restoration mismatch")
    build(args.cmake, build_dir, output / "build-restored.log")
    evidence["runs"]["restored"] = run_case(cli, output / "restored")
    runs = evidence["runs"]
    evidence["passed"] = (runs["normal"]["status"] == "pass" and runs["restored"]["status"] == "pass"
                          and runs["mutant"]["status"] == "fail"
                          and "declared-delay exact null" in (runs["mutant"]["reason"] or ""))
    (output / "evidence.json").write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    for name, run in runs.items():
        print(f"{name}: {run['status']} {run['reason'] or ''}")
    print("delay mutation " + ("caught" if evidence["passed"] else "NOT caught"))
    return 0 if evidence["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
