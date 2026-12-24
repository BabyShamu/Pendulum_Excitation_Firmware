"""Compare disconnected long-duration phase and waveform representations."""
from __future__ import annotations

import argparse
import contextlib
import csv
import ctypes
import hashlib
import json
import math
import os
import tempfile
from pathlib import Path

import evaluate
from run_reference_pipeline import source_inventory


def wave_types(real: type) -> tuple[type[ctypes.Structure], type[ctypes.Structure]]:
    class WaveInput(ctypes.Structure):
        _fields_ = [("re", real * 5), ("im", real * 5),
                    ("amplitude", real), ("phase", real), ("frequency", real),
                    ("elapsed", real), ("gain", real), ("stroke", real), ("ramp_time", real),
                    ("mode", ctypes.c_int), ("valid", ctypes.c_bool),
                    ("coefficients_available", ctypes.c_bool), ("gain_available", ctypes.c_bool)]

    class WaveOutput(ctypes.Structure):
        _fields_ = [("raw", real), ("ramp", real)]
    return WaveInput, WaveOutput


class GovernorState(ctypes.Structure):
    _fields_ = [(name, ctypes.c_double) for name in
                ("position", "velocity", "regularizer", "previous")]


class GovernorInput(ctypes.Structure):
    _fields_ = [(name, ctypes.c_double) for name in
                ("raw", "stroke", "radius", "speed", "acceleration", "tau_a",
                 "tau_r", "sample_time", "ramp_time", "margin")] + [
                    ("mode", ctypes.c_int), ("available", ctypes.c_bool)]


class GovernorOutput(ctypes.Structure):
    _fields_ = [(name, ctypes.c_double) for name in
                ("command", "lambda_", "peak_stroke", "peak_speed", "peak_accel")] + [
                    ("fallback", ctypes.c_bool)]


def configure(lib: ctypes.CDLL, real: type) -> tuple[type[ctypes.Structure], type[ctypes.Structure]]:
    wave_input, wave_output = wave_types(real)
    lib.offline_state_size.restype = ctypes.c_size_t
    lib.offline_reset.argtypes = [ctypes.c_void_p]
    lib.offline_step.argtypes = [ctypes.c_void_p, ctypes.POINTER(evaluate.Input),
                                 ctypes.POINTER(evaluate.Output)]
    lib.fourier_command_evaluate.argtypes = [ctypes.POINTER(wave_input), ctypes.POINTER(wave_output)]
    lib.predictive_governor_init.argtypes = [ctypes.POINTER(GovernorState)]
    lib.predictive_governor_step.argtypes = [ctypes.POINTER(GovernorState),
                                              ctypes.POINTER(GovernorInput),
                                              ctypes.POINTER(GovernorOutput)]
    return wave_input, wave_output


def waveform(lib: ctypes.CDLL, input_type: type[ctypes.Structure],
             output_type: type[ctypes.Structure], source: evaluate.Output,
             phase: float) -> float:
    item = input_type((input_type._fields_[0][1])(*source.real),
                      (input_type._fields_[1][1])(*source.imag),
                      source.amplitude, phase, source.frequency, source.elapsed,
                      source.combined, 7.5, 1, 5, bool(source.valid), True, True)
    out = output_type()
    status = lib.fourier_command_evaluate(ctypes.byref(item), ctypes.byref(out))
    if status not in (0, 3):
        raise RuntimeError(f"Waveform status {status}")
    return float(out.raw)


def governor(lib: ctypes.CDLL, state: GovernorState, raw: float, sample: int) -> float:
    inp = GovernorInput(raw, 7.5, 6.366197723675814, 20, 314.15926535897927,
                        0.02, 0.0001, 0.005, 1, 0.98, 5, True)
    out = GovernorOutput()
    status = lib.predictive_governor_step(ctypes.byref(state), ctypes.byref(inp), ctypes.byref(out))
    if status:
        raise RuntimeError(f"Counterfactual governor status {status} at sample {sample}")
    return out.command


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, default=600)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    if args.seconds <= 0 or args.output_dir.exists():
        raise ValueError("Positive duration and previously unused output directory required")
    before = source_inventory()
    args.output_dir.mkdir()
    csv_path = args.output_dir / "phase_samples.csv"
    fields = ("sample", "time_s", "theta_rad", "high_phase_rad", "mixed_phase_rad",
              "wrapped_phase_error_rad", "high_raw_m", "mixed_raw_m",
              "wide_same_inputs_m", "unwrapped_narrow_m", "bounded_high_m",
              "bounded_mixed_m", "high_governed_mm", "mixed_governed_mm",
              "bounded_high_governed_mm", "bounded_mixed_governed_mm")
    names = ("wrapped_phase_error_rad", "pipeline_raw_error_m", "pipeline_governed_error_mm",
             "interface_and_wave_error_m", "bounded_high_wave_error_m",
             "mixed_phase_and_wave_error_m", "bounded_mixed_wave_error_m",
             "bounded_high_governed_error_mm", "bounded_mixed_governed_error_mm")
    maxima = {name: {"absolute": 0.0, "sample": 0} for name in names}
    libs = []
    try:
        with contextlib.ExitStack() as stack:
            directory = stack.enter_context(tempfile.TemporaryDirectory(prefix="stage8b-phase-"))
            for name, high, real in (("high", True, ctypes.c_double), ("mixed", False, ctypes.c_float)):
                build = Path(directory) / name
                build.mkdir()
                lib = ctypes.CDLL(str(evaluate.compile_candidate(build, high)))
                if os.name == "nt":
                    import _ctypes
                    stack.callback(_ctypes.FreeLibrary, lib._handle)
                input_type, output_type = configure(lib, real)
                state = ctypes.create_string_buffer(lib.offline_state_size())
                if lib.offline_reset(state):
                    raise RuntimeError(f"{name} initialization failed")
                libs.append((lib, input_type, output_type, state))
            if len(libs[0][3]) == len(libs[1][3]):
                raise RuntimeError("Unexpected identical high and mixed state sizes")
            mixed_lib = libs[1][0]
            alt_states = [GovernorState(), GovernorState()]
            for state in alt_states:
                if mixed_lib.predictive_governor_init(ctypes.byref(state)):
                    raise RuntimeError("Counterfactual governor initialization failed")
            with csv_path.open("x", encoding="utf-8", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
                writer.writeheader()
                for sample in range(args.seconds * 200):
                    time = sample * 0.005
                    theta = 0.6 * math.cos(5.2 * time)
                    inp = evaluate.Input(time, theta, 40, 7.5, 5, 0, 1, int(sample == 0))
                    outputs = []
                    for lib, _, _, state in libs:
                        out = evaluate.Output()
                        code = lib.offline_step(state, ctypes.byref(inp), ctypes.byref(out))
                        if code:
                            raise RuntimeError(f"Pipeline status {code} at sample {sample}")
                        outputs.append(out)
                    high, mixed = outputs
                    wide = waveform(libs[0][0], libs[0][1], libs[0][2], mixed, high.phase)
                    unwrapped = waveform(mixed_lib, libs[1][1], libs[1][2], mixed, high.phase)
                    bounded_high = waveform(mixed_lib, libs[1][1], libs[1][2],
                                            mixed, math.remainder(high.phase, math.pi))
                    bounded_mixed = waveform(mixed_lib, libs[1][1], libs[1][2],
                                             mixed, math.remainder(mixed.phase, math.pi))
                    governed_high = governor(mixed_lib, alt_states[0], bounded_high, sample)
                    governed_mixed = governor(mixed_lib, alt_states[1], bounded_mixed, sample)
                    phase_error = math.remainder(mixed.phase - high.phase, 2 * math.pi)
                    comparisons = (phase_error, mixed.raw - high.raw, mixed.command - high.command,
                                   unwrapped - wide, bounded_high - wide, mixed.raw - wide,
                                   bounded_mixed - wide, governed_high - high.command,
                                   governed_mixed - high.command)
                    for name, delta in zip(names, comparisons):
                        if not math.isfinite(delta):
                            raise RuntimeError(f"Nonfinite {name} at sample {sample}")
                        if abs(delta) > maxima[name]["absolute"]:
                            maxima[name] = {"absolute": abs(delta), "sample": sample}
                    if sample % 200 == 0 or sample == args.seconds * 200 - 1:
                        row = (sample, time, theta, high.phase, mixed.phase, phase_error,
                               high.raw, mixed.raw, wide, unwrapped, bounded_high, bounded_mixed,
                               high.command, mixed.command, governed_high, governed_mixed)
                        writer.writerow(dict(zip(fields, row)))
            if source_inventory() != before:
                raise RuntimeError("Source changed during phase investigation; stop")
            report = {"duration_s": args.seconds, "samples": args.seconds * 200,
                      "maxima": maxima, "source_sha256": before,
                      "sample_csv_sha256": hashlib.sha256(csv_path.read_bytes()).hexdigest(),
                      "note": "Bounded cases are disconnected waveform-only counterfactuals; PLL states remain unwrapped."}
            with (args.output_dir / "metrics.json").open("x", encoding="utf-8") as stream:
                json.dump(report, stream, indent=2)
                stream.write("\n")
            print(json.dumps(report, indent=2))
    finally:
        if source_inventory() != before:
            raise RuntimeError("Source changed during execution; stop")


if __name__ == "__main__":
    main()
