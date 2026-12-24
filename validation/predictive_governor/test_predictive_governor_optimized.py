from __future__ import annotations

import csv
import ctypes
import os
import subprocess
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
ORIGINAL = ROOT / "lib" / "predictive_governor" / "src"
OPTIMIZED = ROOT / "lib" / "predictive_governor_optimized" / "src"
COMPILER = Path(
    r"C:\ProgramData\MATLAB\SupportPackages\R2026b"
    r"\3P.instrset\mingw_w64.instrset\bin\gcc.exe"
)


class State(ctypes.Structure):
    _fields_ = [
        ("position_m", ctypes.c_double),
        ("velocity_m_s", ctypes.c_double),
        ("regularizer_m", ctypes.c_double),
        ("previous_command_m", ctypes.c_double),
    ]


class Input(ctypes.Structure):
    _fields_ = [
        ("raw_m", ctypes.c_double),
        ("stroke_mm", ctypes.c_double),
        ("pulley_radius_mm", ctypes.c_double),
        ("motor_speed_limit_rad_s", ctypes.c_double),
        ("motor_acceleration_limit_rad_s2", ctypes.c_double),
        ("actuator_tau_s", ctypes.c_double),
        ("regularizer_tau_s", ctypes.c_double),
        ("sample_time_s", ctypes.c_double),
        ("ramp_time_s", ctypes.c_double),
        ("margin", ctypes.c_double),
        ("mode", ctypes.c_int),
        ("raw_available", ctypes.c_bool),
    ]


class Output(ctypes.Structure):
    _fields_ = [
        ("command_mm", ctypes.c_double),
        ("lambda_", ctypes.c_double),
        ("peak_stroke_mm", ctypes.c_double),
        ("peak_motor_speed_rad_s", ctypes.c_double),
        ("peak_acceleration_m_s2", ctypes.c_double),
        ("fallback_feasible", ctypes.c_bool),
    ]


def compile_library(directory: Path, name: str, source: Path):
    path = directory / f"{name}.dll"
    env = os.environ.copy()
    env["PATH"] = str(COMPILER.parent) + os.pathsep + env.get("PATH", "")
    subprocess.run([
        str(COMPILER),
        "-std=c11", "-O0", "-fno-fast-math", "-ffp-contract=off",
        "-Wall", "-Wextra", "-Werror", "-pedantic", "-shared",
        "-I", str(source.parent),
        str(source), "-o", str(path), "-lm",
    ], check=True, env=env)
    library = ctypes.CDLL(str(path))
    library.predictive_governor_step.argtypes = [
        ctypes.POINTER(State), ctypes.POINTER(Input), ctypes.POINTER(Output),
    ]
    library.predictive_governor_step.restype = ctypes.c_int
    library.predictive_governor_init.argtypes = [ctypes.POINTER(State)]
    library.predictive_governor_init.restype = ctypes.c_int
    return library


def max_abs(values):
    return max((abs(value) for value in values), default=0.0)


def test_optimized_matches_reference_and_matlab() -> None:
    names = (
        "command", "lambda", "peak_z", "peak_v", "peak_a",
        "state_z", "state_v", "state_r", "state_prev",
    )
    with tempfile.TemporaryDirectory(prefix="governor-optimized-") as directory:
        directory = Path(directory)
        original = compile_library(directory, "original", ORIGINAL / "predictive_governor.c")
        optimized = compile_library(directory, "optimized",
                                    OPTIMIZED / "predictive_governor.c")
        states = [State(), State()]
        optimized_errors = {name: [] for name in names}
        matlab_errors = {name: [] for name in (
            "command", "lambda", "peak_z", "peak_v", "peak_a",
        )}
        residuals = {
            "peak_stroke_positive": [],
            "peak_speed_positive": [],
            "peak_acceleration_positive": [],
        }
        status_differences = 0
        branch_differences = 0
        fallback_differences = 0
        sequence = None
        total_rows = 0
        successful_rows = 0
        with (HERE / "matlab_reference.csv").open(newline="", encoding="utf-8") as file:
            for row in csv.DictReader(file):
                total_rows += 1
                seq = int(row["sequence"])
                if seq != sequence:
                    states = [State(), State()]
                    sequence = seq
                item = Input(
                    *(float(row[name]) for name in (
                        "raw", "stroke", "radius", "speed_limit", "accel_limit",
                        "tau_a", "tau_r", "sample_time", "ramp_time", "margin",
                    )),
                    int(float(row["mode"])),
                    True,
                )
                outputs = [Output(), Output()]
                statuses = [
                    library.predictive_governor_step(
                        ctypes.byref(state), ctypes.byref(item), ctypes.byref(output),
                    )
                    for library, state, output in zip(
                        (original, optimized), states, outputs,
                    )
                ]
                status_differences += statuses[0] != statuses[1]
                if statuses[0] != 0 or statuses[1] != 0:
                    continue
                successful_rows += 1

                original_output = outputs[0]
                candidate_output = outputs[1]
                branch_differences += ((original_output.lambda_ < 1.0)
                                       != (candidate_output.lambda_ < 1.0))
                fallback_differences += ((original_output.fallback_feasible)
                                         != (candidate_output.fallback_feasible))
                actual_original = (
                    original_output.command_mm, original_output.lambda_,
                    original_output.peak_stroke_mm,
                    original_output.peak_motor_speed_rad_s,
                    original_output.peak_acceleration_m_s2,
                    states[0].position_m, states[0].velocity_m_s,
                    states[0].regularizer_m, states[0].previous_command_m,
                )
                actual_candidate = (
                    candidate_output.command_mm, candidate_output.lambda_,
                    candidate_output.peak_stroke_mm,
                    candidate_output.peak_motor_speed_rad_s,
                    candidate_output.peak_acceleration_m_s2,
                    states[1].position_m, states[1].velocity_m_s,
                    states[1].regularizer_m, states[1].previous_command_m,
                )
                for name, original_value, candidate_value in zip(
                    names, actual_original, actual_candidate,
                ):
                    optimized_errors[name].append(candidate_value - original_value)

                matlab_values = (
                    ("command", candidate_output.command_mm, float(row["command"])),
                    ("lambda", candidate_output.lambda_, float(row["lambda"])),
                    ("peak_z", candidate_output.peak_stroke_mm, float(row["peak_z"])),
                    ("peak_v", candidate_output.peak_motor_speed_rad_s, float(row["peak_v"])),
                    ("peak_a", candidate_output.peak_acceleration_m_s2, float(row["peak_a"])),
                )
                for name, candidate_value, matlab_value in matlab_values:
                    matlab_errors[name].append(candidate_value - matlab_value)
                residuals["peak_stroke_positive"].append(
                    candidate_output.peak_stroke_mm - item.stroke_mm
                )
                residuals["peak_speed_positive"].append(
                    candidate_output.peak_motor_speed_rad_s
                    - item.motor_speed_limit_rad_s
                )
                residuals["peak_acceleration_positive"].append(
                    candidate_output.peak_acceleration_m_s2
                    - item.motor_acceleration_limit_rad_s2
                    * item.pulley_radius_mm / 1000.0
                )

        summary = {
            "total_rows": total_rows,
            "successful_rows": successful_rows,
            "status_differences": status_differences,
            "branch_differences": branch_differences,
            "fallback_differences": fallback_differences,
            "candidate_vs_original": {
                name: max_abs(values) for name, values in optimized_errors.items()
            },
            "candidate_vs_matlab": {
                name: max_abs(values) for name, values in matlab_errors.items()
            },
            "maximum_positive_constraint_residual": {
                name: max(values) for name, values in residuals.items()
            },
        }
        print(summary)

        assert total_rows == 2440
        assert successful_rows == 2435
        assert status_differences == 0
        assert branch_differences == 0
        assert fallback_differences == 0
        assert max_abs(optimized_errors["command"]) < 1e-9
        assert max_abs(optimized_errors["lambda"]) < 1e-12
        assert max_abs(optimized_errors["peak_a"]) < 1e-9
        assert max_abs(optimized_errors["state_z"]) < 1e-12
        assert max_abs(optimized_errors["state_v"]) < 1e-12
        if os.name == "nt":
            import _ctypes
            _ctypes.FreeLibrary(original._handle)
            _ctypes.FreeLibrary(optimized._handle)
