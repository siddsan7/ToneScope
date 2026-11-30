#!/usr/bin/env python3
"""Offline independent evaluation. Exit 0 pass, 1 failure, 2 blocked/configuration."""
import argparse
import datetime
import html
import json
import math
import platform
import subprocess
import sys
import uuid
import traceback
from pathlib import Path
from provenance import runtime_files, source_identity, compiled_identity
from numeric import eq_response, tone_transfer, compressor_reference, crossover_response, drive_periodic_reference

from oracles import (VERSION, compressor_gain_db, fixture, flatten, read_wav,
                     residual, rms, sha256, write_float_wav)

ROOT = Path(__file__).resolve().parents[1]
SESSION_SCHEMA = 2  # current session schema; 1 is migrated on load
GATES = json.loads((ROOT / "evals/gates.json").read_text())


def write_json(path, value):
    Path(path).write_text(json.dumps(value, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def git_commit():
    proc = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True)
    return proc.stdout.strip() if proc.returncode == 0 else None


def git_dirty():
    proc = subprocess.run(["git", "-C", str(ROOT), "status", "--porcelain"], capture_output=True, text=True)
    return bool(proc.stdout.strip()) if proc.returncode == 0 else None


def close(actual, expected, tolerance, label):
    if not math.isfinite(actual) or abs(actual - expected) > tolerance:
        raise AssertionError(f"{label}: {actual!r}, expected {expected!r} +/- {tolerance}")


class Runner:
    def __init__(self, args):
        self.args = args
        self.out = Path(args.output).resolve()
        self.out.mkdir(parents=True, exist_ok=True)
        self.run_id = "run-" + uuid.uuid4().hex
        self.commit = git_commit()
        self.results = []
        self.cli = str(Path(args.cli).resolve()) if args.cli else None
        self.initial_source = source_identity(ROOT)
        self.initial_dirty = git_dirty()
        self.runtime = runtime_files(ROOT, self.cli)
        self.compiled = compiled_identity(self.cli)
        self.command_index = 0
        self.active_folder = self.out

    def command(self, *args, reject=False):
        if not self.cli or not Path(self.cli).is_file():
            raise FileNotFoundError("native --cli executable is required")
        argv = [self.cli, *map(str, args)]
        self.command_index += 1
        record_path = self.active_folder / f"command-{self.command_index:04d}.json"
        try:
            proc = subprocess.run(argv, capture_output=True, text=True, timeout=30)
        except subprocess.TimeoutExpired as exc:
            write_json(record_path, {"argv": argv, "status": "timed_out", "stdout": str(exc.stdout or ""), "stderr": str(exc.stderr or "")})
            raise
        write_json(record_path, {"argv": argv, "returncode": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr})
        if reject:
            if proc.returncode == 0:
                raise AssertionError("invalid input was accepted")
            try:
                error = json.loads(proc.stderr or proc.stdout)
            except (ValueError, TypeError) as exc:
                raise AssertionError("rejection did not return structured JSON") from exc
            if not isinstance(error, dict) or not error.get("error"):
                raise AssertionError("rejection lacked an error field")
            return {"rejected": True}
        if proc.returncode:
            raise AssertionError(f"CLI exited {proc.returncode}: {proc.stderr[:1000]}")
        return json.loads(proc.stdout)

    def case(self, case_id, families, requirements, fn=None, reason=None):
        folder = self.out / case_id
        folder.mkdir(exist_ok=True)
        self.active_folder = folder
        result = {"schema_version": 1, "run_id": self.run_id, "case_id": case_id,
                  "suite": self.args.suite, "families": families, "requirement_ids": requirements,
                  "commit_sha": self.commit, "oracle_version": VERSION,
                  "status": "blocked", "measurements": {}, "reason": reason,
                  "fixture_sha256": None, "artifact_sha256": None, "evidence_paths": []}
        if fn:
            try:
                result["measurements"] = fn(folder)
                result["status"], result["reason"] = "pass", None
            except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
                result["reason"] = str(exc)
            except Exception as exc:
                result["status"], result["reason"] = "fail", f"{type(exc).__name__}: {exc}"
                write_json(folder / "failure.json", {"exception_type":type(exc).__name__, "message":str(exc), "traceback":traceback.format_exc()})
        artifacts = sorted(p for p in folder.rglob("*") if p.is_file() and p.name != "result.json")
        result["evidence_paths"] = [{"path": str(p.relative_to(self.out)), "sha256": sha256(p)} for p in artifacts]
        source = folder / "input.wav"
        output = folder / "output.wav"
        if not source.exists():
            source = next(iter(sorted(folder.glob("*-input.wav"))), source)
        if not output.exists():
            output = next((p for p in sorted(folder.glob("*.wav")) if p != source and not p.name.endswith("-input.wav")), output)
        result["fixture_sha256"] = sha256(source) if source.exists() else None
        result["artifact_sha256"] = sha256(output) if output.exists() else None
        result["fixture_path"] = str(source.relative_to(self.out)) if source.exists() else None
        result["artifact_path"] = str(output.relative_to(self.out)) if output.exists() else None
        write_json(folder / "result.json", result)
        self.results.append(result)

    def render(self, folder, samples, parameters=None, block=257, output="output.wav", rate=48000):
        source = folder / ("input.wav" if output == "output.wav" else Path(output).stem + "-input.wav")
        write_float_wav(source, samples, rate)
        session = folder / "session.json"
        write_json(session, {"schema_version": SESSION_SCHEMA, "parameters": parameters or {}})
        target = folder / output
        manifest = self.command("render", "--source", source, "--out", target,
                                "--session", session, "--block-size", block, "--overwrite")
        write_json(folder / (target.stem + "-manifest.json"), manifest)
        if manifest.get("source_sha256") != sha256(source) or manifest.get("artifact_sha256") != sha256(target):
            raise AssertionError("render provenance hashes do not match actual files")
        return read_wav(target)[1]

    def identity(self, folder, kind):
        original = fixture(kind)
        actual = self.render(folder, original)
        expected = read_wav(folder / "input.wav")[1]
        if len(actual) != len(expected) or len(actual[0]) != len(expected[0]):
            raise AssertionError("identity changed channels or frames")
        metrics = residual(flatten(actual), flatten(expected))
        close(metrics["max_abs"], 0, GATES["identity_max_abs"], "identity max absolute error")
        close(metrics["rms"], 0, GATES["identity_residual_rms"], "identity null RMS (-100 dBFS)")
        return metrics

    def block(self, folder):
        samples = fixture("multitone", frames=16001)
        params = {"compressor": True, "equalizer": True, "drive": True}
        reference = self.render(folder, samples, params, block=1, output="reference.wav")
        metrics = {}
        for block in (31, 128, 257, 1024):
            actual = self.render(folder, samples, params, block=block, output=f"block-{block}.wav")
            metrics[str(block)] = residual(flatten(reference), flatten(actual))
            close(metrics[str(block)]["max_abs"], 0, GATES["block_max_abs"], "block invariance")
        return metrics

    def deterministic(self, folder):
        samples = fixture("noise")
        self.render(folder, samples, output="output.wav")
        self.render(folder, samples, output="repeat.wav")
        if sha256(folder / "output.wav") != sha256(folder / "repeat.wav"):
            raise AssertionError("reset render is not byte deterministic")
        return {"byte_identical": True}

    def gain(self, folder):
        samples = fixture("multitone")
        actual = self.render(folder, samples, {"inputDb": -6, "outputDb": 3})
        original = read_wav(folder / "input.wav")[1]
        expected = [x * 10 ** (-3 / 20) for x in flatten(original)]
        metrics = residual(flatten(actual), expected)
        close(metrics["max_abs"], 0, 1e-6, "dB gain")
        return metrics

    def compressor(self, folder):
        # DC isolates static amplitude response after 2.5 s settling. No timing claim.
        # Uses the fastest valid timing (7.5/25 ms); the static curve does not depend on it.
        metrics = {}
        for level in (-30, -18, -6):
            amplitude = 10 ** (level / 20)
            samples = [[amplitude] * 144000]
            actual = self.render(folder, samples, {"compressor": True, "thresholdDb": -18,
                                 "ratio": 4, "kneeDb": 0, "attackMs": 7.5, "releaseMs": 25},
                                 output=f"level{level}.wav")
            source_level = rms(read_wav(folder / f"level{level}-input.wav")[1][0][-24000:])
            measured = 20 * math.log10(rms(actual[0][-24000:]) / source_level)
            expected = compressor_gain_db(20 * math.log10(source_level), -18, 4)
            close(measured, expected, .25, "compressor steady curve dB")
            metrics[str(level)] = {"measured_gain_db": measured, "expected_gain_db": expected}
        return metrics

    def eq(self, folder):
        metrics = {}
        for rate in (44100, 48000, 96000):
            for bin_index in (3, 17, 93, 557, 1100):
                count = 4096
                frequency = bin_index * rate / count
                warmup = rate // 2
                samples = [[.1 * math.sin(2*math.pi*frequency*n/rate) for n in range(warmup+count)]]
                params = {"equalizer": True, "lowDb": 6, "midDb": -9, "highDb": 3,
                          "midHz": 1300, "midQ": 1.3}
                target = f"eq-{rate}-{bin_index}.wav"
                actual = self.render(folder, samples, params, output=target, rate=rate)
                source = read_wav(folder / (Path(target).stem + "-input.wav"))[1]
                measured = tone_transfer(source[0][-count:], actual[0][-count:], frequency, rate)
                expected = eq_response(frequency, rate, 6, -9, 3, 1300, 1.3)
                error_db = 20*math.log10(abs(measured / expected))
                close(error_db, 0, GATES["eq_db"], "independent EQ transfer dB")
                close(abs(measured - expected), 0, GATES["eq_complex_relative"]*abs(expected), "complex EQ transfer")
                metrics[f"{rate}/{bin_index}"] = {"frequency_hz": frequency, "error_db": error_db,
                    "complex_abs_error": abs(measured-expected), "phase_error_radians": __import__("cmath").phase(measured/expected)}
        write_json(folder / "metrics.json", metrics)
        return metrics

    TIMING_CASES = [(str(rate), rate, 10, 150) for rate in (44100, 48000, 96000)]
    TIMING_CASES += [("default-48000", 48000, 18, 160), ("fastest-48000", 48000, 7.5, 25),
                     ("slow-8000", 8000, 100, 2000)]
    TIMING_TONES_HZ = (100, 1000)

    def compressor_declared_timing(self, folder):
        # Black-box oracle on tone bursts: a sine stepping 0.02 -> 0.5 -> 0.02
        # amplitude must move its gain envelope 63.2% of the way between the
        # two independent static-curve gains (at the sine's RMS level) within
        # the declared attackMs/releaseMs. The gain envelope is output/input
        # per sample (the compressor applies one linked gain); samples within
        # 1e-3 of a zero crossing are skipped. No product recurrence or
        # coefficients are used. Elapsed time counts samples after the first
        # sample at the new amplitude.
        metrics, failures = {}, []
        threshold, ratio, knee, low_amplitude, high_amplitude = -18, 4, 6, .02, .5
        for name, rate, attack_ms, release_ms in self.TIMING_CASES:
            for tone in self.TIMING_TONES_HZ:
                settle = rate // 2
                high = max(settle, math.ceil(8 * attack_ms * rate / 1000))
                low = max(settle, math.ceil(8 * release_ms * rate / 1000))
                amplitude = [low_amplitude] * settle + [high_amplitude] * high + [low_amplitude] * low
                samples = [[a * math.sin(2 * math.pi * tone * n / rate) for n, a in enumerate(amplitude)]]
                params = {"compressor": True, "thresholdDb": threshold, "ratio": ratio, "kneeDb": knee,
                          "attackMs": attack_ms, "releaseMs": release_ms}
                if rate == 8000:
                    params["toneHz"] = 3200
                target = f"declared-{name}-{tone}hz.wav"
                actual = self.render(folder, samples, params, output=target, rate=rate)
                source = read_wav(folder / (Path(target).stem + "-input.wav"))[1][0]
                if len(actual) != 1 or len(actual[0]) != len(source):
                    raise AssertionError("compressor timing render changed sample count or channels")
                gain = [20 * math.log10(y / x) if abs(x) > 1e-3 else None for y, x in zip(actual[0], source)]
                static = {level: compressor_gain_db(20 * math.log10(a / math.sqrt(2)), threshold, ratio, knee)
                          for level, a in (("low", low_amplitude), ("high", high_amplitude))}
                transitions = {}
                for transition, start, end, before, after, declared_ms in (
                        ("attack", settle, settle + high, "low", "high", attack_ms),
                        ("release", settle + high, len(source), "high", "low", release_ms)):
                    g0, g1 = static[before], static[after]
                    target_gain = g0 + (g1 - g0) * (1 - math.exp(-1))
                    direction = 1 if g1 > g0 else -1
                    measured = next(i for i, v in enumerate(gain[start:end])
                                    if v is not None and direction * (v - target_gain) >= 0)
                    declared = declared_ms * rate / 1000
                    allowed = max(GATES["compressor_timing_samples"], GATES["compressor_timing_relative"] * declared)
                    settled_error = next(v for v in reversed(gain[start:end]) if v is not None) - g1
                    transitions[transition] = {
                        "declared_ms": declared_ms, "declared_samples": declared, "measured_samples": measured,
                        "measured_ms": measured * 1000 / rate, "error_samples": measured - declared,
                        "allowed_samples": allowed, "start_gain_db": g0, "settled_gain_db": g1,
                        "target_gain_db": target_gain, "plateau_end_error_db": settled_error,
                        "input_interval": [start, end], "pass": abs(measured - declared) <= allowed
                                                                and abs(settled_error) <= GATES["compressor_db"]}
                    if not transitions[transition]["pass"]:
                        failures.append(f"{name}/{tone} Hz/{transition}: crossed at {measured * 1000 / rate:.3f} ms, "
                                        f"declared {declared_ms} ms +/- {allowed * 1000 / rate:.3f} ms, "
                                        f"plateau end {settled_error:+.4f} dB from static curve")
                metrics[f"{name}-{tone}hz"] = {"sample_rate_hz": rate, "tone_hz": tone, "parameters": params,
                                               "frames": len(source), "transitions": transitions}
        write_json(folder / "metrics.json", metrics)
        if failures:
            raise AssertionError("compressor timing differs from declared settings: " + "; ".join(failures))
        return metrics

    @staticmethod
    def thd_n_percent(samples, frequency, rate):
        # Least-squares fit of DC plus the known fundamental; the residual is
        # distortion plus noise. Standard library only.
        basis = [(math.sin(2 * math.pi * frequency * n / rate), math.cos(2 * math.pi * frequency * n / rate), 1.)
                 for n in range(len(samples))]
        normal = [[math.fsum(b[i] * b[j] for b in basis) for j in range(3)] for i in range(3)]
        right = [math.fsum(b[i] * y for b, y in zip(basis, samples)) for i in range(3)]
        for column in range(3):
            for row in range(3):
                if row != column:
                    factor = normal[row][column] / normal[column][column]
                    normal[row] = [a - factor * b for a, b in zip(normal[row], normal[column])]
                    right[row] -= factor * right[column]
        coefficients = [right[i] / normal[i][i] for i in range(3)]
        residual = [y - math.fsum(c * v for c, v in zip(coefficients, b)) for b, y in zip(basis, samples)]
        fundamental_rms = math.hypot(coefficients[0], coefficients[1]) / math.sqrt(2)
        return 100 * rms(residual) / fundamental_rms, fundamental_rms

    def compressor_distortion(self, folder):
        # THD+N guard on a steady 0.5-amplitude sine (threshold -18, ratio 4,
        # knee 6), measured over the last second of 2.5 s at 48 kHz. Baselines
        # are this measurement on the 5e139a3 build (10 ms RMS detector;
        # defaults 10/150 ms, fastest 0.1/10 ms). Each role may rise at most
        # compressor_thd_max_increase_db above its baseline.
        baseline = GATES["compressor_thd_baseline_percent"]
        limit_db = GATES["compressor_thd_max_increase_db"]
        rate, amplitude = 48000, .5
        roles = {"default": {}, "fastest": {"attackMs": 7.5, "releaseMs": 25}}
        metrics, failures = {}, []
        for role, timing in roles.items():
            for frequency in (82, 100, 1000):
                samples = [[amplitude * math.sin(2 * math.pi * frequency * n / rate) for n in range(int(2.5 * rate))]]
                params = {"compressor": True, "thresholdDb": -18, "ratio": 4, "kneeDb": 6, **timing}
                actual = self.render(folder, samples, params, output=f"thd-{role}-{frequency}hz.wav", rate=rate)
                thd, fundamental = self.thd_n_percent(actual[0][int(1.5 * rate):], frequency, rate)
                reference = baseline[role][str(frequency)]
                change = 20 * math.log10(thd / reference)
                metrics[f"{role}-{frequency}hz"] = {
                    "parameters": params, "thd_n_percent": thd, "baseline_percent": reference,
                    "change_db": change, "limit_db": limit_db, "pass": change <= limit_db,
                    "steady_gain_db": 20 * math.log10(fundamental * math.sqrt(2) / amplitude)}
                if change > limit_db:
                    failures.append(f"{role} {frequency} Hz: THD+N {thd:.4f}% vs baseline {reference:.4f}% "
                                    f"({change:+.2f} dB, limit +{limit_db} dB)")
        write_json(folder / "metrics.json", metrics)
        if failures:
            raise AssertionError("compressor distortion increased: " + "; ".join(failures))
        return metrics

    def compressor_agreement(self, folder):
        # Implementation agreement, not a timing oracle: compressor_reference
        # re-implements the declared product recurrence step for step, so this
        # only shows that the native build and the Python model agree.
        metrics = {}
        cases = [(name, rate, attack, release, 10 if rate == 8000 else .5)
                 for name, rate, attack, release in self.TIMING_CASES]
        for name, rate, attack_ms, release_ms, recovery_seconds in cases:
            # Keep the original half-second plateaus. Allow five time
            # constants of recovery for the new 2-second release case.
            width = rate // 2
            release_start = 2 * width
            samples = [[.02]*width + [.5]*width + [.02]*int(recovery_seconds*rate)]
            params = {"compressor":True, "thresholdDb":-18, "ratio":4, "kneeDb":6,
                      "attackMs":attack_ms, "releaseMs":release_ms}
            if rate == 8000:
                params["toneHz"] = 3200
            target = f"timing-{name}.wav"
            actual = self.render(folder, samples, params, output=target, rate=rate)
            source = read_wav(folder / (Path(target).stem + "-input.wav"))[1][0]
            if len(actual) != 1 or len(actual[0]) != len(source):
                raise AssertionError("compressor timing render changed sample count or channels")
            expected = compressor_reference(source, rate, attack_ms=attack_ms, release_ms=release_ms)
            errors = [abs(20*math.log10(y/e)) for y,e in zip(actual[0], expected)]
            worst_sample = max(range(len(errors)), key=errors.__getitem__)
            close(errors[worst_sample],0,GATES["compressor_db"],"compressor time-domain dB curve")
            transitions = {}
            for transition, start, end in (("attack", width, release_start),
                                           ("release", release_start, len(source))):
                gain = [20*math.log10(y/x) for y,x in zip(actual[0][start:end],source[start:end])]
                oracle = [20*math.log10(y/x) for y,x in zip(expected[start:end],source[start:end])]
                target_gain = oracle[0] + (oracle[-1]-oracle[0])*(1-math.exp(-1))
                direction = 1 if oracle[-1]>oracle[0] else -1
                measured_cross = next(i for i,v in enumerate(gain) if direction*(v-target_gain)>=0)
                expected_cross = next(i for i,v in enumerate(oracle) if direction*(v-target_gain)>=0)
                allowed = max(GATES["compressor_timing_samples"], GATES["compressor_timing_relative"] * expected_cross)
                close(measured_cross, expected_cross, allowed, "compressor timing samples")
                transitions[transition] = {"measured_samples": measured_cross, "reference_samples": expected_cross,
                                           "error_samples": measured_cross - expected_cross, "allowed_samples": allowed,
                                           "target_gain_db": target_gain, "input_interval": [start, end]}
            metrics[name] = {"sample_rate_hz": rate, "parameters": params, "frames": len(source),
                             "max_curve_error_db": errors[worst_sample], "max_curve_error_sample": worst_sample,
                             "transitions": transitions}
        write_json(folder / "metrics.json", metrics)
        return metrics

    def channels_and_domain(self, folder):
        metrics = {}
        for rate in (8000,44100,48000,96000,192000):
            # All declared finite ingress amplitudes clamp at +/-16 independently by channel.
            samples = [[0.,.125,-.5,1.,-1.,16.,-16.,100.,-100.], [1.,0.,0.,0.,0.,0.,0.,0.,0.]]
            params = {"toneHz":min(5000,.4*rate)}
            actual = self.render(folder,samples,params,rate=rate,output=f"domain-{rate}.wav",block=1)
            expected = [[max(-16.,min(16.,x)) for x in c] for c in samples]
            errors = residual(flatten(actual),flatten(expected))
            close(errors["max_abs"],0,GATES["identity_max_abs"],"channel domain/clamp")
            metrics[str(rate)] = errors
        return metrics

    def crossover(self, folder):
        metrics = {}
        for rate in (44100,48000,96000):
            for bin_index in (3,17,93,557,1100):
                count, warmup = 4096, rate//2
                frequency = bin_index*rate/count
                samples = [[.1*math.sin(2*math.pi*frequency*n/rate) for n in range(warmup+count)]]
                actual = self.render(folder,samples,{"compressor":True,"multiband":True,"ratio":1},rate=rate,output=f"xover-{rate}-{bin_index}.wav")
                source = read_wav(folder / f"xover-{rate}-{bin_index}-input.wav")[1]
                measured = tone_transfer(source[0][-count:],actual[0][-count:],frequency,rate)
                expected = crossover_response(frequency,rate)
                close(20*math.log10(abs(measured)),0,GATES["crossover_db"],"crossover magnitude")
                close(abs(measured-expected),0,GATES["crossover_complex_absolute"],"crossover complex phase reference")
                metrics[f"{rate}/{bin_index}"] = {"magnitude_db":20*math.log10(abs(measured)),"complex_error":abs(measured-expected),
                    "phase_radians":__import__("cmath").phase(measured),"raw_identity_complex_error":abs(measured-1)}
        write_json(folder/"metrics.json",metrics)
        return metrics

    def alias(self, folder):
        metrics, failures = {}, []
        count = 8192
        for rate in (44100,48000,96000):
            for bin_index in (683,1093,1531):
                frequency = bin_index*rate/count
                warmup = count*3
                samples = [[.5*math.sin(2*math.pi*frequency*n/rate) for n in range(warmup+count+64)]]
                ref2048, harmonics = drive_periodic_reference(frequency,rate,count,factor=2048)
                ref4096, _ = drive_periodic_reference(frequency,rate,count,factor=4096)
                convergence = residual(ref2048,ref4096)["rms"]
                close(convergence,0,GATES["alias_reference_convergence_rms"],"high-rate reference convergence")
                errors = {}
                for factor in (1,2,4):
                    target = f"alias-{rate}-{bin_index}-{factor}.wav"
                    actual = self.render(folder,samples,{"drive":True,"driveDb":30,"toneHz":5000,"oversampling":factor},rate=rate,output=target)
                    manifest = json.loads((folder/(Path(target).stem+"-manifest.json")).read_text())
                    delay = manifest["latency_samples"]
                    expected_delay = 0 if factor==1 else 32
                    close(delay,expected_delay,0,"declared oversampling pure delay")
                    aligned = actual[0][warmup+delay:warmup+delay+count]
                    # Fit one complex gain/delay using only the fundamental; this does
                    # not erase higher-harmonic errors or count intentional harmonics as aliases.
                    ratio = tone_transfer(ref4096,aligned,frequency,rate)
                    phase = __import__("cmath").phase(ratio)
                    # Pure-delay fitting is evaluated at each intended harmonic.
                    calibrated, _ = drive_periodic_reference(frequency,rate,count,factor=4096,phase_offset=phase)
                    calibrated = [x*abs(ratio) for x in calibrated]
                    # Root-mean-square waveform error includes finite resampler/tone
                    # discrepancies. No subtraction of measured distortion is allowed.
                    errors[str(factor)] = {"rms_error":residual(aligned,calibrated)["rms"],
                        "fundamental_gain":abs(ratio),"fundamental_phase_radians":phase,"latency_samples":delay}
                improvement = 20*math.log10(errors["1"]["rms_error"]/errors["4"]["rms_error"])
                metrics[f"{rate}/{bin_index}"] = {"sample_rate_hz":rate,"frequency_hz":frequency,"reference_convergence_rms":convergence,
                    "intended_harmonics":harmonics,"modes":errors,"improvement_db":improvement}
                if improvement < GATES["alias_improvement_db"]:
                    failures.append({"frequency_hz":frequency,"improvement_db":improvement})
        write_json(folder/"metrics.json",metrics)
        write_json(folder/"failures.json",failures)
        if failures:
            raise AssertionError(f"frozen alias improvement gate failed: {failures}")
        return metrics

    def inspect(self, folder, frames=8192):
        samples = fixture("noise", frames=frames)
        write_float_wav(folder / "input.wav", samples)
        reference = flatten(read_wav(folder / "input.wav")[1])
        info = self.command("inspect", "--source", folder / "input.wav")
        write_json(folder / "inspect.json", info)
        if (info["frames"], info["channels"], info["sample_rate_hz"]) != (frames, 2, 48000):
            raise AssertionError("decode dimensions mismatch")
        close(20 * math.log10(info["rms"] / rms(reference)), 0, .1, "RMS meter dB")
        close(20 * math.log10(info["peak"] / max(map(abs, reference))), 0, .1, "peak meter dB")
        return info

    def meter_accuracy(self, folder):
        # Exercise partial final inspect reads and unequal stereo energy.
        # The selection fixture has louder samples just outside both ends.
        floor = 10 ** (-79.99 / 20)
        rows = []

        def record(case, field, actual, expected, rate, channels, start, end):
            if not math.isfinite(expected) or expected <= 10 ** (-80 / 20):
                raise AssertionError(f"{case}/{field}: fixture must be above -80 dBFS")
            if not math.isfinite(actual) or actual <= 0:
                raise AssertionError(f"{case}/{field}: invalid meter value {actual!r}")
            error = 20 * math.log10(actual / expected)
            rows.append({"case": case, "field": field, "sample_rate_hz": rate, "channels": channels,
                         "interval": [start, end], "reference_dbfs": 20 * math.log10(expected),
                         "actual": actual, "reference": expected, "error_db": error})

        for name, rate, samples in (
            ("mono-floor", 8000, [[floor, -floor] * 512 + [floor]]),
            ("stereo-asymmetric", 192000, [[.75, -.125] * 1025 + [-.875],
                                           [.0625, 0.] * 1025 + [.25]]),
        ):
            path = folder / f"{name}-input.wav"
            write_float_wav(path, samples, rate)
            decoded = flatten(read_wav(path)[1])
            frames, channels = len(samples[0]), len(samples)
            info = self.command("inspect", "--source", path)
            if (info["frames"], info["channels"], info["sample_rate_hz"]) != (frames, channels, rate):
                raise AssertionError("meter fixture decode dimensions mismatch")
            record(name, "rms", info["rms"], rms(decoded), rate, channels, 0, frames)
            record(name, "peak", info["peak"], max(map(abs, decoded)), rate, channels, 0, frames)

        start, end, delay, rate = 1019, 2052, 32, 48000
        dry = [[.25] * 2060, [-.5] * 2060]
        wet = [[.625] * (2060 + delay), [-.75] * (2060 + delay)]
        dry[0][start:end] = [-1.38 * floor] * (end - start)
        dry[1][start:end] = [.34 * floor] * (end - start)
        wet[0][start + delay:end + delay] = [.21 * floor] * (end - start)
        wet[1][start + delay:end + delay] = [-1.42 * floor] * (end - start)
        dry_path, wet_path = folder / "selected-dry-input.wav", folder / "selected-wet-input.wav"
        write_float_wav(dry_path, dry, rate)
        write_float_wav(wet_path, wet, rate)
        result = self.command("compare", "--dry", dry_path, "--wet", wet_path,
                              "--start", start, "--end", end, "--latency-samples", delay)
        if not result["valid"] or result["gain"] != 1:
            raise AssertionError("selected raw meter fixture was rejected or gained")
        dry_values = flatten([c[start:end] for c in read_wav(dry_path)[1]])
        wet_values = flatten([c[start + delay:end + delay] for c in read_wav(wet_path)[1]])
        record("selected-dry", "rms", result["dryRms"], rms(dry_values), rate, 2, start, end)
        record("selected-wet", "rms", result["wetRms"], rms(wet_values), rate, 2, start + delay, end + delay)
        record("selected-wet", "peak", result["peak"], max(map(abs, wet_values)), rate, 2, start + delay, end + delay)

        write_json(folder / "metrics.json", rows)
        for row in rows:
            close(row["error_db"], 0, .1, f'{row["case"]}/{row["field"]} dB')
        return {"readings": rows}

    def compare(self, folder, silence=False):
        dry = fixture("silence" if silence else "noise")
        wet = [[v * .5 for v in channel] for channel in dry]
        write_float_wav(folder / "input.wav", dry)
        write_float_wav(folder / "wet.wav", wet)
        result = self.command("compare", "--dry", folder / "input.wav", "--wet", folder / "wet.wav",
                              "--start", 100, "--end", 7000, "--match")
        write_json(folder / "comparison.json", result)
        if silence:
            if result["valid"]:
                raise AssertionError("silence must not claim a valid RMS match")
        else:
            if not result["valid"] or result["gainCapped"]:
                raise AssertionError("valid uncapped fixture did not match")
            selected = [v for frame in zip(*read_wav(folder / "input.wav")[1]) for v in frame]
            close(result["dryRms"], rms(selected[200:14000]), 1e-7, "selected region RMS")
            close(20 * math.log10(result["gain"] / 2), 0, .25, "match gain dB")
            close(result["residualRms"], 0, 1e-5, "matched residual")
        return result

    def delay_alignment(self, folder):
        samples = fixture("noise",frames=8192)
        write_float_wav(folder/"input.wav",samples)
        metrics = {}
        for delay in (0,1,32):
            wet = [[0.]*delay + channel[:-delay] if delay else list(channel) for channel in samples]
            path = folder/f"wet-{delay}.wav"
            write_float_wav(path,wet)
            result = self.command("compare","--dry",folder/"input.wav","--wet",path,"--start",100,"--end",8000,"--latency-samples",delay)
            write_json(folder/f"aligned-{delay}.json",result)
            if not result["valid"]:
                raise AssertionError("eligible declared-delay comparison rejected")
            close(result["residualRms"], 0, 0, "declared-delay exact null")
            if delay:
                wrong = self.command("compare","--dry",folder/"input.wav","--wet",path,"--start",100,"--end",8000,"--latency-samples",delay-1)
                if not wrong["valid"] or not math.isfinite(wrong["residualRms"]) or wrong["residualRms"] < .01:
                    raise AssertionError("one-sample misalignment was hidden")
                write_json(folder / f"wrong-delay-{delay}.json", wrong)
            metrics[str(delay)] = result
        return metrics

    def malformed(self, folder, kind):
        target = folder / "input.wav"
        if kind == "truncated":
            write_float_wav(target, fixture("noise"))
            target.write_bytes(target.read_bytes()[:-11])
        elif kind == "huge":
            target.write_bytes(b"RIFF\xff\xff\xff\xffWAVEdata\xff\xff\xff\xff")
        elif kind == "nonfinite":
            write_float_wav(target, [[float("nan"), float("inf")]])
        else:
            target.write_bytes(b"not a wave file")
        return self.command("inspect", "--source", target, reject=True)

    def bad_session(self, folder, session):
        write_float_wav(folder / "input.wav", fixture("impulse"))
        write_json(folder / "invalid-session.json", session)
        return self.command("render", "--source", folder / "input.wav", "--out", folder / "output.wav",
                            "--session", folder / "invalid-session.json", reject=True)

    def parameter_boundaries(self, folder):
        # Frozen scalar limits from the public contract; do not derive expected
        # acceptance by asking the implementation's validator.
        limits = {"inputDb":(-24,24),"thresholdDb":(-60,0),"ratio":(1,20),"attackMs":(7.5,100),
                  "releaseMs":(25,2000),"kneeDb":(0,24),"makeupDb":(-24,24),"lowDb":(-18,18),
                  "midDb":(-18,18),"highDb":(-18,18),"midHz":(20,20000),"midQ":(.2,10),
                  "driveDb":(0,36),"toneHz":(20,20000),"outputDb":(-24,24)}
        write_float_wav(folder/"input.wav",fixture("impulse",frames=33))
        metrics = {}
        for key,(lo,hi) in limits.items():
            for label,value,reject in (("minimum",lo,False),("maximum",hi,False),("below",lo-1,True),("above",hi+1,True),("coercion",str(lo),True)):
                session = folder/f"{key}-{label}.json"
                write_json(session,{"schema_version":SESSION_SCHEMA,"parameters":{key:value}})
                result = self.command("render","--source",folder/"input.wav","--out",folder/f"{key}-{label}.wav","--session",session,"--overwrite",reject=reject)
                metrics[f"{key}/{label}"] = {"rejected":bool(result.get("rejected",False))}
        return metrics

    def legacy_session_migration(self, folder):
        # Schema-1 sessions predate overall-response attack/release. Loading
        # one raises finite attackMs < 7.5 / releaseMs < 25 to the minimum,
        # reports it on stderr and keeps everything else. Schema-2 (current)
        # files stay strict, and malformed values are rejected either way.
        write_float_wav(folder / "input.wav", fixture("noise", frames=4800))
        base = {"compressor": True, "thresholdDb": -30, "ratio": 4}

        def render(name, version, timing):
            session = folder / f"{name}.json"
            write_json(session, {"schema_version": version, "parameters": {**base, **timing}})
            self.command("render", "--source", folder / "input.wav", "--out", folder / f"{name}.wav",
                         "--session", session, "--overwrite")
            stderr = json.loads((self.active_folder / f"command-{self.command_index:04d}.json").read_text())["stderr"]
            return read_wav(folder / f"{name}.wav")[1], stderr.strip()

        legacy, notice = render("legacy-fast", 1, {"attackMs": .1, "releaseMs": 10})
        clamped, current_notice = render("current-minimum", SESSION_SCHEMA, {"attackMs": 7.5, "releaseMs": 25})
        if legacy != clamped:
            raise AssertionError("schema-1 0.1/10 ms did not render like 7.5/25 ms")
        expected = ["attackMs 0.1 ms was raised to 7.5 ms", "releaseMs 10 ms was raised to 25 ms"]
        if not notice or any(text not in json.loads(notice)["notice"] for text in expected) or current_notice:
            raise AssertionError(f"migration notice missing or wrong: {notice!r} / {current_notice!r}")
        kept, kept_notice = render("legacy-in-range", 1, {"attackMs": 10, "releaseMs": 150})
        same, _ = render("current-in-range", SESSION_SCHEMA, {"attackMs": 10, "releaseMs": 150})
        if kept != same or kept_notice:
            raise AssertionError("in-range schema-1 timing changed or produced a clamp notice")
        rejected = {}
        for name, text in (("current-below-minimum", {"schema_version": SESSION_SCHEMA, "parameters": {"attackMs": .1}}),
                           ("legacy-string", {"schema_version": 1, "parameters": {"attackMs": "0.1"}}),
                           ("legacy-null", {"schema_version": 1, "parameters": {"releaseMs": None}}),
                           ("legacy-array", {"schema_version": 1, "parameters": {"attackMs": [0.1]}}),
                           ("legacy-nan", '{"schema_version":1,"parameters":{"attackMs":NaN}}'),
                           ("legacy-infinite", '{"schema_version":1,"parameters":{"releaseMs":1e999}}'),
                           ("legacy-above-maximum", {"schema_version": 1, "parameters": {"attackMs": 101}}),
                           ("unknown-version", {"schema_version": 3, "parameters": {}})):
            session = folder / f"{name}.json"
            if isinstance(text, str):
                session.write_text(text, encoding="utf-8")
            else:
                write_json(session, text)
            rejected[name] = self.command("render", "--source", folder / "input.wav", "--out", folder / f"{name}.wav",
                                          "--session", session, "--overwrite", reject=True)["rejected"]
        return {"legacy_notice": json.loads(notice)["notice"], "rejected": rejected}

    def no_clobber(self, folder, sidecar=False):
        write_float_wav(folder / "input.wav", fixture("impulse"))
        output = folder / "output.wav"
        protected = folder / "output.wav.json" if sidecar else output
        protected.write_bytes(b"existing asset must remain unchanged")
        before = sha256(protected)
        result = self.command("render", "--source", folder / "input.wav", "--out", output, reject=True)
        if sha256(protected) != before or (sidecar and output.exists()):
            raise AssertionError("render overwrote an asset or published audio after sidecar conflict")
        return result

    def mutation(self, folder):
        original = flatten(fixture("noise", frames=512))
        mutations = {"gain_factor": [x * 1.01 for x in original],
                     "one_sample_delay": [0] + original[:-1],
                     "channel_swap": [x for pair in zip(original[1::2], original[::2]) for x in pair]}
        detection = {name: residual(original, altered)["max_abs"] > 1e-6 for name, altered in mutations.items()}
        wrong_rms = math.sqrt(math.fsum(x * x for x in original))
        detection["rms_normalization"] = abs(20 * math.log10(wrong_rms / rms(original))) > .1
        if not all(detection.values()):
            raise AssertionError("critical numerical mutation survived")
        write_json(folder / "mutations.json", detection)
        return detection

    def execute(self):
        suite = self.args.suite
        if suite == "contracts":
            self.case("IO-DECODE-001", ["IO-DECODE", "ANA-METER"], ["TS-001", "TS-008"], self.inspect)
            self.case("IO-DECODE-ONE-FRAME", ["IO-DECODE", "ANA-METER"], ["TS-001", "TS-008"], lambda f: self.inspect(f, 1))
            self.case("IO-METER-ACCURACY-001", ["ANA-METER"], ["TS-008"], self.meter_accuracy)
            for kind in ("corrupt", "truncated", "huge", "nonfinite"):
                self.case("IO-MALFORMED-" + kind, ["IO-MALFORMED"], ["TS-001"], lambda f, k=kind: self.malformed(f, k))
            for name, data in (("version", {"schema_version": 99, "parameters": {}}),
                               ("unknown", {"schema_version": 1, "parameters": {"unknown": 1}}),
                               ("ratio", {"schema_version": 1, "parameters": {"ratio": 0}})):
                self.case("STATE-REJECT-" + name, ["STATE-VALIDATION"], ["TS-011"], lambda f, d=data: self.bad_session(f, d))
            self.case("STATE-PARAMETER-BOUNDARIES", ["STATE-VALIDATION"], ["TS-011"], self.parameter_boundaries)
            self.case("STATE-MIGRATE-LEGACY-TIMING", ["STATE-VALIDATION"], ["TS-011"], self.legacy_session_migration)
        elif suite == "dsp":
            for kind in ("silence", "impulse", "noise", "multitone"):
                self.case("CMP-UNITY-" + kind, ["CMP-UNITY", "EXPORT-ROUNDTRIP"], ["TS-007", "TS-013"], lambda f, k=kind: self.identity(f, k))
            self.case("DSP-BLOCK-001", ["DSP-BLOCK"], ["TS-004"], self.block)
            self.case("DSP-GAIN-001", ["CMP-GAIN"], ["TS-007"], self.gain)
            self.case("DSP-COMP-STATIC-001", ["DSP-COMP"], ["TS-004"], self.compressor)
            self.case("DSP-EQ-TRANSFER-001", ["DSP-EQ"], ["TS-004"], self.eq)
            self.case("DSP-COMP-TIMING-001", ["DSP-COMP"], ["TS-004"], self.compressor_declared_timing)
            self.case("DSP-COMP-AGREEMENT-001", ["DSP-COMP"], ["TS-004"], self.compressor_agreement)
            self.case("DSP-COMP-THD-001", ["DSP-COMP"], ["TS-004"], self.compressor_distortion)
            self.case("DSP-DOMAIN-CHANNEL-001", ["CMP-PHASE", "IO-LIMIT"], ["TS-001", "TS-007"], self.channels_and_domain)
            self.case("DSP-XOVER-COMPLEX-001", ["DSP-XOVER"], ["TS-010"], self.crossover)
            self.case("DSP-ALIAS-CONVERGENCE-001", ["DSP-DRIVE", "GRAPH-LATENCY"], ["TS-004", "TS-010"], self.alias)
        elif suite == "integration":
            self.case("RENDER-RESET-001", ["EXPORT-ROUNDTRIP", "EXPORT-PROVENANCE"], ["TS-013"], self.deterministic)
            self.case("CMP-MATCH-001", ["CMP-MATCH", "CMP-GAIN"], ["TS-005", "TS-007"], self.compare)
            self.case("CMP-SILENCE-001", ["CMP-SILENCE"], ["TS-005"], lambda f: self.compare(f, True))
            self.case("CMP-DELAY-DECLARED-001", ["CMP-DELAY", "CMP-PHASE"], ["TS-005", "TS-007"], self.delay_alignment)
            self.case("EVAL-MUTATION-001", ["EVAL-MUTATION"], ["TS-016"], self.mutation)
            self.case("EXPORT-NOCLOBBER-AUDIO", ["EXPORT-NOCLOBBER"], ["TS-013"], self.no_clobber)
            self.case("EXPORT-NOCLOBBER-MANIFEST", ["EXPORT-NOCLOBBER"], ["TS-013"], lambda f: self.no_clobber(f, True))
        elif suite == "ai-replay":
            from ai import replay
            self.case("AI-PROTOCOL-BASELINES", ["AI-CONTRACT"], ["TS-015"], lambda f: replay(f, self.args.split))
            self.case("AI-LIVE-QUALIFICATION-PENDING", ["AI-TASK", "AI-ATTACK", "AI-APPLY"], ["TS-015"],
                      reason="Deterministic protocol fixtures cannot qualify live models, product tool authorization or human preference; approved live runs and final holdout unavailable.")
        else:
            self.case("AI-QUALIFICATION-PENDING", ["AI-CONTRACT", "AI-TASK", "AI-ATTACK", "AI-APPLY"], ["TS-015"],
                      reason="AI implementation, approved corpus, credentials/budget and locked split evidence are unavailable; no mock pass.")
        status = "fail" if any(r["status"] == "fail" for r in self.results) else "blocked" if any(r["status"] == "blocked" for r in self.results) else "pass"
        coverage = json.loads((ROOT / "evals/coverage.json").read_text())["requirements"]
        passed = {f for r in self.results if r["status"] == "pass" for f in r["families"]}
        summary = {"schema_version": 1, "run_id": self.run_id, "suite": suite, "status": status,
                   "split": self.args.split,
                   "commit_sha": self.commit, "working_tree_dirty": git_dirty(),
                   "source_identity_sha256": self.initial_source,
                   "source_unchanged": self.initial_source == source_identity(ROOT),
                   "started_working_tree_dirty": self.initial_dirty,
                   "runtime_files": self.runtime,
                   "compiled_identity": self.compiled,
                   "runtime_unchanged": self.runtime == runtime_files(ROOT, self.cli),
                   "gates_sha256": sha256(ROOT / "evals/gates.json"),
                   "runner_sha256": sha256(__file__), "oracle_sha256": sha256(ROOT / "evals/oracles.py"),
                   "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                   "platform": platform.platform(), "python": sys.version.split()[0],
                   "cli_sha256": sha256(self.cli) if self.cli and Path(self.cli).is_file() else None,
                   "oracle_version": VERSION, "results": self.results,
                   "coverage": {req: {"required_families": fs, "missing_passing_families": sorted(set(fs) - passed)} for req, fs in coverage.items()}}
        write_json(self.out / "run.json", summary)
        print(json.dumps({"run_id": self.run_id, "status": status, "cases": len(self.results), "output": str(self.out)}))
        return {"pass": 0, "fail": 1, "blocked": 2}[status]


def report(runs, out):
    summaries = []
    for path in sorted(Path(runs).rglob("run.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        summaries.append(f"<h2>{html.escape(data['suite'])}: {html.escape(data['status'])}</h2><p>{html.escape(data['run_id'])}</p>" +
                         "<ul>" + "".join(f"<li>{html.escape(c['case_id'])}: {html.escape(c['status'])} {html.escape(c.get('reason') or '')}</li>" for c in data["results"]) + "</ul>")
    if not summaries:
        raise ValueError("no run.json evidence found")
    Path(out).write_text("<!doctype html><meta charset='utf-8'><title>ToneScope evaluation evidence</title><h1>Evaluation evidence</h1>" + "".join(summaries), encoding="utf-8")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs="?", choices=("eval", "report", "release-check"), default="eval")
    parser.add_argument("--suite", choices=("contracts", "dsp", "integration", "ai-replay", "ai-live"))
    parser.add_argument("--output")
    parser.add_argument("--cli")
    parser.add_argument("--split", choices=("development", "validation", "locked-test"), default="development")
    parser.add_argument("--runs")
    parser.add_argument("--out")
    parser.add_argument("--manifest")
    args = parser.parse_args()
    try:
        if args.command == "report":
            return report(args.runs, args.out)
        if args.command == "release-check":
            from release_check import validate_manifest
            errors = validate_manifest(Path(args.manifest))
            print(json.dumps({"schema_version": 1, "status": "fail" if errors else "pass", "errors": errors}, indent=2))
            return 1 if errors else 0
        if not args.suite or not args.output:
            parser.error("eval requires --suite and --output")
        return Runner(args).execute()
    except (ValueError, OSError, TypeError) as exc:
        print(json.dumps({"status": "blocked", "error": str(exc)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
