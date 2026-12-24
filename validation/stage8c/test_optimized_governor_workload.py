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
ORIGINAL_GOVERNOR = ROOT / "lib" / "predictive_governor" / "src"
OPTIMIZED_GOVERNOR = ROOT / "lib" / "predictive_governor_optimized" / "src"
MODULES = (
    "adaptive_pll",
    "fourier_scheduler",
    "actuator_compensation",
    "excitation_scaling",
    "fourier_command",
    "amplitude_regulator",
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


def test_existing_3000_workload_original_vs_optimized() -> None:
    with tempfile.TemporaryDirectory(prefix="optimized-workload-") as directory:
        directory = Path(directory)
        original = compile_pipeline(directory, "original", ORIGINAL_GOVERNOR)
        optimized = compile_pipeline(directory, "optimized", OPTIMIZED_GOVERNOR)
        states = [ctypes.create_string_buffer(original.offline_state_size()),
                  ctypes.create_string_buffer(optimized.offline_state_size())]
        assert original.offline_reset(states[0]) == 0
        assert optimized.offline_reset(states[1]) == 0
        max_command = 0.0
        max_lambda = 0.0
        max_peak = 0.0
        max_state_displacement = 0.0
        limited_original = 0
        limited_candidate = 0
        status_differences = 0
        branch_differences = 0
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
            outputs = [Output(), Output()]
            codes = [
                library.offline_step(state, ctypes.byref(item), ctypes.byref(output))
                for library, state, output in zip(
                    (original, optimized), states, outputs,
                )
            ]
            assert codes == [0, 0]
            status_differences += outputs[0].governor_status != outputs[1].governor_status
            branch_differences += ((outputs[0].lambda_ < 1.0)
                                   != (outputs[1].lambda_ < 1.0))
            limited_original += outputs[0].lambda_ < 1.0
            limited_candidate += outputs[1].lambda_ < 1.0
            max_command = max(max_command, abs(outputs[1].command - outputs[0].command))
            max_lambda = max(max_lambda, abs(outputs[1].lambda_ - outputs[0].lambda_))
            max_peak = max(
                max_peak,
                abs(outputs[1].peak_stroke - outputs[0].peak_stroke),
                abs(outputs[1].peak_speed - outputs[0].peak_speed),
                abs(outputs[1].peak_accel - outputs[0].peak_accel),
            )

        print({
            "samples": 3000,
            "status_differences": status_differences,
            "branch_differences": branch_differences,
            "limited_original": limited_original,
            "limited_candidate": limited_candidate,
            "max_command_displacement": max_command,
            "max_lambda_displacement": max_lambda,
            "max_predicted_constraint_displacement": max_peak,
        })
        assert status_differences == 0
        assert branch_differences == 0
        assert limited_original == limited_candidate
        assert max_command < 1e-9
        assert max_lambda < 1e-12
        assert max_peak < 1e-9
        if os.name == "nt":
            import _ctypes
            _ctypes.FreeLibrary(original._handle)
            _ctypes.FreeLibrary(optimized._handle)
