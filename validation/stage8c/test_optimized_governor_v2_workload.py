from __future__ import annotations

import ctypes
import math
import os
import subprocess
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
COMPILER = Path(
    r"C:\ProgramData\MATLAB\SupportPackages\R2026b"
    r"\3P.instrset\mingw_w64.instrset\bin\gcc.exe"
)
STAGE8B = ROOT / "validation" / "stage8b_v2"
GOVERNORS = (
    ROOT / "lib" / "predictive_governor" / "src",
    ROOT / "lib" / "predictive_governor_optimized" / "src",
    ROOT / "lib" / "predictive_governor_optimized_v2" / "src",
)
MODULES = (
    "adaptive_pll", "fourier_scheduler", "actuator_compensation",
    "excitation_scaling", "fourier_command", "amplitude_regulator",
    "low_amplitude_protection",
)


class Input(ctypes.Structure):
    _fields_ = [
        ("time_s", ctypes.c_double),
        ("theta_rad", ctypes.c_double),
        ("target_deg", ctypes.c_double),
        ("stroke_mm", ctypes.c_double),
        ("mode", ctypes.c_int),
        ("regulator_enabled", ctypes.c_int),
        ("protection_enabled", ctypes.c_int),
        ("reset", ctypes.c_int),
    ]


class Output(ctypes.Structure):
    _fields_ = [
        ("phase", ctypes.c_double),
        ("frequency", ctypes.c_double),
        ("valid", ctypes.c_double),
        ("amplitude", ctypes.c_double),
        ("elapsed", ctypes.c_double),
        ("coefficients", ctypes.c_double * 5),
        ("clamped", ctypes.c_double),
        ("real", ctypes.c_double * 5),
        ("imag", ctypes.c_double * 5),
        ("scaling", ctypes.c_double),
        ("error", ctypes.c_double),
        ("requested", ctypes.c_double),
        ("rho", ctypes.c_double),
        ("combined", ctypes.c_double),
        ("raw", ctypes.c_double),
        ("ramp", ctypes.c_double),
        ("command", ctypes.c_double),
        ("lambda_", ctypes.c_double),
        ("peak_stroke", ctypes.c_double),
        ("peak_speed", ctypes.c_double),
        ("peak_accel", ctypes.c_double),
        ("fallback", ctypes.c_double),
        ("stop", ctypes.c_double),
        ("dwell", ctypes.c_double),
        ("scheduler_status", ctypes.c_int),
        ("compensation_status", ctypes.c_int),
        ("scaling_status", ctypes.c_int),
        ("waveform_status", ctypes.c_int),
        ("regulator_status", ctypes.c_int),
        ("governor_status", ctypes.c_int),
        ("protection_status", ctypes.c_int),
    ]


def compile_pipeline(directory: Path, name: str, governor: Path):
    dll = directory / f"{name}.dll"
    env = os.environ.copy()
    env["PATH"] = str(COMPILER.parent) + os.pathsep + env.get("PATH", "")
    command = [
        str(COMPILER),
        "-std=c11", "-O2", "-fno-fast-math", "-ffp-contract=off",
        "-DPLL_SINGLE_PRECISION=1", "-DOFFLINE_HIGH_PRECISION=0",
        "-Wall", "-Wextra", "-Werror", "-pedantic", "-shared",
        "-I", str(STAGE8B),
        "-I", str(governor),
    ]
    sources = [STAGE8B / "offline_pipeline.c"]
    for module in MODULES:
        folder = ROOT / "lib" / module / "src"
        command.extend(["-I", str(folder)])
        sources.append(folder / f"{module}.c")
    command.extend(["-I", str(governor)])
    sources.append(governor / "predictive_governor.c")
    command.extend([*(str(source) for source in sources), "-o", str(dll), "-lm"])
    subprocess.run(command, check=True, env=env)
    library = ctypes.CDLL(str(dll))
    library.offline_state_size.restype = ctypes.c_size_t
    library.offline_reset.argtypes = [ctypes.c_void_p]
    library.offline_reset.restype = ctypes.c_int
    library.offline_step.argtypes = [
        ctypes.c_void_p, ctypes.POINTER(Input), ctypes.POINTER(Output),
    ]
    library.offline_step.restype = ctypes.c_int
    return library


def test_v2_existing_3000_workload() -> None:
    with tempfile.TemporaryDirectory(prefix="v2-workload-") as directory:
        directory = Path(directory)
        libraries = [
            compile_pipeline(directory, name, governor)
            for name, governor in zip(("original", "v1", "v2"), GOVERNORS)
        ]
        states = [
            ctypes.create_string_buffer(library.offline_state_size())
            for library in libraries
        ]
        assert [library.offline_reset(state) for library, state in zip(libraries, states)] == [0, 0, 0]
        limited = [0, 0, 0]
        status_differences = [0, 0]
        branch_differences = [0, 0]
        max_displacements = [
            {"command": 0.0, "lambda": 0.0, "peak": 0.0},
            {"command": 0.0, "lambda": 0.0, "peak": 0.0},
        ]
        first_differences = [None, None]
        for n in range(3000):
            time_s = n * 0.005
            item = Input(
                time_s,
                0.6 * math.cos(5.2 * time_s),
                40.0 if n % 2000 < 1000 else 25.0,
                7.5,
                5 if n % 4000 < 2000 else 3,
                int(n % 1200 >= 600),
                1,
                int(n == 0),
            )
            outputs = [Output(), Output(), Output()]
            codes = [
                library.offline_step(state, ctypes.byref(item), ctypes.byref(output))
                for library, state, output in zip(libraries, states, outputs)
            ]
            assert codes == [0, 0, 0]
            for index in range(3):
                limited[index] += outputs[index].lambda_ < 1.0
            for candidate_index, reference_index in ((2, 0), (2, 1)):
                pair = 0 if reference_index == 0 else 1
                status_differences[pair] += (
                    outputs[candidate_index].governor_status
                    != outputs[reference_index].governor_status
                )
                branch_differences[pair] += (
                    (outputs[candidate_index].lambda_ < 1.0)
                    != (outputs[reference_index].lambda_ < 1.0)
                )
                displacement_index = 0 if reference_index == 0 else 1
                command = abs(outputs[candidate_index].command - outputs[reference_index].command)
                lambda_error = abs(outputs[candidate_index].lambda_ - outputs[reference_index].lambda_)
                peak_error = max(
                    abs(outputs[candidate_index].peak_stroke - outputs[reference_index].peak_stroke),
                    abs(outputs[candidate_index].peak_speed - outputs[reference_index].peak_speed),
                    abs(outputs[candidate_index].peak_accel - outputs[reference_index].peak_accel),
                )
                max_displacements[displacement_index]["command"] = max(
                    max_displacements[displacement_index]["command"], command
                )
                max_displacements[displacement_index]["lambda"] = max(
                    max_displacements[displacement_index]["lambda"], lambda_error
                )
                max_displacements[displacement_index]["peak"] = max(
                    max_displacements[displacement_index]["peak"], peak_error
                )
                if command or lambda_error or peak_error:
                    if first_differences[displacement_index] is None:
                        first_differences[displacement_index] = (
                            n, command, lambda_error, peak_error,
                        )

        summary = {
            "samples": 3000,
            "limited_original_v1_v2": limited,
            "status_differences_original_v2": status_differences[0],
            "status_differences_v1_v2": status_differences[1],
            "branch_differences_original_v2": branch_differences[0],
            "branch_differences_v1_v2": branch_differences[1],
            "max_displacements_original_v2": max_displacements[0],
            "max_displacements_v1_v2": max_displacements[1],
            "first_displacement_original_v2": first_differences[0],
            "first_displacement_v1_v2": first_differences[1],
        }
        print(summary)
        assert limited == [460, 460, 460]
        assert status_differences == [0, 0]
        assert branch_differences == [0, 0]
        assert max_displacements[0]["command"] < 1e-9
        assert max_displacements[0]["lambda"] < 1e-12
        assert max_displacements[0]["peak"] < 1e-9
        assert max_displacements[1]["command"] < 1e-9
        assert max_displacements[1]["lambda"] < 1e-12
        assert max_displacements[1]["peak"] < 1e-9
        if os.name == "nt":
            import _ctypes
            for library in libraries:
                _ctypes.FreeLibrary(library._handle)
