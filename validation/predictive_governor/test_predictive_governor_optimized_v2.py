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
V1 = ROOT / "lib" / "predictive_governor_optimized" / "src"
V2 = ROOT / "lib" / "predictive_governor_optimized_v2" / "src"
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


def test_v2_matches_original_v1_and_matlab() -> None:
    names = (
        "command", "lambda", "peak_z", "peak_v", "peak_a",
        "state_z", "state_v", "state_r", "state_prev",
    )
    with tempfile.TemporaryDirectory(prefix="governor-v2-") as directory:
        directory = Path(directory)
        libraries = [
            compile_library(directory, "original", ORIGINAL / "predictive_governor.c"),
            compile_library(directory, "v1", V1 / "predictive_governor.c"),
            compile_library(directory, "v2", V2 / "predictive_governor.c"),
        ]
        states = [State(), State(), State()]
        errors = [{name: [] for name in names}, {name: [] for name in names}]
        matlab_errors = {name: [] for name in names[:5]}
        status_differences = [0, 0]
        branch_differences = [0, 0]
        fallback_differences = [0, 0]
        sequence = None
        total_rows = successful_rows = 0
        first_differences = [None, None]
        first_samples = [None, None]
        residual_peak = []
        residual_speed = []
        residual_acceleration = []
        with (HERE / "matlab_reference.csv").open(newline="", encoding="utf-8") as file:
            for row in csv.DictReader(file):
                total_rows += 1
                seq = int(row["sequence"])
                step = int(row["step"])
                if seq != sequence:
                    states = [State(), State(), State()]
                    sequence = seq
                item = Input(
                    *(float(row[name]) for name in (
                        "raw", "stroke", "radius", "speed_limit", "accel_limit",
                        "tau_a", "tau_r", "sample_time", "ramp_time", "margin",
                    )),
                    int(float(row["mode"])),
                    True,
                )
                outputs = [Output(), Output(), Output()]
                statuses = [
                    library.predictive_governor_step(
                        ctypes.byref(state), ctypes.byref(item), ctypes.byref(output),
                    )
                    for library, state, output in zip(libraries, states, outputs)
                ]
                for index in (0, 1):
                    status_differences[index] += statuses[index] != statuses[2]
                    if statuses[index] == statuses[2] == 0:
                        branch_differences[index] += (
                            (outputs[index].lambda_ < 1.0) != (outputs[2].lambda_ < 1.0)
                        )
                        fallback_differences[index] += (
                            outputs[index].fallback_feasible
                            != outputs[2].fallback_feasible
                        )
                if statuses[2] == 0:
                    successful_rows += 1
                    candidate = (
                        outputs[2].command_mm,
                        outputs[2].lambda_,
                        outputs[2].peak_stroke_mm,
                        outputs[2].peak_motor_speed_rad_s,
                        outputs[2].peak_acceleration_m_s2,
                        states[2].position_m,
                        states[2].velocity_m_s,
                        states[2].regularizer_m,
                        states[2].previous_command_m,
                    )
                    for reference_index, reference_output in ((0, outputs[0]), (1, outputs[1])):
                        reference = (
                            reference_output.command_mm,
                            reference_output.lambda_,
                            reference_output.peak_stroke_mm,
                            reference_output.peak_motor_speed_rad_s,
                            reference_output.peak_acceleration_m_s2,
                            states[reference_index].position_m,
                            states[reference_index].velocity_m_s,
                            states[reference_index].regularizer_m,
                            states[reference_index].previous_command_m,
                        )
                        for name, candidate_value, reference_value in zip(names, candidate, reference):
                            error = candidate_value - reference_value
                            errors[reference_index][name].append(error)
                            if error != 0.0 and first_differences[reference_index] is None:
                                first_differences[reference_index] = (seq, step, name, error)
                                first_samples[reference_index] = (seq, step)
                    matlab_values = (
                        ("command", outputs[2].command_mm, float(row["command"])),
                        ("lambda", outputs[2].lambda_, float(row["lambda"])),
                        ("peak_z", outputs[2].peak_stroke_mm, float(row["peak_z"])),
                        ("peak_v", outputs[2].peak_motor_speed_rad_s, float(row["peak_v"])),
                        ("peak_a", outputs[2].peak_acceleration_m_s2, float(row["peak_a"])),
                    )
                    for name, candidate_value, matlab_value in matlab_values:
                        matlab_errors[name].append(candidate_value - matlab_value)
                    residual_peak.append(outputs[2].peak_stroke_mm - item.stroke_mm)
                    residual_speed.append(
                        outputs[2].peak_motor_speed_rad_s - item.motor_speed_limit_rad_s
                    )
                    residual_acceleration.append(
                        outputs[2].peak_acceleration_m_s2
                        - item.motor_acceleration_limit_rad_s2
                        * item.pulley_radius_mm / 1000.0
                    )

        summary = {
            "total_rows": total_rows,
            "successful_rows": successful_rows,
            "status_differences_original_v2": status_differences[0],
            "status_differences_v1_v2": status_differences[1],
            "branch_differences_original_v2": branch_differences[0],
            "branch_differences_v1_v2": branch_differences[1],
            "fallback_differences_original_v2": fallback_differences[0],
            "fallback_differences_v1_v2": fallback_differences[1],
            "first_divergence_original": first_differences[0],
            "first_divergence_v1": first_differences[1],
            "candidate_vs_original": {
                name: max_abs(values) for name, values in errors[0].items()
            },
            "candidate_vs_v1": {
                name: max_abs(values) for name, values in errors[1].items()
            },
            "candidate_vs_matlab": {
                name: max_abs(values) for name, values in matlab_errors.items()
            },
            "maximum_positive_constraint_residual": {
                "peak_stroke": max(residual_peak, default=0.0),
                "peak_speed": max(residual_speed, default=0.0),
                "peak_acceleration": max(residual_acceleration, default=0.0),
            },
        }
        print(summary)

        assert total_rows == 2440
        assert successful_rows == 2435
        assert status_differences == [0, 0]
        assert branch_differences == [0, 0]
        assert fallback_differences == [0, 0]
        assert max_abs(errors[0]["command"]) < 1e-9
        assert max_abs(errors[0]["lambda"]) < 1e-8
        assert max_abs(errors[0]["peak_a"]) < 1e-9
        assert max_abs(errors[1]["command"]) < 1e-9
        assert max_abs(errors[1]["lambda"]) < 1e-8
        assert max_abs(errors[1]["peak_a"]) < 1e-9

        if os.name == "nt":
            import _ctypes
            for library in libraries:
                _ctypes.FreeLibrary(library._handle)
