"""Build and compare disconnected C pipeline candidates against a chart replay."""
from __future__ import annotations

import argparse
import csv
import ctypes
import hashlib
import json
import math
import os
import subprocess
import tempfile
from pathlib import Path

import experimental_precision
from run_reference_pipeline import ROOT, source_inventory

HERE = Path(__file__).resolve().parent
CC = Path(os.environ.get(
    "CC", r"C:\ProgramData\MATLAB\SupportPackages\R2026b\3P.instrset\mingw_w64.instrset\bin\gcc.exe"
))
MODULES = ("adaptive_pll", "fourier_scheduler", "actuator_compensation",
           "excitation_scaling", "fourier_command", "predictive_governor",
           "amplitude_regulator", "low_amplitude_protection")
FIELDS = ("time_s", "theta_rad", "target_deg", "mode", "stroke_mm",
          "regulator_enabled", "protection_enabled", "reset")
NUMERIC = ("phase_rad", "frequency_rad_s", "pll_valid", "amplitude_rad", "elapsed_s",
           "c1_mm", "c3_mm", "c5_mm", "c7_mm", "c9_mm", "scheduler_clamped",
           "u1_real_m", "u3_real_m", "u5_real_m", "u7_real_m", "u9_real_m",
           "u1_imag_m", "u3_imag_m", "u5_imag_m", "u7_imag_m", "u9_imag_m",
           "scaling_gain", "reg_error_rad", "reg_requested", "reg_gain",
           "combined_gain", "raw_m", "ramp", "governed_mm", "governor_lambda",
           "peak_stroke_mm", "peak_speed_rad_s", "peak_acceleration_m_s2",
           "fallback_feasible", "protection_stop", "protection_dwell_s")
STATUSES = ("scheduler_status", "compensation_status", "scaling_status",
            "waveform_status", "regulator_status", "governor_status", "protection_status")


class Input(ctypes.Structure):
    _fields_ = [("time_s", ctypes.c_double), ("theta_rad", ctypes.c_double),
                ("target_deg", ctypes.c_double), ("stroke_mm", ctypes.c_double),
                ("mode", ctypes.c_int), ("regulator_enabled", ctypes.c_int),
                ("protection_enabled", ctypes.c_int), ("reset", ctypes.c_int)]


class Output(ctypes.Structure):
    _fields_ = [("phase", ctypes.c_double), ("frequency", ctypes.c_double),
                ("valid", ctypes.c_double), ("amplitude", ctypes.c_double),
                ("elapsed", ctypes.c_double), ("coefficients", ctypes.c_double * 5),
                ("clamped", ctypes.c_double), ("real", ctypes.c_double * 5),
                ("imag", ctypes.c_double * 5)] + [
                    (name, ctypes.c_double) for name in (
                        "scaling", "error", "requested", "rho", "combined", "raw", "ramp",
                        "command", "lambda_", "peak_stroke", "peak_speed", "peak_accel",
                        "fallback", "stop", "dwell")
                ] + [(name, ctypes.c_int) for name in STATUSES]


def flatten(out: Output) -> list[float]:
    return [out.phase, out.frequency, out.valid, out.amplitude, out.elapsed,
            *out.coefficients, out.clamped, *out.real, *out.imag,
            out.scaling, out.error, out.requested, out.rho, out.combined, out.raw,
            out.ramp, out.command, out.lambda_, out.peak_stroke, out.peak_speed,
            out.peak_accel, out.fallback, out.stop, out.dwell]


def compile_candidate(temp: Path, high: bool) -> Path:
    generated = temp / "generated"
    generated.mkdir()
    high_sources = experimental_precision.generate(generated) if high else []
    originals = [ROOT / "lib" / m / "src" for m in MODULES]
    sources = []
    for folder in originals:
        module = folder.parent.name
        if high and module in experimental_precision.INPUTS:
            sources.append(generated / f"{module}.c")
        else:
            sources.append(folder / f"{module}.c")
    output = temp / "candidate.dll"
    command = [str(CC), "-std=c11", "-O2", "-fno-fast-math", "-ffp-contract=off",
               "-Wall", "-Wextra", "-Werror", "-pedantic", "-shared",
               f"-DPLL_SINGLE_PRECISION={0 if high else 1}",
               f"-DOFFLINE_HIGH_PRECISION={1 if high else 0}",
               "-I", str(HERE)]
    if high:
        command.extend(["-I", str(generated)])
    for folder in originals:
        command.extend(["-I", str(folder)])
    command.extend([str(HERE / "offline_pipeline.c"), *(str(p) for p in sources),
                    "-o", str(output), "-lm"])
    env = os.environ.copy()
    env["PATH"] = str(CC.parent) + os.pathsep + env.get("PATH", "")
    print("BUILD", json.dumps(command), flush=True)
    subprocess.run(command, env=env, check=True)
    if high and len(high_sources) != 6:
        raise RuntimeError("Incomplete generated precision sources")
    return output


def load_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def evaluate(input_rows: list[dict[str, str]], reference: list[dict[str, str]],
             output_path: Path, temp: Path, high: bool) -> dict[str, object]:
    dll = compile_candidate(temp, high)
    lib = ctypes.CDLL(str(dll))
    lib.offline_state_size.restype = ctypes.c_size_t
    lib.offline_reset.argtypes = [ctypes.c_void_p]
    lib.offline_step.argtypes = [ctypes.c_void_p, ctypes.POINTER(Input), ctypes.POINTER(Output)]
    state = ctypes.create_string_buffer(lib.offline_state_size())
    if lib.offline_reset(state) != 0:
        raise RuntimeError("C pipeline initialization failed")
    maxima = {name: 0.0 for name in NUMERIC}
    first = {name: None for name in NUMERIC}
    try:
        diff_path = output_path.with_name(output_path.stem + "_differences.csv")
        with output_path.open("x", newline="", encoding="utf-8") as stream, \
                diff_path.open("x", newline="", encoding="utf-8") as diff_stream:
            writer = csv.DictWriter(stream, fieldnames=[*FIELDS, *NUMERIC, *STATUSES],
                                    lineterminator="\n")
            diff_writer = csv.DictWriter(diff_stream, fieldnames=["time_s", *NUMERIC],
                                         lineterminator="\n")
            writer.writeheader()
            diff_writer.writeheader()
            for index, (row, ref) in enumerate(zip(input_rows, reference)):
                item = Input(float(row["time_s"]), float(row["theta_rad"]),
                             float(row["target_deg"]), float(row["stroke_mm"]),
                             int(row["mode"]), int(row["regulator_enabled"]),
                             int(row["protection_enabled"]), int(row["reset"]))
                result = Output()
                code = lib.offline_step(state, ctypes.byref(item), ctypes.byref(result))
                if code:
                    raise RuntimeError(f"C pipeline failed at sample {index}: {code}; "
                                       f"statuses {[getattr(result, s) for s in STATUSES]}")
                values = flatten(result)
                if len(values) != len(NUMERIC) or not all(math.isfinite(x) for x in values):
                    raise RuntimeError(f"Invalid C output at sample {index}")
                result_row = {name: row[name] for name in FIELDS}
                result_row.update({name: format(value, ".17g") for name, value in zip(NUMERIC, values)})
                result_row.update({name: getattr(result, name) for name in STATUSES})
                writer.writerow(result_row)
                diff_row = {"time_s": row["time_s"]}
                for name, value in zip(NUMERIC, values):
                    signed_delta = value - float(ref[name])
                    diff_row[name] = format(signed_delta, ".17g")
                    delta = abs(signed_delta)
                    maxima[name] = max(maxima[name], delta)
                    if delta > 1e-11 and first[name] is None:
                        first[name] = index
                diff_writer.writerow(diff_row)
    finally:
        if os.name == "nt":
            import _ctypes
            _ctypes.FreeLibrary(lib._handle)
    return {"samples": len(input_rows), "max_abs": maxima, "first_abs_gt_1e-11": first,
            "state_bytes": len(state), "output_sha256": hashlib.sha256(output_path.read_bytes()).hexdigest(),
            "differences_sha256": hashlib.sha256(diff_path.read_bytes()).hexdigest()}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    input_path, reference_path = args.input.resolve(), args.reference.resolve()
    out = args.output_dir.resolve()
    if out.exists():
        raise RuntimeError(f"Output directory already exists: {out}")
    before = source_inventory()
    input_hash = hashlib.sha256(input_path.read_bytes()).hexdigest()
    reference_hash = hashlib.sha256(reference_path.read_bytes()).hexdigest()
    inputs, reference = load_rows(input_path), load_rows(reference_path)
    if not inputs or len(inputs) != len(reference) or int(inputs[0]["reset"]) != 1:
        raise RuntimeError("Input and reference lengths or initial reset are invalid")
    for i, (row, ref) in enumerate(zip(inputs, reference)):
        if any(float(row[name]) != float(ref[name]) for name in FIELDS):
            raise RuntimeError(f"Input and reference disagree at sample {i}")
        if i and abs(float(row["time_s"]) - float(inputs[i-1]["time_s"]) - 0.005) > 1e-8:
            raise RuntimeError(f"Invalid sample interval at sample {i}")
    subprocess.run(["python", "-m", "unittest", "discover", "-s", str(HERE),
                    "-p", "test_experimental_precision.py", "-v"], check=True)
    if source_inventory() != before:
        raise RuntimeError("Source changed during precision qualification; stop")
    out.mkdir()
    try:
        results = {}
        for high, name in ((True, "high"), (False, "mixed")):
            with tempfile.TemporaryDirectory(prefix=f"stage8b-{name}-") as directory:
                results[name] = evaluate(inputs, reference, out / f"{name}.csv",
                                         Path(directory), high)
        if (source_inventory() != before or
                hashlib.sha256(input_path.read_bytes()).hexdigest() != input_hash or
                hashlib.sha256(reference_path.read_bytes()).hexdigest() != reference_hash):
            raise RuntimeError("Source or input changed during evaluation; stop")
        report = {"input_sha256": input_hash, "reference_sha256": reference_hash,
                  "source_sha256": before, "paths": results,
                  "note": "The 1e-11 first-difference marker is diagnostic, not an acceptance criterion."}
        (out / "metrics.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(results, indent=2))
    finally:
        if source_inventory() != before:
            raise RuntimeError("Source changed during execution; stop and investigate")


if __name__ == "__main__":
    main()
